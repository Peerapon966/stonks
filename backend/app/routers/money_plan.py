from datetime import datetime
from typing import Any, Callable, Dict, Optional
from zoneinfo import ZoneInfo

from app.database import (
    apply_wealth_transaction, can_undo_last_wealth_transaction, clear_cfo_chat_messages,
    create_wealth_account, delete_wealth_account, get_money_plan_profile,
    get_ytd_tax_deductible_totals, list_cfo_chat_messages, list_money_plan_digests,
    list_wealth_transactions, record_checkin_valuations, undo_last_wealth_transaction,
    update_wealth_account, upsert_money_plan_profile,
)
from app.http import Field, HTTPException, Request, Router, parse_validated, path_int, q_bool, q_int
from app.routers.auth import require_auth
from app.services.ai_cfo import chat_with_cfo_strategist, run_money_plan_cfo_review
from app.services.concurrency import CfoReviewInProgressError, broadcast_event
from app.services.money_plan_engine import assemble_money_plan_from_db, record_snapshot_from_dashboard, simulate_trajectory_whatif
from app.services.pipeline import get_enriched_portfolio
from app.services.thai_tax_engine import simulate_pvd_tax_tradeoff

BKK_TZ = ZoneInfo("Asia/Bangkok")
router = Router(prefix="/api/money-plan", auth_dep=require_auth)

_F = lambda kind, **kw: Field(kind, default=None, nullable=True, **kw)  # noqa: E731
_DATE_RE = r"^\d{4}-\d{2}-\d{2}$"
_BUCKET_RE = r"^(cash_emergency|thai_retirement|gold_crypto)$"
_CURR_RE = r"^(THB|USD)$"

_BUCKET_CFG_SCHEMA = {
    "expected_return_pct": _F("float", ge=-20.0, le=50.0),
    "monthly_dca_thb": _F("float", ge=0.0),
    "target_allocation_pct": _F("float", ge=0.0, le=100.0),
}
_LIFE_PHASE_SCHEMA = {
    "id": _F("str", max_len=32), "label": Field("str", required=True, min_len=1, max_len=60),
    "start_age": Field("int", required=True, ge=15, le=99), "end_age": Field("int", required=True, ge=15, le=100),
    "monthly_dca_thb": Field("float", default=0.0, ge=0.0), "annual_bonus_thb": Field("float", default=0.0, ge=0.0),
    "notes": Field("str", default="", max_len=160),
}
_PROFILE_SCHEMA = {
    "current_age": _F("int", ge=15, le=95), "target_age": _F("int", ge=16, le=100),
    "target_net_worth_thb": _F("float", gt=0.0), "emergency_target_months": _F("float", ge=1.0, le=36.0),
    "monthly_gross_salary_thb": _F("float", ge=0.0), "annual_bonus_thb": _F("float", ge=0.0),
    "monthly_living_burn_thb": _F("float", ge=0.0), "pvd_employee_pct": _F("float", ge=0.0, le=15.0),
    "pvd_employer_pct": _F("float", ge=0.0, le=15.0), "annual_rmf_thb": _F("float", ge=0.0),
    "annual_thai_esg_thb": _F("float", ge=0.0), "other_tax_deductions_thb": _F("float", ge=0.0),
    "sso_annual_thb": _F("float", ge=0.0, le=20000.0), "annual_income_growth_pct": _F("float", ge=-10.0, le=40.0),
    "inflation_rate_pct": _F("float", ge=0.0, le=15.0), "trading_sleeve_pct": _F("float", ge=0.0, le=100.0),
    "max_single_swing_pct": _F("float", ge=1.0, le=50.0), "swing_horizon": _F("str", pattern=r"^(1-4w|1-3m)$"),
    "target_dry_powder_pct": _F("float", ge=0.0, le=50.0),
    "life_phases": _F("list", item_schema=_LIFE_PHASE_SCHEMA),
    "bucket_config": _F("dict", dict_val_schema=_BUCKET_CFG_SCHEMA),
    "setup_completed": _F("bool"),
}
_ACCOUNT_UPDATE_SCHEMA = {
    "bucket": _F("str", pattern=_BUCKET_RE), "asset_type": _F("str", max_len=24),
    "name": _F("str", min_len=1, max_len=80), "currency": _F("str", pattern=_CURR_RE),
    "balance": _F("float", ge=0.0), "is_liquid": _F("bool"), "notes": _F("str", max_len=300),
}
_ACCOUNT_CREATE_SCHEMA = {
    **_ACCOUNT_UPDATE_SCHEMA,
    "bucket": Field("str", required=True, pattern=_BUCKET_RE),
    "name": Field("str", required=True, min_len=1, max_len=80),
    "currency": Field("str", default="THB", pattern=_CURR_RE),
    "balance": Field("float", default=0.0, ge=0.0),
    "notes": Field("str", default="", max_len=300),
    "initial_event_type": Field("str", default="INIT", pattern=r"^(INIT|BUY)$"),
    "tx_date": _F("str", pattern=_DATE_RE),
}
_WEALTH_TX_SCHEMA = {
    "account_id": Field("int", required=True, ge=1),
    "event_type": Field("str", required=True, pattern=r"^(BUY|SELL|YIELD|VALUATION)$"),
    "amount": Field("float", required=True, ge=0.0),
    "remaining_balance": _F("float", ge=0.0), "tx_date": _F("str", pattern=_DATE_RE),
    "notes": Field("str", default="", max_len=240),
}
_CHECKIN_SCHEMA = {
    "accounts": Field("list", default=[], max_len=100, item_schema={
        "account_id": Field("int", required=True, ge=1),
        "balance": Field("float", required=True, ge=0.0), "notes": _F("str", max_len=300),
    }),
    "snapshot_date": _F("str", pattern=_DATE_RE),
}
_TAX_WHATIF_SCHEMA = {
    "candidate_pvd_employee_pct": Field("float", required=True, ge=0.0, le=15.0),
    "candidate_pvd_employer_pct": _F("float", ge=0.0, le=15.0),
    "candidate_annual_rmf_thb": _F("float", ge=0.0), "candidate_annual_thai_esg_thb": _F("float", ge=0.0),
    "redirect_return_pct": _F("float", ge=-10.0, le=40.0), "pvd_return_pct": _F("float", ge=-10.0, le=40.0),
}
_TRAJ_WHATIF_SCHEMA = {
    "start_balances": Field("dict", required=True),
    "dca_by_bucket": Field("dict", required=True),
    "auto_retirement_monthly_thb": Field("float", default=0.0, ge=0.0),
    "annual_bonus_net_thb": Field("float", default=0.0, ge=0.0),
    "extra_monthly_dca_thb": Field("float", default=0.0),
    "extra_annual_bonus_thb": Field("float", default=0.0),
}
_CFO_CHAT_SCHEMA = {"message": Field("str", default="", max_len=4000), "images": _F("list", max_len=3, item_kind="str")}


async def _load_full_money_plan(force_refresh_fx: bool = False) -> Dict[str, Any]:
    return assemble_money_plan_from_db(await get_enriched_portfolio(force_refresh=force_refresh_fx))


async def _mutate_money_plan(
    action: Callable[[], Any], *, reason: str, result_key: Optional[str] = None,
    event_extra: Optional[Callable[[Any], Dict[str, Any]]] = None, not_found_msg: Optional[str] = None,
) -> Dict[str, Any]:
    try:
        res = action()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not_found_msg and not res:
        raise HTTPException(status_code=404, detail=not_found_msg)
    payload: Dict[str, Any] = {"reason": reason, **(event_extra(res) if event_extra else {})}
    broadcast_event("money_plan_updated", payload)
    dashboard = await _load_full_money_plan(force_refresh_fx=False)
    return {result_key: res, "money_plan": dashboard} if result_key else dashboard


@router.get("")
async def get_money_plan_endpoint(request: Request) -> Dict[str, Any]:
    return await _load_full_money_plan(force_refresh_fx=q_bool(request, "force_refresh", default=False))


@router.put("/profile")
async def update_money_plan_profile_endpoint(request: Request) -> Dict[str, Any]:
    data = await parse_validated(request, _PROFILE_SCHEMA, exclude_unset=True)
    if data.get("bucket_config") is not None:
        data["bucket_config"] = {k: v for k, v in data["bucket_config"].items() if v is not None}
    return await _mutate_money_plan(lambda: upsert_money_plan_profile(data), reason="profile_updated")


@router.post("/accounts")
async def create_wealth_account_endpoint(request: Request) -> Dict[str, Any]:
    data = await parse_validated(request, _ACCOUNT_CREATE_SCHEMA)
    return await _mutate_money_plan(lambda: create_wealth_account(**data), reason="account_created", result_key="account", event_extra=lambda a: {"account_id": a["id"]})


@router.put("/accounts/{account_id}")
async def update_wealth_account_endpoint(request: Request) -> Dict[str, Any]:
    aid = path_int(request, "account_id")
    data = await parse_validated(request, _ACCOUNT_UPDATE_SCHEMA, exclude_unset=True)
    return await _mutate_money_plan(lambda: update_wealth_account(account_id=aid, **data), reason="account_updated", result_key="account", event_extra=lambda _: {"account_id": aid}, not_found_msg="Wealth account not found.")


@router.delete("/accounts/{account_id}")
async def delete_wealth_account_endpoint(request: Request) -> Dict[str, Any]:
    aid = path_int(request, "account_id")
    return await _mutate_money_plan(lambda: delete_wealth_account(aid), reason="account_deleted", result_key="deleted", event_extra=lambda _: {"account_id": aid}, not_found_msg="Wealth account not found.")


@router.get("/transactions")
async def list_wealth_transactions_endpoint(request: Request) -> Dict[str, Any]:
    return {"transactions": list_wealth_transactions(limit=q_int(request, "limit", default=40, ge=1, le=200)), "can_undo_last": can_undo_last_wealth_transaction()}


@router.post("/transactions")
async def create_wealth_transaction_endpoint(request: Request) -> Dict[str, Any]:
    data = await parse_validated(request, _WEALTH_TX_SCHEMA)
    return await _mutate_money_plan(lambda: apply_wealth_transaction(**data), reason="wealth_transaction_created", result_key="transaction", event_extra=lambda _: {"account_id": data["account_id"], "event_type": data["event_type"]})


@router.delete("/transactions/last")
async def undo_last_wealth_transaction_endpoint(_request: Request) -> Dict[str, Any]:
    return await _mutate_money_plan(undo_last_wealth_transaction, reason="wealth_transaction_undone", result_key="undone_transaction", event_extra=lambda tx: {"transaction_id": tx["id"]})


@router.post("/checkin")
async def monthly_checkin_endpoint(request: Request) -> Dict[str, Any]:
    payload = await parse_validated(request, _CHECKIN_SCHEMA)
    snap_date = payload["snapshot_date"] or datetime.now(BKK_TZ).strftime("%Y-%m-%d")
    try:
        if payload["accounts"]:
            record_checkin_valuations(payload["accounts"], snapshot_date=snap_date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    dashboard = await _load_full_money_plan(force_refresh_fx=False)
    snap = record_snapshot_from_dashboard(dashboard, snapshot_date=snap_date, source="checkin")
    broadcast_event("money_plan_updated", {"reason": "checkin", "snapshot_date": snap_date})
    return {"snapshot": snap, "money_plan": dashboard}


@router.post("/tax-whatif")
async def tax_whatif_endpoint(request: Request) -> Dict[str, Any]:
    p = await parse_validated(request, _TAX_WHATIF_SCHEMA)
    profile = get_money_plan_profile()
    ytd = get_ytd_tax_deductible_totals(tax_year=datetime.now(BKK_TZ).year)
    if ytd["rmf_bought_thb"] > 0: profile["annual_rmf_thb"] = ytd["rmf_bought_thb"]
    if ytd["thai_esg_bought_thb"] > 0: profile["annual_thai_esg_thb"] = ytd["thai_esg_bought_thb"]
    return simulate_pvd_tax_tradeoff(profile=profile, **p)


@router.post("/trajectory-whatif")
async def trajectory_whatif_endpoint(request: Request) -> Dict[str, Any]:
    p = await parse_validated(request, _TRAJ_WHATIF_SCHEMA)
    return simulate_trajectory_whatif(profile=get_money_plan_profile(), **p)


@router.get("/digests")
async def list_money_plan_digests_endpoint(request: Request) -> Dict[str, Any]:
    return {"digests": list_money_plan_digests(limit=q_int(request, "limit", default=15, ge=1, le=100))}


@router.post("/cfo-review")
async def trigger_cfo_review_endpoint(request: Request) -> Dict[str, Any]:
    try:
        return await run_money_plan_cfo_review(digest_type="on_demand", send_line=q_bool(request, "send_line", default=False))
    except CfoReviewInProgressError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/chat")
async def get_cfo_chat_endpoint(request: Request) -> Dict[str, Any]:
    return {"messages": list_cfo_chat_messages(limit=q_int(request, "limit", default=60, ge=1, le=200))}


@router.post("/chat")
async def send_cfo_chat_endpoint(request: Request) -> Dict[str, Any]:
    payload = await parse_validated(request, _CFO_CHAT_SCHEMA)
    try:
        return await chat_with_cfo_strategist(user_message=payload["message"], channel="web", images=payload["images"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.delete("/chat")
async def clear_cfo_chat_endpoint(_request: Request) -> Dict[str, Any]:
    deleted = clear_cfo_chat_messages()
    broadcast_event("cfo_chat_updated", {"reason": "cleared", "messages": []})
    return {"deleted": deleted, "messages": []}

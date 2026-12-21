from datetime import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.database import (
    apply_wealth_transaction,
    can_undo_last_wealth_transaction,
    clear_cfo_chat_messages,
    create_wealth_account,
    delete_wealth_account,
    get_money_plan_profile,
    get_ytd_tax_deductible_totals,
    list_cfo_chat_messages,
    list_money_plan_digests,
    list_net_worth_snapshots,
    list_wealth_transactions,
    record_checkin_valuations,
    record_net_worth_snapshot,
    undo_last_wealth_transaction,
    update_wealth_account,
    upsert_money_plan_profile,
)
from app.routers.auth import require_auth
from app.services.ai_cfo import chat_with_cfo_strategist, run_money_plan_cfo_review
from app.services.concurrency import CfoReviewInProgressError, broadcast_event
from app.services.money_plan_engine import assemble_money_plan_from_db
from app.services.pipeline import get_enriched_portfolio
from app.services.thai_tax_engine import simulate_pvd_tax_tradeoff

BKK_TZ = ZoneInfo("Asia/Bangkok")

router = APIRouter(
    prefix="/api/money-plan",
    tags=["money-plan"],
    dependencies=[Depends(require_auth)],
)


class BucketConfigItemPayload(BaseModel):
    expected_return_pct: Optional[float] = Field(None, ge=-20.0, le=50.0)
    monthly_dca_thb: Optional[float] = Field(None, ge=0.0)
    target_allocation_pct: Optional[float] = Field(None, ge=0.0, le=100.0)


class LifePhasePayload(BaseModel):
    id: Optional[str] = Field(None, max_length=32)
    label: str = Field(..., min_length=1, max_length=60)
    start_age: int = Field(..., ge=15, le=99)
    end_age: int = Field(..., ge=15, le=100)
    monthly_dca_thb: float = Field(0.0, ge=0.0)
    annual_bonus_thb: float = Field(0.0, ge=0.0)
    notes: str = Field("", max_length=160)


class MoneyPlanProfilePayload(BaseModel):
    current_age: Optional[int] = Field(None, ge=15, le=95)
    target_age: Optional[int] = Field(None, ge=16, le=100)
    target_net_worth_thb: Optional[float] = Field(None, gt=0.0)
    emergency_target_months: Optional[float] = Field(None, ge=1.0, le=36.0)
    monthly_gross_salary_thb: Optional[float] = Field(None, ge=0.0)
    annual_bonus_thb: Optional[float] = Field(None, ge=0.0)
    monthly_living_burn_thb: Optional[float] = Field(None, ge=0.0)
    pvd_employee_pct: Optional[float] = Field(None, ge=0.0, le=15.0)
    pvd_employer_pct: Optional[float] = Field(None, ge=0.0, le=15.0)
    annual_rmf_thb: Optional[float] = Field(None, ge=0.0)
    annual_thai_esg_thb: Optional[float] = Field(None, ge=0.0)
    other_tax_deductions_thb: Optional[float] = Field(None, ge=0.0)
    sso_annual_thb: Optional[float] = Field(None, ge=0.0, le=20000.0)
    annual_income_growth_pct: Optional[float] = Field(None, ge=-10.0, le=40.0)
    inflation_rate_pct: Optional[float] = Field(None, ge=0.0, le=15.0)
    trading_sleeve_pct: Optional[float] = Field(None, ge=0.0, le=100.0)
    max_single_swing_pct: Optional[float] = Field(None, ge=1.0, le=50.0)
    swing_horizon: Optional[str] = Field(None, pattern="^(1-4w|1-3m)$")
    target_dry_powder_pct: Optional[float] = Field(None, ge=0.0, le=50.0)
    life_phases: Optional[List[LifePhasePayload]] = None
    bucket_config: Optional[Dict[str, BucketConfigItemPayload]] = None
    setup_completed: Optional[bool] = None


class CfoChatRequestPayload(BaseModel):
    message: str = Field("", max_length=4000)
    images: Optional[List[str]] = Field(
        None, max_length=3, description="Optional base64 image data URIs (max 3) for vision models"
    )


class WealthAccountCreatePayload(BaseModel):
    bucket: str = Field(..., pattern="^(cash_emergency|thai_retirement|gold_crypto)$")
    asset_type: Optional[str] = Field(None, max_length=24)
    name: str = Field(..., min_length=1, max_length=80)
    currency: str = Field("THB", pattern="^(THB|USD)$")
    balance: float = Field(0.0, ge=0.0)
    is_liquid: Optional[bool] = None
    notes: str = Field("", max_length=300)
    initial_event_type: str = Field("INIT", pattern="^(INIT|BUY)$")
    tx_date: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class WealthAccountUpdatePayload(BaseModel):
    bucket: Optional[str] = Field(None, pattern="^(cash_emergency|thai_retirement|gold_crypto)$")
    asset_type: Optional[str] = Field(None, max_length=24)
    name: Optional[str] = Field(None, min_length=1, max_length=80)
    currency: Optional[str] = Field(None, pattern="^(THB|USD)$")
    balance: Optional[float] = Field(None, ge=0.0)
    is_liquid: Optional[bool] = None
    notes: Optional[str] = Field(None, max_length=300)


class WealthTransactionPayload(BaseModel):
    account_id: int = Field(..., ge=1)
    event_type: str = Field(..., pattern="^(BUY|SELL|YIELD|VALUATION)$")
    amount: float = Field(..., ge=0.0)
    remaining_balance: Optional[float] = Field(None, ge=0.0)
    tx_date: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    notes: str = Field("", max_length=240)


class CheckInAccountItem(BaseModel):
    account_id: int = Field(..., ge=1)
    balance: float = Field(..., ge=0.0)
    notes: Optional[str] = Field(None, max_length=300)


class MonthlyCheckInPayload(BaseModel):
    accounts: List[CheckInAccountItem] = Field(default_factory=list, max_length=100)
    snapshot_date: Optional[str] = Field(
        None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="Optional YYYY-MM-DD override"
    )


class TaxWhatIfPayload(BaseModel):
    candidate_pvd_employee_pct: float = Field(..., ge=0.0, le=15.0)
    candidate_pvd_employer_pct: Optional[float] = Field(None, ge=0.0, le=15.0)
    candidate_annual_rmf_thb: Optional[float] = Field(None, ge=0.0)
    candidate_annual_thai_esg_thb: Optional[float] = Field(None, ge=0.0)
    redirect_return_pct: Optional[float] = Field(None, ge=-10.0, le=40.0)
    pvd_return_pct: Optional[float] = Field(None, ge=-10.0, le=40.0)


async def _load_full_money_plan(force_refresh_fx: bool = False) -> Dict[str, Any]:
    port = await get_enriched_portfolio(force_refresh=force_refresh_fx)
    return assemble_money_plan_from_db(port)


@router.get("")
async def get_money_plan_endpoint(
    force_refresh: bool = Query(False, description="Force refresh live FX & US portfolio quotes"),
) -> Dict[str, Any]:
    return await _load_full_money_plan(force_refresh_fx=force_refresh)


@router.put("/profile")
async def update_money_plan_profile_endpoint(
    payload: MoneyPlanProfilePayload,
) -> Dict[str, Any]:
    data = payload.model_dump(exclude_unset=True)
    if "bucket_config" in data and data["bucket_config"] is not None:
        data["bucket_config"] = {
            k: v for k, v in data["bucket_config"].items() if v is not None
        }
    try:
        upsert_money_plan_profile(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    broadcast_event("money_plan_updated", {"reason": "profile_updated"})
    return await _load_full_money_plan(force_refresh_fx=False)


@router.post("/accounts")
async def create_wealth_account_endpoint(
    payload: WealthAccountCreatePayload,
) -> Dict[str, Any]:
    try:
        account = create_wealth_account(
            bucket=payload.bucket,
            asset_type=payload.asset_type,
            name=payload.name,
            currency=payload.currency,
            balance=payload.balance,
            is_liquid=payload.is_liquid,
            notes=payload.notes,
            initial_event_type=payload.initial_event_type,
            tx_date=payload.tx_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    broadcast_event("money_plan_updated", {"reason": "account_created", "account_id": account["id"]})
    dashboard = await _load_full_money_plan(force_refresh_fx=False)
    return {"account": account, "money_plan": dashboard}


@router.put("/accounts/{account_id}")
async def update_wealth_account_endpoint(
    account_id: int,
    payload: WealthAccountUpdatePayload,
) -> Dict[str, Any]:
    data = payload.model_dump(exclude_unset=True)
    try:
        account = update_wealth_account(account_id=account_id, **data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not account:
        raise HTTPException(status_code=404, detail="Wealth account not found.")

    broadcast_event("money_plan_updated", {"reason": "account_updated", "account_id": account_id})
    dashboard = await _load_full_money_plan(force_refresh_fx=False)
    return {"account": account, "money_plan": dashboard}


@router.delete("/accounts/{account_id}")
async def delete_wealth_account_endpoint(account_id: int) -> Dict[str, Any]:
    deleted = delete_wealth_account(account_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Wealth account not found.")

    broadcast_event("money_plan_updated", {"reason": "account_deleted", "account_id": account_id})
    dashboard = await _load_full_money_plan(force_refresh_fx=False)
    return {"deleted": True, "money_plan": dashboard}


@router.get("/transactions")
async def list_wealth_transactions_endpoint(
    limit: int = Query(40, ge=1, le=200),
) -> Dict[str, Any]:
    return {
        "transactions": list_wealth_transactions(limit=limit),
        "can_undo_last": can_undo_last_wealth_transaction(),
    }


@router.post("/transactions")
async def create_wealth_transaction_endpoint(
    payload: WealthTransactionPayload,
) -> Dict[str, Any]:
    try:
        tx = apply_wealth_transaction(
            account_id=payload.account_id,
            event_type=payload.event_type,
            amount=payload.amount,
            remaining_balance=payload.remaining_balance,
            tx_date=payload.tx_date,
            notes=payload.notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    broadcast_event(
        "money_plan_updated",
        {
            "reason": "wealth_transaction_created",
            "account_id": payload.account_id,
            "event_type": payload.event_type,
        },
    )
    dashboard = await _load_full_money_plan(force_refresh_fx=False)
    return {"transaction": tx, "money_plan": dashboard}


@router.delete("/transactions/last")
async def undo_last_wealth_transaction_endpoint() -> Dict[str, Any]:
    try:
        undone = undo_last_wealth_transaction()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    broadcast_event(
        "money_plan_updated",
        {"reason": "wealth_transaction_undone", "transaction_id": undone["id"]},
    )
    dashboard = await _load_full_money_plan(force_refresh_fx=False)
    return {"undone_transaction": undone, "money_plan": dashboard}


@router.post("/checkin")
async def monthly_checkin_endpoint(payload: MonthlyCheckInPayload) -> Dict[str, Any]:
    snap_date = payload.snapshot_date or datetime.now(BKK_TZ).strftime("%Y-%m-%d")
    try:
        if payload.accounts:
            record_checkin_valuations(
                [item.model_dump() for item in payload.accounts],
                snapshot_date=snap_date,
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    dashboard = await _load_full_money_plan(force_refresh_fx=False)
    buckets_map = {b["id"]: float(b["value_thb"]) for b in dashboard["buckets"]}
    snap = record_net_worth_snapshot(
        snapshot_date=snap_date,
        usd_thb_rate=float(dashboard["fx"].get("rate") or 34.5),
        us_portfolio_thb=buckets_map.get("us_portfolio", 0.0),
        cash_emergency_thb=buckets_map.get("cash_emergency", 0.0),
        thai_retirement_thb=buckets_map.get("thai_retirement", 0.0),
        gold_crypto_thb=buckets_map.get("gold_crypto", 0.0),
        total_net_worth_thb=float(dashboard["summary"]["total_net_worth_thb"]),
        liquid_net_worth_thb=float(dashboard["summary"]["liquid_net_worth_thb"]),
        retirement_locked_thb=float(dashboard["summary"]["retirement_locked_thb"]),
        source="checkin",
    )
    dashboard["snapshots"] = list_net_worth_snapshots(limit=180)
    broadcast_event("money_plan_updated", {"reason": "checkin", "snapshot_date": snap_date})
    return {"snapshot": snap, "money_plan": dashboard}


@router.post("/tax-whatif")
async def tax_whatif_endpoint(payload: TaxWhatIfPayload) -> Dict[str, Any]:
    profile = get_money_plan_profile()
    ytd = get_ytd_tax_deductible_totals(tax_year=datetime.now(BKK_TZ).year)
    if ytd["rmf_bought_thb"] > 0:
        profile["annual_rmf_thb"] = ytd["rmf_bought_thb"]
    if ytd["thai_esg_bought_thb"] > 0:
        profile["annual_thai_esg_thb"] = ytd["thai_esg_bought_thb"]
    return simulate_pvd_tax_tradeoff(
        profile=profile,
        candidate_pvd_employee_pct=payload.candidate_pvd_employee_pct,
        candidate_pvd_employer_pct=payload.candidate_pvd_employer_pct,
        candidate_annual_rmf_thb=payload.candidate_annual_rmf_thb,
        candidate_annual_thai_esg_thb=payload.candidate_annual_thai_esg_thb,
        redirect_return_pct=payload.redirect_return_pct,
        pvd_return_pct=payload.pvd_return_pct,
    )


@router.get("/digests")
async def list_money_plan_digests_endpoint(
    limit: int = Query(15, ge=1, le=100),
) -> Dict[str, Any]:
    return {"digests": list_money_plan_digests(limit=limit)}


@router.post("/cfo-review")
async def trigger_cfo_review_endpoint(
    send_line: bool = Query(False, description="Also push the CFO review to linked LINE OA"),
) -> Dict[str, Any]:
    try:
        return await run_money_plan_cfo_review(digest_type="on_demand", send_line=send_line)
    except CfoReviewInProgressError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/chat")
async def get_cfo_chat_endpoint(
    limit: int = Query(60, ge=1, le=200),
) -> Dict[str, Any]:
    return {"messages": list_cfo_chat_messages(limit=limit)}


@router.post("/chat")
async def send_cfo_chat_endpoint(payload: CfoChatRequestPayload) -> Dict[str, Any]:
    try:
        return await chat_with_cfo_strategist(
            user_message=payload.message,
            channel="web",
            images=payload.images,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.delete("/chat")
async def clear_cfo_chat_endpoint() -> Dict[str, Any]:
    deleted = clear_cfo_chat_messages()
    broadcast_event("cfo_chat_updated", {"reason": "cleared", "messages": []})
    return {"deleted": deleted, "messages": []}

from typing import Any, Dict, Optional

from app.database import (
    STRATEGY_TAG_LABELS,
    apply_transaction,
    delete_holding,
    delete_watchlist_item,
    get_settings,
    list_transactions,
    list_watchlist,
    override_holding,
    preview_transaction,
    undo_last_transaction,
    upsert_watchlist_item,
)
from app.http import Field, HTTPException, Request, Router, parse_validated, q_bool, q_str
from app.routers.auth import require_auth
from app.services.concurrency import broadcast_event
from app.services.event_notifier import dispatch_event_notification
from app.services.market_data import get_usd_thb_rate, search_tickers
from app.services.pipeline import get_enriched_portfolio

router = Router(prefix="/api/portfolio", auth_dep=require_auth)

_TRANSACTION_SCHEMA = {
    "side": Field("str", required=True, pattern=r"(?i)^(BUY|SELL|DEPOSIT|WITHDRAW|DIVIDEND)$"),
    "ticker": Field("str", default="", max_len=15),
    "shares": Field("float", default=0.0, ge=0),
    "price_usd": Field("float", default=0.0, ge=0),
    "amount_usd": Field("float", default=None, nullable=True, ge=0),
    "fee_usd": Field("float", default=0.0, ge=0),
    "strategy_tag": Field("str", default=None, nullable=True),
    "notes": Field("str", default=None, nullable=True, max_len=300),
}

_HOLDING_OVERRIDE_SCHEMA = {
    "shares": Field("float", required=True, ge=0),
    "avg_cost_usd": Field("float", default=None, nullable=True, ge=0),
    "net_cost_usd": Field("float", default=None, nullable=True, ge=0),
    "strategy_tag": Field("str", default=None, nullable=True),
    "notes": Field("str", default=None, nullable=True, max_len=300),
}

_WATCHLIST_ITEM_SCHEMA = {
    "ticker": Field("str", required=True, min_len=1, max_len=15),
    "notes": Field("str", default="", nullable=True, max_len=300),
}


@router.get("")
async def get_portfolio_endpoint(request: Request) -> Dict[str, Any]:
    force_refresh = q_bool(request, "force_refresh", default=False)
    port = await get_enriched_portfolio(force_refresh=force_refresh)
    port["recent_transactions"] = list_transactions(limit=40)
    return port


@router.get("/fx")
async def get_fx_endpoint(request: Request) -> Dict[str, Any]:
    return await get_usd_thb_rate(force_refresh=q_bool(request, "force_refresh", default=False))


@router.get("/tickers/search")
async def search_tickers_endpoint(request: Request) -> Dict[str, Any]:
    q = q_str(request, "q", default="")
    s = get_settings()
    finnhub_key = (s.get("finnhub_api_key") or "").strip()
    results = await search_tickers(query=q, finnhub_api_key=finnhub_key, limit=12)
    return {"query": q, "results": results}


def _raise_portfolio_value_error(exc: ValueError, *, structured_422: bool = True) -> None:
    msg = str(exc)
    if "strategy tag" in msg.lower():
        detail: Any = {"message": msg, "field_errors": {"strategy_tag": msg}} if structured_422 else msg
        raise HTTPException(status_code=422, detail=detail) from exc
    raise HTTPException(status_code=400, detail=msg) from exc


@router.post("/transactions/preview")
async def preview_transaction_endpoint(request: Request) -> Dict[str, Any]:
    payload = await parse_validated(request, _TRANSACTION_SCHEMA)
    try:
        return preview_transaction(
            ticker=payload["ticker"],
            side=payload["side"],
            shares=payload["shares"],
            price_usd=payload["price_usd"],
            strategy_tag=payload["strategy_tag"],
            fee_usd=payload["fee_usd"],
            amount_usd=payload["amount_usd"],
        )
    except ValueError as exc:
        _raise_portfolio_value_error(exc, structured_422=False)


async def _finish_portfolio_mutation(
    *,
    reason: str,
    ticker: str,
    title: str,
    details: str,
    extra_event: Optional[Dict[str, Any]] = None,
    include_recent_tx: bool = False,
) -> tuple[Dict[str, Any], Optional[list[Dict[str, Any]]]]:
    port = await get_enriched_portfolio(force_refresh=False)
    recent_tx = list_transactions(limit=40) if include_recent_tx else None
    evt = {"reason": reason, "ticker": ticker, **(extra_event or {})}
    broadcast_event("portfolio_updated", evt)
    await dispatch_event_notification(event_id="portfolio_updated", title=title, details=details)
    return port, recent_tx


@router.post("/transactions")
async def create_transaction_endpoint(request: Request) -> Dict[str, Any]:
    payload = await parse_validated(request, _TRANSACTION_SCHEMA)
    try:
        calc = apply_transaction(
            ticker=payload["ticker"],
            side=payload["side"],
            shares=payload["shares"],
            price_usd=payload["price_usd"],
            strategy_tag=payload["strategy_tag"],
            notes=payload["notes"],
            fee_usd=payload["fee_usd"],
            amount_usd=payload["amount_usd"],
        )
        ev = calc["event_type"]
        if ev in ("BUY", "SELL"):
            tag_label = STRATEGY_TAG_LABELS.get(calc.get("strategy_tag") or "", "Untagged")
            pnl_line = f"• Realized P&L: ${calc['realized_pnl_usd']:+,.2f}\n" if ev == "SELL" else ""
            title = f"Trade Logged: {ev} {calc['ticker']}"
            details = (
                f"• Trade: {ev} {calc['transaction_shares']} {calc['ticker']} @ ${calc['transaction_price_usd']:,.2f}\n"
                f"• Strategy: {tag_label}\n"
                f"{pnl_line}"
                f"• Cash Balance: ${calc['new_cash_usd']:,.2f}\n"
                f"• New Net Holding: {calc['new_shares']} sh @ ${calc['new_avg_cost_usd']:,.2f} avg"
            )
        else:
            title = f"Cash Ledger: {ev}"
            sym_note = f" ({calc['ticker']})" if ev == "DIVIDEND" and calc["ticker"] != "CASH" else ""
            details = (
                f"• Event: {ev}{sym_note} ${calc['amount_usd']:,.2f}\n"
                f"• Resulting Cash: ${calc['new_cash_usd']:,.2f}"
            )
        port, recent_tx = await _finish_portfolio_mutation(
            reason="transaction", ticker=calc["ticker"], title=title, details=details,
            extra_event={"event_type": ev}, include_recent_tx=True,
        )
        return {"transaction_result": calc, "portfolio": port, "recent_transactions": recent_tx}
    except ValueError as exc:
        _raise_portfolio_value_error(exc)


@router.delete("/transactions/last")
async def undo_last_transaction_endpoint(_request: Request) -> Dict[str, Any]:
    try:
        undone = undo_last_transaction()
        tx = undone["undone_transaction"]
        port, recent_tx = await _finish_portfolio_mutation(
            reason="undo_transaction",
            ticker=tx.get("ticker") or "CASH",
            title=f"Undid Ledger Entry: {tx['event_type']} {tx.get('ticker') or ''}".strip(),
            details=f"• Restored Cash Balance: ${undone['restored_cash_usd']:,.2f}",
            include_recent_tx=True,
        )
        return {"undone_result": undone, "portfolio": port, "recent_transactions": recent_tx}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/holdings/{ticker}")
async def override_holding_endpoint(request: Request) -> Dict[str, Any]:
    ticker = request.path_params["ticker"]
    payload = await parse_validated(request, _HOLDING_OVERRIDE_SCHEMA)
    try:
        updated = override_holding(
            ticker=ticker,
            shares=payload["shares"],
            avg_cost_usd=payload["avg_cost_usd"],
            net_cost_usd=payload["net_cost_usd"],
            strategy_tag=payload["strategy_tag"],
            notes=payload["notes"],
        )
        tag_label = STRATEGY_TAG_LABELS.get(updated.get("strategy_tag") or "", "Untagged")
        port, _ = await _finish_portfolio_mutation(
            reason="override",
            ticker=updated["ticker"],
            title=f"Holding Edited: {updated['ticker']}",
            details=(
                f"• Strategy: {tag_label}\n"
                f"• Shares: {updated['shares']}\n"
                f"• Avg Price: ${updated['avg_cost_usd']:,.2f}\n"
                f"• Net Cost: ${updated['net_cost_usd']:,.2f}"
            ),
        )
        return {"holding": updated, "portfolio": port}
    except ValueError as exc:
        _raise_portfolio_value_error(exc)


@router.delete("/holdings/{ticker}")
async def delete_holding_endpoint(request: Request) -> Dict[str, Any]:
    ticker = request.path_params["ticker"]
    deleted = delete_holding(ticker)
    if deleted:
        sym = ticker.upper()
        port, _ = await _finish_portfolio_mutation(
            reason="delete_holding",
            ticker=sym,
            title=f"Holding Deleted: {sym}",
            details=f"• Removed {sym} from portfolio holdings.",
        )
    else:
        port = await get_enriched_portfolio(force_refresh=False)
    return {"deleted": deleted, "portfolio": port}


@router.get("/watchlist")
async def get_watchlist_endpoint(_request: Request) -> Dict[str, Any]:
    return {"items": list_watchlist()}


@router.post("/watchlist")
async def add_watchlist_item_endpoint(request: Request) -> Dict[str, Any]:
    payload = await parse_validated(request, _WATCHLIST_ITEM_SCHEMA)
    try:
        item = upsert_watchlist_item(ticker=payload["ticker"], notes=payload["notes"] or "")
        items = list_watchlist()
        broadcast_event("portfolio_updated", {"reason": "watchlist_updated", "ticker": item["ticker"]})
        return {"item": item, "items": items}
    except ValueError as exc:
        msg = str(exc)
        raise HTTPException(
            status_code=422,
            detail={"message": msg, "field_errors": {"ticker": msg}},
        ) from exc


@router.delete("/watchlist/{ticker}")
async def delete_watchlist_item_endpoint(request: Request) -> Dict[str, Any]:
    ticker = request.path_params["ticker"]
    deleted = delete_watchlist_item(ticker)
    items = list_watchlist()
    if deleted:
        broadcast_event("portfolio_updated", {"reason": "watchlist_deleted", "ticker": ticker.upper()})
    return {"deleted": deleted, "items": items}

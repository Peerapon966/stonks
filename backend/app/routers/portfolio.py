from typing import Any, Dict, Optional

from app.database import (
    STRATEGY_TAG_LABELS, apply_transaction, delete_holding, delete_watchlist_item, get_settings,
    list_transactions, list_watchlist, override_holding, preview_transaction, undo_last_transaction, upsert_watchlist_item,
)
from app.http import Field, HTTPException, Request, Router, parse_validated, q_bool, q_str
from app.routers.auth import require_auth
from app.services.concurrency import broadcast_event
from app.services.event_notifier import dispatch_event_notification
from app.services.market_data import get_usd_thb_rate, search_tickers
from app.services.pipeline import get_enriched_portfolio

router = Router(prefix="/api/portfolio", auth_dep=require_auth)

_TX_SCHEMA = {
    "side": Field("str", required=True, pattern=r"(?i)^(BUY|SELL|DEPOSIT|WITHDRAW|DIVIDEND)$"),
    "ticker": Field("str", default="", max_len=15), "shares": Field("float", default=0.0, ge=0),
    "price_usd": Field("float", default=0.0, ge=0), "amount_usd": Field("float", default=None, nullable=True, ge=0),
    "fee_usd": Field("float", default=0.0, ge=0), "strategy_tag": Field("str", default=None, nullable=True),
    "notes": Field("str", default=None, nullable=True, max_len=300),
}
_OVERRIDE_SCHEMA = {
    "shares": Field("float", required=True, ge=0), "avg_cost_usd": Field("float", default=None, nullable=True, ge=0),
    "net_cost_usd": Field("float", default=None, nullable=True, ge=0), "strategy_tag": Field("str", default=None, nullable=True),
    "notes": Field("str", default=None, nullable=True, max_len=300),
}
_WATCH_SCHEMA = {"ticker": Field("str", required=True, min_len=1, max_len=15), "notes": Field("str", default="", nullable=True, max_len=300)}


def _raise_val_err(exc: ValueError, *, structured_422: bool = True) -> None:
    msg = str(exc)
    if "strategy tag" in msg.lower():
        raise HTTPException(status_code=422, detail={"message": msg, "field_errors": {"strategy_tag": msg}} if structured_422 else msg) from exc
    raise HTTPException(status_code=400, detail=msg) from exc


async def _finish_mutation(*, reason: str, ticker: str, title: str, details: str, extra: Optional[Dict[str, Any]] = None, with_tx: bool = False) -> tuple[Dict[str, Any], Optional[list[Dict[str, Any]]]]:
    port = await get_enriched_portfolio(force_refresh=False)
    broadcast_event("portfolio_updated", {"reason": reason, "ticker": ticker, **(extra or {})})
    await dispatch_event_notification("portfolio_updated", title, details)
    return port, (list_transactions(limit=40) if with_tx else None)


@router.get("")
async def get_portfolio_endpoint(request: Request) -> Dict[str, Any]:
    port = await get_enriched_portfolio(force_refresh=q_bool(request, "force_refresh", default=False))
    port["recent_transactions"] = list_transactions(limit=40)
    return port


@router.get("/fx")
async def get_fx_endpoint(request: Request) -> Dict[str, Any]:
    return await get_usd_thb_rate(force_refresh=q_bool(request, "force_refresh", default=False))


@router.get("/tickers/search")
async def search_tickers_endpoint(request: Request) -> Dict[str, Any]:
    q = q_str(request, "q", default="")
    return {"query": q, "results": await search_tickers(q, (get_settings().get("finnhub_api_key") or "").strip(), 12)}


@router.post("/transactions/preview")
async def preview_transaction_endpoint(request: Request) -> Dict[str, Any]:
    p = await parse_validated(request, _TX_SCHEMA)
    try: return preview_transaction(p["ticker"], p["side"], p["shares"], p["price_usd"], p["strategy_tag"], p["fee_usd"], p["amount_usd"])
    except ValueError as exc: _raise_val_err(exc, structured_422=False)


@router.post("/transactions")
async def create_transaction_endpoint(request: Request) -> Dict[str, Any]:
    p = await parse_validated(request, _TX_SCHEMA)
    try:
        calc = apply_transaction(p["ticker"], p["side"], p["shares"], p["price_usd"], p["strategy_tag"], p["notes"], p["fee_usd"], p["amount_usd"])
        ev = calc["event_type"]
        if ev in ("BUY", "SELL"):
            title = f"Trade Logged: {ev} {calc['ticker']}"
            rpnl = f"• Realized P&L: ${calc['realized_pnl_usd']:+,.2f}\n" if ev == "SELL" else ""
            details = f"• Trade: {ev} {calc['transaction_shares']} {calc['ticker']} @ ${calc['transaction_price_usd']:,.2f}\n• Strategy: {STRATEGY_TAG_LABELS.get(calc.get('strategy_tag') or '', 'Untagged')}\n{rpnl}• Cash Balance: ${calc['new_cash_usd']:,.2f}\n• New Net Holding: {calc['new_shares']} sh @ ${calc['new_avg_cost_usd']:,.2f} avg"
        else:
            title = f"Cash Ledger: {ev}"
            sym_note = f" ({calc['ticker']})" if ev == "DIVIDEND" and calc["ticker"] != "CASH" else ""
            details = f"• Event: {ev}{sym_note} ${calc['amount_usd']:,.2f}\n• Resulting Cash: ${calc['new_cash_usd']:,.2f}"
        port, recent_tx = await _finish_mutation(reason="transaction", ticker=calc["ticker"], title=title, details=details, extra={"event_type": ev}, with_tx=True)
        return {"transaction_result": calc, "portfolio": port, "recent_transactions": recent_tx}
    except ValueError as exc: _raise_val_err(exc)


@router.delete("/transactions/last")
async def undo_last_transaction_endpoint(_request: Request) -> Dict[str, Any]:
    try:
        undone = undo_last_transaction()
        tx = undone["undone_transaction"]
        port, recent_tx = await _finish_mutation(reason="undo_transaction", ticker=tx.get("ticker") or "CASH", title=f"Undid Ledger Entry: {tx['event_type']} {tx.get('ticker') or ''}".strip(), details=f"• Restored Cash Balance: ${undone['restored_cash_usd']:,.2f}", with_tx=True)
        return {"undone_result": undone, "portfolio": port, "recent_transactions": recent_tx}
    except ValueError as exc: raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/holdings/{ticker}")
async def override_holding_endpoint(request: Request) -> Dict[str, Any]:
    p = await parse_validated(request, _OVERRIDE_SCHEMA)
    try:
        u = override_holding(request.path_params["ticker"], p["shares"], p["avg_cost_usd"], p["net_cost_usd"], p["strategy_tag"], p["notes"])
        port, _ = await _finish_mutation(reason="override", ticker=u["ticker"], title=f"Holding Edited: {u['ticker']}", details=f"• Strategy: {STRATEGY_TAG_LABELS.get(u.get('strategy_tag') or '', 'Untagged')}\n• Shares: {u['shares']}\n• Avg Price: ${u['avg_cost_usd']:,.2f}\n• Net Cost: ${u['net_cost_usd']:,.2f}")
        return {"holding": u, "portfolio": port}
    except ValueError as exc: _raise_val_err(exc)


@router.delete("/holdings/{ticker}")
async def delete_holding_endpoint(request: Request) -> Dict[str, Any]:
    ticker = request.path_params["ticker"]
    deleted = delete_holding(ticker)
    if deleted: port, _ = await _finish_mutation(reason="delete_holding", ticker=ticker.upper(), title=f"Holding Deleted: {ticker.upper()}", details=f"• Removed {ticker.upper()} from portfolio holdings.")
    else: port = await get_enriched_portfolio(force_refresh=False)
    return {"deleted": deleted, "portfolio": port}


@router.get("/watchlist")
async def get_watchlist_endpoint(_request: Request) -> Dict[str, Any]: return {"items": list_watchlist()}


@router.post("/watchlist")
async def add_watchlist_item_endpoint(request: Request) -> Dict[str, Any]:
    p = await parse_validated(request, _WATCH_SCHEMA)
    try:
        item = upsert_watchlist_item(p["ticker"], p["notes"] or "")
        broadcast_event("portfolio_updated", {"reason": "watchlist_updated", "ticker": item["ticker"]})
        return {"item": item, "items": list_watchlist()}
    except ValueError as exc: raise HTTPException(status_code=422, detail={"message": str(exc), "field_errors": {"ticker": str(exc)}}) from exc


@router.delete("/watchlist/{ticker}")
async def delete_watchlist_item_endpoint(request: Request) -> Dict[str, Any]:
    ticker = request.path_params["ticker"]
    deleted = delete_watchlist_item(ticker)
    if deleted: broadcast_event("portfolio_updated", {"reason": "watchlist_deleted", "ticker": ticker.upper()})
    return {"deleted": deleted, "items": list_watchlist()}

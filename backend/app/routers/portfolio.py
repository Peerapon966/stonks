import math
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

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
    update_settings,
    upsert_watchlist_item,
)
from app.routers.auth import require_auth
from app.services.concurrency import broadcast_event
from app.services.event_notifier import dispatch_event_notification
from app.services.market_data import get_usd_thb_rate, search_tickers
from app.services.pipeline import get_enriched_portfolio

router = APIRouter(
    prefix="/api/portfolio",
    tags=["portfolio"],
    dependencies=[Depends(require_auth)],
)


class TransactionPayload(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=15)
    side: str = Field(..., pattern="^(?i)(BUY|SELL)$")
    shares: float = Field(..., gt=0)
    price_usd: float = Field(..., ge=0)
    strategy_tag: Optional[str] = None
    notes: Optional[str] = None


class HoldingOverridePayload(BaseModel):
    shares: float = Field(..., ge=0)
    avg_cost_usd: Optional[float] = Field(None, ge=0)
    net_cost_usd: Optional[float] = Field(None, ge=0)
    strategy_tag: Optional[str] = None
    notes: Optional[str] = None


class CashBalancePayload(BaseModel):
    available_cash_usd: float = Field(..., ge=0, le=1_000_000_000)


class WatchlistItemPayload(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=15)
    notes: Optional[str] = Field("", max_length=300)


@router.get("")
async def get_portfolio_endpoint(
    force_refresh: bool = Query(False, description="Force refresh 2-min FX & quote cache"),
) -> Dict[str, Any]:
    port = await get_enriched_portfolio(force_refresh=force_refresh)
    port["recent_transactions"] = list_transactions(limit=25)
    return port


@router.get("/fx")
async def get_fx_endpoint(
    force_refresh: bool = Query(False, description="Force refresh USD/THB rate"),
) -> Dict[str, Any]:
    return await get_usd_thb_rate(force_refresh=force_refresh)


@router.get("/tickers/search")
async def search_tickers_endpoint(
    q: str = Query("", description="Ticker or company name query"),
) -> Dict[str, Any]:
    s = get_settings()
    finnhub_key = (s.get("finnhub_api_key") or "").strip()
    results = await search_tickers(query=q, finnhub_api_key=finnhub_key, limit=12)
    return {"query": q, "results": results}


@router.post("/transactions/preview")
async def preview_transaction_endpoint(payload: TransactionPayload) -> Dict[str, Any]:
    try:
        return preview_transaction(
            ticker=payload.ticker,
            side=payload.side,
            shares=payload.shares,
            price_usd=payload.price_usd,
            strategy_tag=payload.strategy_tag,
        )
    except ValueError as exc:
        msg = str(exc)
        status = 422 if "strategy tag" in msg.lower() else 400
        raise HTTPException(status_code=status, detail=msg) from exc


@router.post("/transactions")
async def create_transaction_endpoint(payload: TransactionPayload) -> Dict[str, Any]:
    try:
        calc = apply_transaction(
            ticker=payload.ticker,
            side=payload.side,
            shares=payload.shares,
            price_usd=payload.price_usd,
            strategy_tag=payload.strategy_tag,
            notes=payload.notes,
        )
        port = await get_enriched_portfolio(force_refresh=False)
        recent_tx = list_transactions(limit=25)
        broadcast_event("portfolio_updated", {"reason": "transaction", "ticker": calc["ticker"]})
        tag_label = STRATEGY_TAG_LABELS.get(calc.get("strategy_tag") or "", "Untagged")
        await dispatch_event_notification(
            event_id="portfolio_updated",
            title=f"Trade Logged: {calc['side']} {calc['ticker']}",
            details=(
                f"• Trade: {calc['side']} {calc['transaction_shares']} {calc['ticker']} @ ${calc['transaction_price_usd']:,.2f}\n"
                f"• Strategy: {tag_label}\n"
                f"• New Net Holding: {calc['new_shares']} sh @ ${calc['new_avg_cost_usd']:,.2f} avg (${calc['new_net_cost_usd']:,.2f})"
            ),
        )
        return {
            "transaction_result": calc,
            "portfolio": port,
            "recent_transactions": recent_tx,
        }
    except ValueError as exc:
        msg = str(exc)
        if "strategy tag" in msg.lower():
            raise HTTPException(
                status_code=422,
                detail={"message": msg, "field_errors": {"strategy_tag": msg}},
            ) from exc
        raise HTTPException(status_code=400, detail=msg) from exc


@router.put("/holdings/{ticker}")
async def override_holding_endpoint(
    ticker: str, payload: HoldingOverridePayload
) -> Dict[str, Any]:
    try:
        updated = override_holding(
            ticker=ticker,
            shares=payload.shares,
            avg_cost_usd=payload.avg_cost_usd,
            net_cost_usd=payload.net_cost_usd,
            strategy_tag=payload.strategy_tag,
            notes=payload.notes,
        )
        port = await get_enriched_portfolio(force_refresh=False)
        broadcast_event("portfolio_updated", {"reason": "override", "ticker": updated["ticker"]})
        tag_label = STRATEGY_TAG_LABELS.get(updated.get("strategy_tag") or "", "Untagged")
        await dispatch_event_notification(
            event_id="portfolio_updated",
            title=f"Holding Edited: {updated['ticker']}",
            details=(
                f"• Strategy: {tag_label}\n"
                f"• Shares: {updated['shares']}\n"
                f"• Avg Price: ${updated['avg_cost_usd']:,.2f}\n"
                f"• Net Cost: ${updated['net_cost_usd']:,.2f}"
            ),
        )
        return {
            "holding": updated,
            "portfolio": port,
        }
    except ValueError as exc:
        msg = str(exc)
        if "strategy tag" in msg.lower():
            raise HTTPException(
                status_code=422,
                detail={"message": msg, "field_errors": {"strategy_tag": msg}},
            ) from exc
        raise HTTPException(status_code=400, detail=msg) from exc


@router.delete("/holdings/{ticker}")
async def delete_holding_endpoint(ticker: str) -> Dict[str, Any]:
    deleted = delete_holding(ticker)
    port = await get_enriched_portfolio(force_refresh=False)
    if deleted:
        broadcast_event("portfolio_updated", {"reason": "delete_holding", "ticker": ticker.upper()})
        await dispatch_event_notification(
            event_id="portfolio_updated",
            title=f"Holding Deleted: {ticker.upper()}",
            details=f"• Removed {ticker.upper()} from portfolio holdings.",
        )
    return {"deleted": deleted, "portfolio": port}


@router.put("/cash")
async def update_cash_balance_endpoint(payload: CashBalancePayload) -> Dict[str, Any]:
    val = float(payload.available_cash_usd)
    if not math.isfinite(val) or val < 0 or val > 1_000_000_000:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Available cash must be between $0 and $1,000,000,000.",
                "field_errors": {
                    "available_cash_usd": "Available cash must be between $0 and $1,000,000,000."
                },
            },
        )
    clean_cash = round(val, 2)
    update_settings({"available_cash_usd": clean_cash})
    port = await get_enriched_portfolio(force_refresh=False)
    broadcast_event("portfolio_updated", {"reason": "cash_updated"})
    await dispatch_event_notification(
        event_id="portfolio_updated",
        title="Dry Powder (Cash) Updated",
        details=(
            f"• Available Cash: ${clean_cash:,.2f} "
            f"({port['summary']['cash_pct_of_capital']:.1f}% of total capital)"
        ),
    )
    return {
        "available_cash_usd": clean_cash,
        "portfolio": port,
    }


@router.get("/watchlist")
async def get_watchlist_endpoint() -> Dict[str, Any]:
    return {"items": list_watchlist()}


@router.post("/watchlist")
async def add_watchlist_item_endpoint(payload: WatchlistItemPayload) -> Dict[str, Any]:
    try:
        item = upsert_watchlist_item(ticker=payload.ticker, notes=payload.notes or "")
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
async def delete_watchlist_item_endpoint(ticker: str) -> Dict[str, Any]:
    deleted = delete_watchlist_item(ticker)
    items = list_watchlist()
    if deleted:
        broadcast_event("portfolio_updated", {"reason": "watchlist_deleted", "ticker": ticker.upper()})
    return {"deleted": deleted, "items": items}

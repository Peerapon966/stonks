from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.database import (
    apply_transaction,
    delete_holding,
    get_settings,
    list_transactions,
    override_holding,
    preview_transaction,
)
from app.routers.auth import require_auth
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
    notes: Optional[str] = None


class HoldingOverridePayload(BaseModel):
    shares: float = Field(..., ge=0)
    avg_cost_usd: Optional[float] = Field(None, ge=0)
    net_cost_usd: Optional[float] = Field(None, ge=0)
    notes: Optional[str] = None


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
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/transactions")
async def create_transaction_endpoint(payload: TransactionPayload) -> Dict[str, Any]:
    try:
        calc = apply_transaction(
            ticker=payload.ticker,
            side=payload.side,
            shares=payload.shares,
            price_usd=payload.price_usd,
            notes=payload.notes,
        )
        port = await get_enriched_portfolio(force_refresh=False)
        await dispatch_event_notification(
            event_id="portfolio_updated",
            title=f"Trade Logged: {calc['side']} {calc['ticker']}",
            details=(
                f"• Trade: {calc['side']} {calc['transaction_shares']} {calc['ticker']} @ ${calc['transaction_price_usd']:,.2f}\n"
                f"• New Net Holding: {calc['new_shares']} sh @ ${calc['new_avg_cost_usd']:,.2f} avg (${calc['new_net_cost_usd']:,.2f})"
            ),
        )
        return {
            "transaction_result": calc,
            "portfolio": port,
            "recent_transactions": list_transactions(limit=25),
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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
            notes=payload.notes,
        )
        port = await get_enriched_portfolio(force_refresh=False)
        await dispatch_event_notification(
            event_id="portfolio_updated",
            title=f"Holding Edited: {updated['ticker']}",
            details=(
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
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/holdings/{ticker}")
async def delete_holding_endpoint(ticker: str) -> Dict[str, Any]:
    deleted = delete_holding(ticker)
    port = await get_enriched_portfolio(force_refresh=False)
    if deleted:
        await dispatch_event_notification(
            event_id="portfolio_updated",
            title=f"Holding Deleted: {ticker.upper()}",
            details=f"• Removed {ticker.upper()} from portfolio holdings.",
        )
    return {"deleted": deleted, "portfolio": port}

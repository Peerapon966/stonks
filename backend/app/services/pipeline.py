import asyncio
from datetime import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from app.database import (
    create_daily_session,
    get_ledger_performance_stats,
    get_news_snapshots,
    get_previous_briefing_session,
    get_session_id_by_trading_date,
    get_settings,
    list_equity_snapshots,
    list_holdings,
    list_watchlist,
    purge_old_sessions,
    record_equity_snapshot,
    save_news_snapshots,
)
from app.plugins.registry import get_all_plugins
from app.services.ai_advisor import generate_daily_briefing, generate_news_summaries
from app.services.concurrency import (
    BriefingInProgressError,
    NewsRefreshInProgressError,
    broadcast_event,
    cancel_chats_for_session,
    get_active_briefing_trading_date,
    get_briefing_lock,
    get_news_lock,
    set_active_briefing_state,
    set_active_news_refresh,
)
from app.services.market_calendar import get_nyse_holiday_name
from app.services.market_catalog import analyze_portfolio_diversification
from app.services.market_data import (
    fetch_macro_pulse,
    fetch_news_for_ticker,
    get_deep_catalysts_for_tickers,
    get_quotes_for_tickers,
    get_usd_thb_rate,
)
from app.services.market_discovery import build_briefing_discovery_context


def get_current_us_trading_date() -> str:
    """Return today's trading date string (YYYY-MM-DD) in America/New_York time."""
    return datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")


async def get_enriched_portfolio(force_refresh: bool = False) -> Dict[str, Any]:
    """Return portfolio holdings enriched with 2-min cached quotes, All-Time P&L, Cash Ledger stats, and equity history."""
    settings = get_settings()
    finnhub_key = (settings.get("finnhub_api_key") or "").strip()

    holdings = list_holdings()
    watchlist_rows = list_watchlist()
    tickers = [h["ticker"] for h in holdings]
    watch_tickers = [w["ticker"] for w in watchlist_rows]
    # Include VOO if we have holdings/cash so the S&P 500 benchmark point stays fresh
    extra_bench = ["VOO"] if (tickers and "VOO" not in tickers) else []
    all_quote_tickers = list(dict.fromkeys(tickers + watch_tickers + extra_bench))
    fx_data, quotes = await asyncio.gather(
        get_usd_thb_rate(force_refresh=force_refresh),
        get_quotes_for_tickers(
            tickers=all_quote_tickers, finnhub_api_key=finnhub_key, force_refresh=force_refresh
        ),
    )
    fx_rate = float(fx_data["rate"])

    enriched: List[Dict[str, Any]] = []
    total_market_value_usd = 0.0
    total_net_cost_usd = 0.0
    total_day_change_usd = 0.0
    has_live_quote = False

    for h in holdings:
        sym = h["ticker"]
        shares = float(h["shares"])
        avg_cost = float(h["avg_cost_usd"])
        net_cost = round(shares * avg_cost, 4)

        q = quotes.get(sym) or {}
        curr_price = float(q.get("price") or 0.0)
        if curr_price > 0:
            has_live_quote = True
        else:
            curr_price = avg_cost

        day_chg_per_share = float(q.get("change_1d_usd") or 0.0)
        day_chg_pct = float(q.get("change_1d_pct") or 0.0)

        mkt_val = round(shares * curr_price, 4)
        pnl_usd = round(mkt_val - net_cost, 4)
        pnl_pct = round(((pnl_usd / net_cost) * 100.0), 2) if net_cost > 0 else 0.0
        pos_day_chg_usd = round(shares * day_chg_per_share, 4)

        total_market_value_usd += mkt_val
        total_net_cost_usd += net_cost
        total_day_change_usd += pos_day_chg_usd

        enriched.append(
            {
                **h,
                "current_price_usd": round(curr_price, 4),
                "day_change_usd": round(pos_day_chg_usd, 4),
                "day_change_pct": round(day_chg_pct, 2),
                "market_value_usd": mkt_val,
                "net_cost_usd": net_cost,
                "unrealized_pnl_usd": pnl_usd,
                "unrealized_pnl_pct": pnl_pct,
                "quant": q,
            }
        )

    for item in enriched:
        item["weight_pct"] = (
            round((item["market_value_usd"] / total_market_value_usd) * 100.0, 2)
            if total_market_value_usd > 0
            else 0.0
        )

    ledger_stats = get_ledger_performance_stats()
    realized_by_bucket = ledger_stats["realized_by_bucket"]

    bucket_allocation: Dict[str, Dict[str, Any]] = {
        "core": {
            "count": 0,
            "market_value_usd": 0.0,
            "weight_pct": 0.0,
            "unrealized_pnl_usd": 0.0,
            "realized_pnl_usd": realized_by_bucket.get("core", 0.0),
            "total_pnl_usd": realized_by_bucket.get("core", 0.0),
        },
        "satellite": {
            "count": 0,
            "market_value_usd": 0.0,
            "weight_pct": 0.0,
            "unrealized_pnl_usd": 0.0,
            "realized_pnl_usd": realized_by_bucket.get("satellite", 0.0),
            "total_pnl_usd": realized_by_bucket.get("satellite", 0.0),
        },
        "trade": {
            "count": 0,
            "market_value_usd": 0.0,
            "weight_pct": 0.0,
            "unrealized_pnl_usd": 0.0,
            "realized_pnl_usd": realized_by_bucket.get("trade", 0.0),
            "total_pnl_usd": realized_by_bucket.get("trade", 0.0),
        },
    }
    for item in enriched:
        tag = (item.get("strategy_tag") or "").strip().lower()
        if tag in bucket_allocation:
            bucket_allocation[tag]["count"] += 1
            bucket_allocation[tag]["market_value_usd"] += item["market_value_usd"]
            bucket_allocation[tag]["unrealized_pnl_usd"] += item["unrealized_pnl_usd"]
    for b_cfg in bucket_allocation.values():
        b_cfg["market_value_usd"] = round(b_cfg["market_value_usd"], 2)
        b_cfg["unrealized_pnl_usd"] = round(b_cfg["unrealized_pnl_usd"], 2)
        b_cfg["total_pnl_usd"] = round(
            b_cfg["unrealized_pnl_usd"] + b_cfg["realized_pnl_usd"], 2
        )
        b_cfg["weight_pct"] = (
            round((b_cfg["market_value_usd"] / total_market_value_usd) * 100.0, 1)
            if total_market_value_usd > 0
            else 0.0
        )

    total_pnl_usd = round(total_market_value_usd - total_net_cost_usd, 4)
    total_pnl_pct = (
        round((total_pnl_usd / total_net_cost_usd) * 100.0, 2)
        if total_net_cost_usd > 0
        else 0.0
    )
    prev_total_val = total_market_value_usd - total_day_change_usd
    total_day_change_pct = (
        round((total_day_change_usd / prev_total_val) * 100.0, 2)
        if prev_total_val > 0
        else 0.0
    )

    available_cash_usd = float(ledger_stats["available_cash_usd"])
    is_cash_negative = bool(ledger_stats["is_cash_negative"])
    cash_deficit_usd = float(ledger_stats["cash_deficit_usd"])
    net_contributed_usd = float(ledger_stats["net_contributed_capital_usd"])
    realized_pnl_usd = float(ledger_stats["realized_pnl_usd"])
    dividends_usd = float(ledger_stats["dividends_usd"])

    total_capital_usd = round(total_market_value_usd + available_cash_usd, 2)
    cash_pct_of_capital = (
        round((available_cash_usd / total_capital_usd) * 100.0, 1)
        if total_capital_usd > 0
        else 0.0
    )

    all_time_pnl_usd = round(total_pnl_usd + realized_pnl_usd + dividends_usd, 2)
    denom_capital = (
        net_contributed_usd
        if net_contributed_usd > 0
        else (total_net_cost_usd if total_net_cost_usd > 0 else 0.0)
    )
    all_time_return_pct = (
        round((all_time_pnl_usd / denom_capital) * 100.0, 2)
        if denom_capital > 0
        else 0.0
    )

    # Upsert today's daily snapshot when portfolio has real data
    if (enriched and has_live_quote) or abs(available_cash_usd) > 0.01 or abs(realized_pnl_usd) > 0.01:
        voo_q = quotes.get("VOO") or {}
        voo_px: Optional[float] = float(voo_q.get("price") or 0.0) or None
        record_equity_snapshot(
            trading_date=get_current_us_trading_date(),
            total_capital_usd=total_capital_usd,
            market_value_usd=total_market_value_usd,
            cash_usd=available_cash_usd,
            net_contributed_usd=net_contributed_usd,
            unrealized_pnl_usd=total_pnl_usd,
            realized_pnl_usd=realized_pnl_usd,
            dividends_usd=dividends_usd,
            all_time_pnl_usd=all_time_pnl_usd,
            all_time_return_pct=all_time_return_pct,
            voo_price_usd=voo_px,
        )

    enriched_watchlist: List[Dict[str, Any]] = []
    for w in watchlist_rows:
        wsym = w["ticker"]
        wq = quotes.get(wsym) or {}
        enriched_watchlist.append(
            {
                **w,
                "current_price_usd": round(float(wq.get("price") or 0.0), 4),
                "day_change_pct": round(float(wq.get("change_1d_pct") or 0.0), 2),
                "rsi_14": wq.get("rsi_14"),
                "tv_exchange": wq.get("tv_exchange"),
            }
        )

    return {
        "fx": fx_data,
        "summary": {
            "total_market_value_usd": round(total_market_value_usd, 2),
            "total_market_value_thb": round(total_market_value_usd * fx_rate, 2),
            "total_net_cost_usd": round(total_net_cost_usd, 2),
            "total_net_cost_thb": round(total_net_cost_usd * fx_rate, 2),
            "total_unrealized_pnl_usd": round(total_pnl_usd, 2),
            "total_unrealized_pnl_thb": round(total_pnl_usd * fx_rate, 2),
            "total_unrealized_pnl_pct": total_pnl_pct,
            "realized_pnl_usd": realized_pnl_usd,
            "realized_pnl_thb": round(realized_pnl_usd * fx_rate, 2),
            "dividends_usd": dividends_usd,
            "dividends_thb": round(dividends_usd * fx_rate, 2),
            "all_time_pnl_usd": all_time_pnl_usd,
            "all_time_pnl_thb": round(all_time_pnl_usd * fx_rate, 2),
            "all_time_return_pct": all_time_return_pct,
            "net_contributed_capital_usd": net_contributed_usd,
            "net_contributed_capital_thb": round(net_contributed_usd * fx_rate, 2),
            "total_day_change_usd": round(total_day_change_usd, 2),
            "total_day_change_thb": round(total_day_change_usd * fx_rate, 2),
            "total_day_change_pct": total_day_change_pct,
            "holding_count": len(enriched),
            "bucket_allocation": bucket_allocation,
            "closed_trade_stats": ledger_stats["closed_trade_stats"],
            "available_cash_usd": available_cash_usd,
            "available_cash_thb": round(available_cash_usd * fx_rate, 2),
            "is_cash_negative": is_cash_negative,
            "cash_deficit_usd": cash_deficit_usd,
            "cash_deficit_thb": round(cash_deficit_usd * fx_rate, 2),
            "total_capital_usd": total_capital_usd,
            "total_capital_thb": round(total_capital_usd * fx_rate, 2),
            "cash_pct_of_capital": cash_pct_of_capital,
            "can_undo_last_transaction": ledger_stats["can_undo_last"],
            "xray": analyze_portfolio_diversification(
                enriched, available_cash_usd=available_cash_usd
            ),
        },
        "holdings": enriched,
        "watchlist": enriched_watchlist,
        "equity_history": list_equity_snapshots(limit=365),
    }


async def run_news_refresh_pipeline() -> Dict[str, Any]:
    """Independent News Refresh Pipeline: scrape deduplicated 24–48h headlines & summarize per ticker."""
    news_lock = get_news_lock()
    if news_lock.locked():
        raise NewsRefreshInProgressError(
            "News refresh is already in progress. Please wait a moment."
        )

    async with news_lock:
        set_active_news_refresh(True)
        try:
            settings = get_settings()
            finnhub_key = (settings.get("finnhub_api_key") or "").strip()
            holdings = list_holdings()
            tickers = [h["ticker"] for h in holdings]

            if not tickers:
                saved = save_news_snapshots(
                    summaries=[],
                    raw_articles_by_ticker={},
                    model_used="",
                    active_tickers=[],
                )
                broadcast_event("news_completed", {"count": 0})
                return saved

            fetched_news = await asyncio.gather(
                *(
                    fetch_news_for_ticker(symbol=h["ticker"], finnhub_api_key=finnhub_key, max_articles=8)
                    for h in holdings
                )
            )
            raw_news_by_ticker: Dict[str, List[Dict[str, Any]]] = {
                h["ticker"]: arts for h, arts in zip(holdings, fetched_news)
            }

            ai_news = await generate_news_summaries(
                holdings=holdings,
                raw_news_by_ticker=raw_news_by_ticker,
            )
            saved = save_news_snapshots(
                summaries=ai_news["ticker_summaries"],
                raw_articles_by_ticker=raw_news_by_ticker,
                model_used=ai_news.get("model_used", ""),
                active_tickers=tickers,
            )
            broadcast_event("news_completed", {"count": len(saved.get("items") or [])})
            return saved
        finally:
            set_active_news_refresh(False)


async def run_daily_briefing_pipeline(
    send_notification: bool = True,
    skip_if_holiday: bool = False,
    refresh_news: bool = False,
    reset_chat: bool = True,
    source: str = "manual",
) -> Dict[str, Any]:
    """Execute the daily briefing pipeline under a global mutex."""
    briefing_lock = get_briefing_lock()
    if briefing_lock.locked():
        raise BriefingInProgressError(
            "A daily briefing is already running. Please wait for it to finish."
        )

    async with briefing_lock:
        purge_old_sessions(days=7)
        settings = get_settings()
        finnhub_key = (settings.get("finnhub_api_key") or "").strip()

        ny_now = datetime.now(ZoneInfo("America/New_York"))
        trading_date = ny_now.strftime("%Y-%m-%d")

        if skip_if_holiday:
            holiday_name = get_nyse_holiday_name(ny_now.date())
            if holiday_name:
                return {
                    "skipped_holiday": True,
                    "market_status": "HOLIDAY",
                    "holiday_name": holiday_name,
                    "current_trading_date": trading_date,
                    "session": None,
                    "news": get_news_snapshots(),
                    "notifications": {},
                }

        set_active_briefing_state(
            trading_date=trading_date, refresh_news=refresh_news, source=source
        )
        try:
            if reset_chat:
                existing_sid = get_session_id_by_trading_date(trading_date)
                if existing_sid is not None:
                    cancel_chats_for_session(existing_sid, reason="briefing_reset")

            if refresh_news:
                try:
                    await run_news_refresh_pipeline()
                except NewsRefreshInProgressError:
                    async with get_news_lock():
                        pass
                set_active_briefing_state(
                    trading_date=trading_date, refresh_news=False, source=source
                )

            port_data, macro_pulse = await asyncio.gather(
                get_enriched_portfolio(force_refresh=True),
                fetch_macro_pulse(),
            )
            fx_rate = float(port_data["fx"]["rate"])
            enriched_holdings = port_data["holdings"]
            tickers = [h["ticker"] for h in enriched_holdings]

            quote_types = {
                h["ticker"]: (h.get("quant") or {}).get("quote_type")
                for h in enriched_holdings
            }
            previous_briefing = get_previous_briefing_session(before_trading_date=trading_date)
            stored_news_full = get_news_snapshots(tickers=tickers, include_raw_articles=True)
            stored_by_sym: Dict[str, Dict[str, Any]] = {
                item["ticker"]: item for item in stored_news_full.get("items", [])
            }

            raw_news_by_ticker: Dict[str, List[Dict[str, Any]]] = {}
            stored_summaries_clean: List[Dict[str, Any]] = []
            missing_news_syms: List[str] = []
            for h in enriched_holdings:
                sym = h["ticker"]
                stored_item = stored_by_sym.get(sym)
                if stored_item:
                    raw_news_by_ticker[sym] = stored_item.get("raw_articles") or []
                    stored_summaries_clean.append(
                        {
                            "ticker": stored_item["ticker"],
                            "sentiment": stored_item["sentiment"],
                            "summary_bullets": stored_item["summary_bullets"],
                            "key_takeaway": stored_item["key_takeaway"],
                            "references": stored_item["references"],
                        }
                    )
                else:
                    missing_news_syms.append(sym)

            available_cash_usd = float(port_data["summary"].get("available_cash_usd") or 0.0)
            watch_syms = [w["ticker"] for w in (port_data.get("watchlist") or []) if w.get("ticker")]

            async def _safe_discovery() -> Optional[str]:
                try:
                    return await build_briefing_discovery_context(
                        enriched_holdings=enriched_holdings,
                        available_cash_usd=available_cash_usd,
                        watchlist_tickers=watch_syms,
                    )
                except Exception:
                    return None

            deep_catalysts, discovery_context_md, *missing_news_list = await asyncio.gather(
                get_deep_catalysts_for_tickers(tickers=tickers, quote_types=quote_types),
                _safe_discovery(),
                *(
                    fetch_news_for_ticker(symbol=s, finnhub_api_key=finnhub_key, max_articles=8)
                    for s in missing_news_syms
                ),
            )
            for sym, arts in zip(missing_news_syms, missing_news_list):
                raw_news_by_ticker[sym] = arts

            for h in enriched_holdings:
                q = h.setdefault("quant", {})
                dc = deep_catalysts.get(h["ticker"])
                if dc:
                    q["earnings_surprises"] = dc.get("earnings_surprises") or []
                    q["recent_analyst_actions"] = dc.get("recent_analyst_actions") or []

            # Inject user's configured Trading & Risk Guardrails (Run'n Gun sleeve, max swing size, dry powder)
            try:
                from app.database import get_money_plan_profile
                from app.services.money_plan_engine import _compute_trading_profile_summary

                mp_prof = get_money_plan_profile()
                us_total_usd = float(port_data["summary"].get("total_capital_usd") or 0.0)
                tp = _compute_trading_profile_summary(
                    profile=mp_prof,
                    us_portfolio_summary=port_data["summary"],
                    us_total_usd=us_total_usd,
                    fx_rate=fx_rate,
                )
                tp_block = (
                    "=== USER TRADING & RUN'N GUN RISK GUARDRAILS ===\n"
                    f"- Target Active Trading Sleeve: {tp['trading_sleeve_pct']:.0f}% of US port (${tp['target_trading_sleeve_usd']:,.0f}) | Currently deployed in TRADE: {tp['actual_trading_sleeve_pct']:.1f}% (${tp['actual_trading_sleeve_usd']:,.0f}, room left: ${tp['remaining_trading_sleeve_usd']:,.0f})\n"
                    f"- Max Single Swing Trade Size: {tp['max_single_swing_pct']:.0f}% of US port (${tp['max_single_swing_usd']:,.0f} / ฿{tp['max_single_swing_thb']:,.0f})\n"
                    f"- Preferred Swing Horizon: {tp['swing_horizon_label']}\n"
                    f"- Dry-Powder Cash Reserve: Actual ${tp['actual_dry_powder_usd']:,.2f} ({tp['actual_dry_powder_pct']:.1f}%) vs Target {tp['target_dry_powder_pct']:.0f}% (${tp['target_dry_powder_usd']:,.0f}) — Status: {tp['dry_powder_status'].upper()}"
                    + (
                        f" (Save +${tp['dry_powder_gap_usd']:,.0f} cash or trim a winner before launching a big new swing!)"
                        if tp["dry_powder_status"] == "build_cash"
                        else ""
                    )
                )
                discovery_context_md = (
                    f"{discovery_context_md}\n\n{tp_block}"
                    if discovery_context_md
                    else tp_block
                )
            except Exception:
                pass

            ai_result = await generate_daily_briefing(
                trading_date=trading_date,
                usd_thb_rate=fx_rate,
                macro_pulse=macro_pulse,
                enriched_holdings=enriched_holdings,
                raw_news_by_ticker=raw_news_by_ticker,
                stored_news_summaries=stored_summaries_clean if stored_summaries_clean else None,
                previous_briefing=previous_briefing,
                available_cash_usd=available_cash_usd,
                realized_pnl_usd=float(port_data["summary"].get("realized_pnl_usd") or 0.0),
                discovery_context_markdown=discovery_context_md,
            )

            is_holiday = str(ai_result.get("market_status", "OPEN")).upper() == "HOLIDAY"
            ai_failed = bool(ai_result.get("ai_failed"))

            session = create_daily_session(
                trading_date=trading_date,
                usd_thb_rate=fx_rate,
                macro_snapshot=macro_pulse,
                portfolio_snapshot=enriched_holdings,
                ticker_summaries=ai_result["ticker_summaries"],
                overall_advice_markdown=ai_result["overall_advice_markdown"],
                model_used=ai_result["model_used"],
                system_context_prompt=ai_result["system_context_prompt"],
                reset_chat=reset_chat,
            )

            if reset_chat and session and session.get("id"):
                cancel_chats_for_session(int(session["id"]), reason="briefing_reset")

            set_active_briefing_state(None)
            broadcast_event(
                "briefing_completed",
                {
                    "trading_date": trading_date,
                    "source": source,
                    "refreshed_news": bool(refresh_news),
                    "session_id": session.get("id") if session else None,
                    "ai_failed": ai_failed,
                },
            )

            notification_results: Dict[str, Any] = {}
            if send_notification and not is_holiday and not ai_failed:
                for plugin in get_all_plugins():
                    notification_results[plugin.plugin_id] = await plugin.send_daily_digest(session)

            # Manage background retry-until-success job for failed briefings
            try:
                from app.scheduler import cancel_briefing_retry, schedule_briefing_retry

                if not ai_failed:
                    cancel_briefing_retry("US")
                elif source != "retry":
                    schedule_briefing_retry(
                        market_id="US",
                        trading_date=trading_date,
                        send_notification=bool(send_notification or source in ("cron", "line")),
                        attempt=1,
                    )
            except Exception:
                pass

            return {
                "market_status": ai_result.get("market_status", "OPEN"),
                "holiday_name": ai_result.get("holiday_name"),
                "current_trading_date": trading_date,
                "ai_failed": ai_failed,
                "session": session,
                "news": get_news_snapshots(tickers=tickers, include_raw_articles=False),
                "notifications": notification_results,
            }
        finally:
            if get_active_briefing_trading_date() is not None:
                set_active_briefing_state(None)

from datetime import datetime
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

from app.database import (
    create_daily_session,
    get_news_snapshots,
    get_settings,
    list_holdings,
    purge_old_sessions,
    save_news_snapshots,
)
from app.plugins.registry import get_all_plugins
from app.services.ai_advisor import generate_daily_briefing, generate_news_summaries
from app.services.market_calendar import get_nyse_holiday_name
from app.services.market_data import (
    fetch_macro_pulse,
    fetch_news_for_ticker,
    get_quotes_for_tickers,
    get_usd_thb_rate,
)


async def get_enriched_portfolio(force_refresh: bool = False) -> Dict[str, Any]:
    """Return portfolio holdings enriched with 2-min cached quotes, P&L, weights, and USD/THB FX."""
    settings = get_settings()
    finnhub_key = (settings.get("finnhub_api_key") or "").strip()
    fx_data = await get_usd_thb_rate(force_refresh=force_refresh)
    fx_rate = float(fx_data["rate"])

    holdings = list_holdings()
    tickers = [h["ticker"] for h in holdings]
    quotes = await get_quotes_for_tickers(
        tickers=tickers, finnhub_api_key=finnhub_key, force_refresh=force_refresh
    )

    enriched: List[Dict[str, Any]] = []
    total_market_value_usd = 0.0
    total_net_cost_usd = 0.0
    total_day_change_usd = 0.0

    for h in holdings:
        sym = h["ticker"]
        shares = float(h["shares"])
        avg_cost = float(h["avg_cost_usd"])
        net_cost = round(shares * avg_cost, 4)

        q = quotes.get(sym) or {}
        curr_price = float(q.get("price") or 0.0)
        if curr_price <= 0:
            curr_price = avg_cost  # Graceful fallback if ticker quote unavailable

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
            "total_day_change_usd": round(total_day_change_usd, 2),
            "total_day_change_thb": round(total_day_change_usd * fx_rate, 2),
            "total_day_change_pct": total_day_change_pct,
            "holding_count": len(enriched),
        },
        "holdings": enriched,
    }


def get_current_us_trading_date() -> str:
    """Return today's trading date string (YYYY-MM-DD) in America/New_York time."""
    return datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")


async def run_news_refresh_pipeline() -> Dict[str, Any]:
    """
    Independent News Refresh Pipeline (Option A):
    1. Load current portfolio holdings
    2. Scrape deduplicated 24–48h headlines per ticker (Finnhub + Yahoo Finance + Google News RSS)
    3. Run focused AI summarizer (plain-language bullets, sentiment badge, takeaway, links)
    4. Persist into ticker_news_snapshots (never modifies daily_sessions, chat, or LINE notifications)
    """
    settings = get_settings()
    finnhub_key = (settings.get("finnhub_api_key") or "").strip()
    holdings = list_holdings()
    tickers = [h["ticker"] for h in holdings]

    if not tickers:
        return save_news_snapshots(
            summaries=[],
            raw_articles_by_ticker={},
            model_used="",
            active_tickers=[],
        )

    raw_news_by_ticker: Dict[str, List[Dict[str, Any]]] = {}
    for h in holdings:
        sym = h["ticker"]
        raw_news_by_ticker[sym] = await fetch_news_for_ticker(
            symbol=sym, finnhub_api_key=finnhub_key, max_articles=8
        )

    ai_news = await generate_news_summaries(
        holdings=holdings,
        raw_news_by_ticker=raw_news_by_ticker,
    )
    return save_news_snapshots(
        summaries=ai_news["ticker_summaries"],
        raw_articles_by_ticker=raw_news_by_ticker,
        model_used=ai_news.get("model_used", ""),
        active_tickers=tickers,
    )


async def run_daily_briefing_pipeline(
    send_notification: bool = True,
    skip_if_holiday: bool = False,
    refresh_news: bool = False,
    reset_chat: bool = True,
) -> Dict[str, Any]:
    """
    Execute the daily briefing pipeline:
    1. Purge sessions older than 7 days
    2. If skip_if_holiday=True (scheduled cron), skip immediately on known NYSE holidays ($0 tokens)
    3. If refresh_news=True (cron job OR user checked 'Also refresh news first'), run news refresh first;
       otherwise reuse stored news from ticker_news_snapshots without mutating the News panel
       (silently fetching raw headlines in memory only for any ticker missing from the store).
    4. Refresh FX, portfolio quotes/technicals, and macro pulse
    5. Run Flagship AI portfolio briefing (supports structured OPEN vs HOLIDAY response)
    6. Upsert daily_session for trading_date (clean-slate reset_chat=True) & push LINE digest if OPEN
    """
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

    if refresh_news:
        await run_news_refresh_pipeline()

    port_data = await get_enriched_portfolio(force_refresh=True)
    fx_rate = float(port_data["fx"]["rate"])
    enriched_holdings = port_data["holdings"]
    tickers = [h["ticker"] for h in enriched_holdings]
    macro_pulse = await fetch_macro_pulse()

    stored_news_full = get_news_snapshots(tickers=tickers, include_raw_articles=True)
    stored_by_sym: Dict[str, Dict[str, Any]] = {
        item["ticker"]: item for item in stored_news_full.get("items", [])
    }

    raw_news_by_ticker: Dict[str, List[Dict[str, Any]]] = {}
    stored_summaries_clean: List[Dict[str, Any]] = []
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
            # Ticker has never had news fetched yet — fetch silently in memory so AI isn't blind
            raw_news_by_ticker[sym] = await fetch_news_for_ticker(
                symbol=sym, finnhub_api_key=finnhub_key, max_articles=8
            )

    ai_result = await generate_daily_briefing(
        trading_date=trading_date,
        usd_thb_rate=fx_rate,
        macro_pulse=macro_pulse,
        enriched_holdings=enriched_holdings,
        raw_news_by_ticker=raw_news_by_ticker,
        stored_news_summaries=stored_summaries_clean if stored_summaries_clean else None,
    )

    is_holiday = str(ai_result.get("market_status", "OPEN")).upper() == "HOLIDAY"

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

    notification_results: Dict[str, Any] = {}
    if send_notification and not is_holiday:
        for plugin in get_all_plugins():
            notification_results[plugin.plugin_id] = await plugin.send_daily_digest(session)

    return {
        "market_status": ai_result.get("market_status", "OPEN"),
        "holiday_name": ai_result.get("holiday_name"),
        "current_trading_date": trading_date,
        "session": session,
        "news": get_news_snapshots(tickers=tickers, include_raw_articles=False),
        "notifications": notification_results,
    }

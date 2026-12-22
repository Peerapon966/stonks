import asyncio
from datetime import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from app.database import (
    create_daily_session, get_ledger_performance_stats, get_news_snapshots,
    get_previous_briefing_session, get_session_id_by_trading_date, get_settings,
    list_equity_snapshots, list_holdings, list_watchlist, purge_old_sessions,
    record_equity_snapshot, save_news_snapshots,
)
from app.plugins.line_plugin import line_plugin
from app.services.ai_advisor import generate_daily_briefing, generate_news_summaries
from app.services.concurrency import (
    BriefingInProgressError, NewsRefreshInProgressError, broadcast_event, cancel_chats_for_session,
    get_active_briefing_trading_date, get_briefing_lock, get_news_lock, set_active_briefing_state, set_active_news_refresh,
)
from app.services.market_calendar import get_nyse_holiday_name
from app.services.market_catalog import analyze_portfolio_diversification
from app.services.market_data import fetch_macro_pulse, fetch_news_for_ticker, get_deep_catalysts_for_tickers, get_quotes_for_tickers, get_usd_thb_rate
from app.services.market_discovery import build_briefing_discovery_context

NY_TZ = ZoneInfo("America/New_York")


def get_current_us_trading_date() -> str:
    return datetime.now(NY_TZ).strftime("%Y-%m-%d")


async def get_enriched_portfolio(force_refresh: bool = False) -> Dict[str, Any]:
    finnhub_key = (get_settings().get("finnhub_api_key") or "").strip()
    holdings, watchlist_rows = list_holdings(), list_watchlist()
    tickers, watch_tickers = [h["ticker"] for h in holdings], [w["ticker"] for w in watchlist_rows]
    all_syms = list(dict.fromkeys(tickers + watch_tickers + (["VOO"] if (tickers and "VOO" not in tickers) else [])))
    fx_data, quotes = await asyncio.gather(get_usd_thb_rate(force_refresh), get_quotes_for_tickers(all_syms, finnhub_key, force_refresh))
    fx_rate = float(fx_data["rate"])

    enriched, tot_mkt, tot_cost, tot_day, has_live = [], 0.0, 0.0, 0.0, False
    for h in holdings:
        sh, avg = float(h["shares"]), float(h["avg_cost_usd"])
        net_cost, q = round(sh * avg, 4), quotes.get(h["ticker"]) or {}
        px = float(q.get("price") or 0.0)
        if px > 0: has_live = True
        else: px = avg
        mkt, day_usd = round(sh * px, 4), round(sh * float(q.get("change_1d_usd") or 0.0), 4)
        pnl = round(mkt - net_cost, 4)
        tot_mkt, tot_cost, tot_day = tot_mkt + mkt, tot_cost + net_cost, tot_day + day_usd
        enriched.append({
            **h, "current_price_usd": round(px, 4), "day_change_usd": day_usd, "day_change_pct": round(float(q.get("change_1d_pct") or 0.0), 2),
            "market_value_usd": mkt, "net_cost_usd": net_cost, "unrealized_pnl_usd": pnl,
            "unrealized_pnl_pct": round((pnl / net_cost) * 100.0, 2) if net_cost > 0 else 0.0, "quant": q,
        })
    for it in enriched:
        it["weight_pct"] = round((it["market_value_usd"] / tot_mkt) * 100.0, 2) if tot_mkt > 0 else 0.0

    lstats = get_ledger_performance_stats()
    rb = lstats["realized_by_bucket"]
    buckets = {t: {"count": 0, "market_value_usd": 0.0, "weight_pct": 0.0, "unrealized_pnl_usd": 0.0, "realized_pnl_usd": rb.get(t, 0.0), "total_pnl_usd": rb.get(t, 0.0)} for t in ("core", "satellite", "trade")}
    for it in enriched:
        if (t := (it.get("strategy_tag") or "").strip().lower()) in buckets:
            buckets[t]["count"] += 1
            buckets[t]["market_value_usd"] += it["market_value_usd"]
            buckets[t]["unrealized_pnl_usd"] += it["unrealized_pnl_usd"]
    for b in buckets.values():
        b["market_value_usd"], b["unrealized_pnl_usd"] = round(b["market_value_usd"], 2), round(b["unrealized_pnl_usd"], 2)
        b["total_pnl_usd"] = round(b["unrealized_pnl_usd"] + b["realized_pnl_usd"], 2)
        b["weight_pct"] = round((b["market_value_usd"] / tot_mkt) * 100.0, 1) if tot_mkt > 0 else 0.0

    tot_pnl = round(tot_mkt - tot_cost, 4)
    prev_val = tot_mkt - tot_day
    avail_cash, net_contrib, realized, divs = float(lstats["available_cash_usd"]), float(lstats["net_contributed_capital_usd"]), float(lstats["realized_pnl_usd"]), float(lstats["dividends_usd"])
    tot_cap, all_pnl = round(tot_mkt + avail_cash, 2), round(tot_pnl + realized + divs, 2)
    denom = net_contrib if net_contrib > 0 else (tot_cost if tot_cost > 0 else 0.0)
    all_ret = round((all_pnl / denom) * 100.0, 2) if denom > 0 else 0.0

    if (enriched and has_live) or abs(avail_cash) > 0.01 or abs(realized) > 0.01:
        record_equity_snapshot(get_current_us_trading_date(), tot_cap, tot_mkt, avail_cash, net_contrib, tot_pnl, realized, divs, all_pnl, all_ret, float((quotes.get("VOO") or {}).get("price") or 0.0) or None)

    usd_pairs = {
        "total_market_value": round(tot_mkt, 2), "total_net_cost": round(tot_cost, 2), "total_unrealized_pnl": round(tot_pnl, 2),
        "realized_pnl": realized, "dividends": divs, "all_time_pnl": all_pnl, "net_contributed_capital": net_contrib,
        "total_day_change": round(tot_day, 2), "available_cash": avail_cash, "cash_deficit": float(lstats["cash_deficit_usd"]), "total_capital": tot_cap,
    }
    summary: Dict[str, Any] = {
        "total_unrealized_pnl_pct": round((tot_pnl / tot_cost) * 100.0, 2) if tot_cost > 0 else 0.0,
        "all_time_return_pct": all_ret, "total_day_change_pct": round((tot_day / prev_val) * 100.0, 2) if prev_val > 0 else 0.0,
        "holding_count": len(enriched), "bucket_allocation": buckets, "closed_trade_stats": lstats["closed_trade_stats"],
        "is_cash_negative": bool(lstats["is_cash_negative"]), "cash_pct_of_capital": round((avail_cash / tot_cap) * 100.0, 1) if tot_cap > 0 else 0.0,
        "can_undo_last_transaction": lstats["can_undo_last"], "xray": analyze_portfolio_diversification(enriched, avail_cash),
    }
    for k, v in usd_pairs.items():
        summary[f"{k}_usd"], summary[f"{k}_thb"] = v, round(v * fx_rate, 2)

    return {
        "fx": fx_data, "summary": summary, "holdings": enriched, "equity_history": list_equity_snapshots(limit=365),
        "watchlist": [{**w, "current_price_usd": round(float((wq := quotes.get(w["ticker"]) or {}).get("price") or 0.0), 4), "day_change_pct": round(float(wq.get("change_1d_pct") or 0.0), 2), "rsi_14": wq.get("rsi_14"), "tv_exchange": wq.get("tv_exchange")} for w in watchlist_rows],
    }


async def run_news_refresh_pipeline() -> Dict[str, Any]:
    lock = get_news_lock()
    if lock.locked(): raise NewsRefreshInProgressError("News refresh is already in progress. Please wait a moment.")
    async with lock:
        set_active_news_refresh(True)
        try:
            finnhub_key, holdings = (get_settings().get("finnhub_api_key") or "").strip(), list_holdings()
            tickers = [h["ticker"] for h in holdings]
            if not tickers:
                saved = save_news_snapshots([], {}, "", [])
                broadcast_event("news_completed", {"count": 0})
                return saved
            fetched = await asyncio.gather(*(fetch_news_for_ticker(h["ticker"], finnhub_key, 8) for h in holdings))
            raw_map = dict(zip(tickers, fetched))
            ai_news = await generate_news_summaries(holdings, raw_map)
            saved = save_news_snapshots(ai_news["ticker_summaries"], raw_map, ai_news.get("model_used", ""), tickers)
            broadcast_event("news_completed", {"count": len(saved.get("items") or [])})
            return saved
        finally:
            set_active_news_refresh(False)


async def run_daily_briefing_pipeline(send_notification: bool = True, skip_if_holiday: bool = False, refresh_news: bool = False, reset_chat: bool = True, source: str = "manual") -> Dict[str, Any]:
    lock = get_briefing_lock()
    if lock.locked(): raise BriefingInProgressError("A daily briefing is already running. Please wait for it to finish.")
    async with lock:
        purge_old_sessions(days=7)
        finnhub_key, ny_now = (get_settings().get("finnhub_api_key") or "").strip(), datetime.now(NY_TZ)
        tdate = ny_now.strftime("%Y-%m-%d")
        if skip_if_holiday and (hname := get_nyse_holiday_name(ny_now.date())):
            return {"skipped_holiday": True, "market_status": "HOLIDAY", "holiday_name": hname, "current_trading_date": tdate, "session": None, "news": get_news_snapshots(), "notifications": {}}

        set_active_briefing_state(tdate, refresh_news, source)
        try:
            if reset_chat and (esid := get_session_id_by_trading_date(tdate)) is not None:
                cancel_chats_for_session(esid, reason="briefing_reset")
            if refresh_news:
                try: await run_news_refresh_pipeline()
                except NewsRefreshInProgressError:
                    async with get_news_lock(): pass
                set_active_briefing_state(tdate, False, source)

            port, macro = await asyncio.gather(get_enriched_portfolio(force_refresh=True), fetch_macro_pulse())
            fx_rate, holdings = float(port["fx"]["rate"]), port["holdings"]
            tickers = [h["ticker"] for h in holdings]
            stored_by_sym = {i["ticker"]: i for i in get_news_snapshots(tickers, include_raw_articles=True).get("items", [])}
            raw_news, stored_clean, missing = {}, [], []
            for h in holdings:
                sym = h["ticker"]
                if si := stored_by_sym.get(sym):
                    raw_news[sym] = si.get("raw_articles") or []
                    stored_clean.append({k: si[k] for k in ("ticker", "sentiment", "summary_bullets", "key_takeaway", "references")})
                else: missing.append(sym)

            avail_cash = float(port["summary"].get("available_cash_usd") or 0.0)
            watch_syms = [w["ticker"] for w in (port.get("watchlist") or []) if w.get("ticker")]
            async def _safe_disc() -> Optional[str]:
                try: return await build_briefing_discovery_context(holdings, avail_cash, watch_syms)
                except Exception: return None

            deep_cats, disc_md, *miss_news = await asyncio.gather(
                get_deep_catalysts_for_tickers(tickers, {h["ticker"]: (h.get("quant") or {}).get("quote_type") for h in holdings}),
                _safe_disc(), *(fetch_news_for_ticker(s, finnhub_key, 8) for s in missing),
            )
            raw_news.update(zip(missing, miss_news))
            for h in holdings:
                if dc := deep_cats.get(h["ticker"]):
                    q = h.setdefault("quant", {})
                    q["earnings_surprises"], q["recent_analyst_actions"] = dc.get("earnings_surprises") or [], dc.get("recent_analyst_actions") or []

            try:
                from app.database import get_money_plan_profile
                from app.services.money_plan_engine import _compute_trading_profile_summary, format_trading_profile_block
                tp_blk = format_trading_profile_block(_compute_trading_profile_summary(get_money_plan_profile(), port["summary"], float(port["summary"].get("total_capital_usd") or 0.0), fx_rate), heading="=== USER TRADING & RUN'N GUN RISK GUARDRAILS ===", include_save_tip=True)
                disc_md = f"{disc_md}\n\n{tp_blk}" if disc_md else tp_blk
            except Exception: pass

            ai = await generate_daily_briefing(tdate, fx_rate, macro, holdings, raw_news, stored_clean or None, get_previous_briefing_session(tdate), avail_cash, float(port["summary"].get("realized_pnl_usd") or 0.0), disc_md)
            is_hol, ai_failed = str(ai.get("market_status", "OPEN")).upper() == "HOLIDAY", bool(ai.get("ai_failed"))
            session = create_daily_session(tdate, fx_rate, macro, holdings, ai["ticker_summaries"], ai["overall_advice_markdown"], ai["model_used"], ai["system_context_prompt"], reset_chat)
            if reset_chat and session and session.get("id"): cancel_chats_for_session(int(session["id"]), reason="briefing_reset")
            set_active_briefing_state(None)
            broadcast_event("briefing_completed", {"trading_date": tdate, "source": source, "refreshed_news": bool(refresh_news), "session_id": session.get("id") if session else None, "ai_failed": ai_failed})

            notifs = {line_plugin.plugin_id: await line_plugin.send_daily_digest(session)} if (send_notification and not is_hol and not ai_failed) else {}
            try:
                from app.scheduler import cancel_briefing_retry, schedule_briefing_retry
                if not ai_failed: cancel_briefing_retry("US")
                elif source != "retry": schedule_briefing_retry("US", tdate, bool(send_notification or source in ("cron", "line")), 1)
            except Exception: pass
            return {"market_status": ai.get("market_status", "OPEN"), "holiday_name": ai.get("holiday_name"), "current_trading_date": tdate, "ai_failed": ai_failed, "session": session, "news": get_news_snapshots(tickers, False), "notifications": notifs}
        finally:
            if get_active_briefing_trading_date() is not None: set_active_briefing_state(None)

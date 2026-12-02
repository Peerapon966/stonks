import asyncio
from datetime import datetime, timezone
import logging
import re
import time
from typing import Any, Dict, Optional
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from app.database import (
    apply_transaction,
    create_line_magic_ticket,
    delete_chat_turn,
    get_env_var,
    get_latest_session,
    get_session_by_id,
    get_settings,
    is_session_chat_ready,
    list_watchlist,
    preview_transaction,
    update_settings,
)
from app.plugins.line_plugin import line_plugin
from app.routers.auth import require_auth
from app.services.ai_advisor import (
    SCOUT_OPPORTUNITIES_DIRECTIVE,
    ChatCancelledError,
    SessionConflictError,
    cancel_active_chat_request,
    chat_with_advisor,
    format_scout_candidate_block,
)
from app.services.concurrency import (
    BriefingInProgressError,
    broadcast_event,
    is_briefing_running,
    is_web_scout_running,
    register_chat_entry,
    unregister_chat_entry,
)
from app.services.event_notifier import dispatch_event_notification
from app.services.market_data import (
    SCOUT_SCAN_UNIVERSE,
    fetch_news_for_ticker,
    get_deep_catalysts_for_tickers,
    get_quotes_for_tickers,
    get_usd_thb_rate,
    scan_trade_opportunities,
)
from app.services.pipeline import get_enriched_portfolio, run_daily_briefing_pipeline

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["chat"])

TRADE_CMD_REGEX = re.compile(
    r"^(BUY|SELL)\s+([A-Za-z0-9.\-]+)\s+(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)(?:\s+(CORE|SATELLITE|TRADE))?$",
    re.IGNORECASE,
)
LINK_CMD_REGEX = re.compile(r"^LINK[-\s:]+(\d{6})$", re.IGNORECASE)


class WebChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=8000)
    session_id: Optional[int] = Field(
        None, description="Optional 7-day session ID to resume on Web; defaults to latest"
    )
    request_id: Optional[str] = Field(
        None, max_length=128, description="Client-generated request ID for explicit cancellation"
    )


class CancelChatRequest(BaseModel):
    request_id: str = Field(..., min_length=1, max_length=128)


class ScoutOpportunitiesRequest(BaseModel):
    session_id: Optional[int] = None
    request_id: Optional[str] = Field(None, max_length=128)


@router.post("/chat/cancel", dependencies=[Depends(require_auth)])
async def cancel_web_chat_endpoint(payload: CancelChatRequest) -> Dict[str, Any]:
    cancelled = cancel_active_chat_request(payload.request_id)
    return {"ok": True, "cancelled": cancelled}


@router.post("/chat/scout", dependencies=[Depends(require_auth)])
async def scout_opportunities_endpoint(
    payload: ScoutOpportunitiesRequest, request: Request
) -> Dict[str, Any]:
    """On-demand Opportunity Scout: combines user's Watchlist + live US auto-scanner."""
    target_session_id = payload.session_id
    target_session = None
    if target_session_id is None:
        target_session = get_latest_session(channel="web")
        if not target_session or not is_session_chat_ready(target_session):
            raise HTTPException(
                status_code=400,
                detail="Run a daily briefing first so the advisor has your full portfolio context.",
            )
        target_session_id = target_session["id"]
    else:
        target_session = get_session_by_id(target_session_id, channel="web")
        if not target_session or not is_session_chat_ready(target_session):
            raise HTTPException(
                status_code=400,
                detail="Run a daily briefing first so the advisor has your full portfolio context.",
            )

    if is_briefing_running(trading_date=target_session["trading_date"]):
        raise HTTPException(
            status_code=409,
            detail="Today's daily briefing is currently refreshing. Please wait a moment for the new briefing to finish.",
        )

    if is_web_scout_running(target_session_id):
        raise HTTPException(
            status_code=409,
            detail="Opportunity Scout is already running in another session — syncing live here.",
        )

    t_start = time.monotonic()
    scout_entry = register_chat_entry(
        session_id=target_session_id,
        channel="web",
        request_id=payload.request_id,
        mode="scout",
        initial_status="prep",
    )

    async def _build_scout_dossier() -> tuple[list[str], str, int, int, Dict[str, Any]]:
        settings = get_settings()
        finnhub_key = (settings.get("finnhub_api_key") or "").strip()

        port = await get_enriched_portfolio(force_refresh=False)
        holdings = port["holdings"]
        summary = port["summary"]
        held_syms = [h["ticker"] for h in holdings]
        held_set = {s.upper() for s in held_syms}

        watchlist = list_watchlist()
        watch_syms = [w["ticker"] for w in watchlist]
        watch_notes = {w["ticker"].upper(): w.get("notes", "") for w in watchlist}

        # 1. Enrich Watchlist tickers
        watch_blocks: list[str] = []
        if watch_syms:
            w_quotes = await get_quotes_for_tickers(
                tickers=watch_syms, finnhub_api_key=finnhub_key, force_refresh=False
            )
            w_qtypes = {s: (w_quotes.get(s) or {}).get("quote_type") for s in watch_syms}
            w_deep = await get_deep_catalysts_for_tickers(tickers=watch_syms, quote_types=w_qtypes)
            for sym in watch_syms:
                q = dict(w_quotes.get(sym) or {})
                dc = w_deep.get(sym) or {}
                q["earnings_surprises"] = dc.get("earnings_surprises") or []
                q["recent_analyst_actions"] = dc.get("recent_analyst_actions") or []
                arts = await fetch_news_for_ticker(
                    symbol=sym, finnhub_api_key=finnhub_key, max_articles=2
                )
                tag_lbl = "Watchlist (Already Held)" if sym.upper() in held_set else "Watchlist"
                watch_blocks.append(
                    format_scout_candidate_block(
                        label=tag_lbl,
                        ticker=sym,
                        q=q,
                        user_note=watch_notes.get(sym.upper(), ""),
                        headlines=arts,
                    )
                )

        # 2. Run Auto-Scanner excluding already held & watchlisted tickers
        scanned = await scan_trade_opportunities(
            exclude_tickers=held_syms + watch_syms, max_candidates=6
        )
        scan_blocks: list[str] = []
        for cand in scanned:
            sym = cand["ticker"]
            arts = await fetch_news_for_ticker(
                symbol=sym, finnhub_api_key=finnhub_key, max_articles=2
            )
            scan_blocks.append(
                format_scout_candidate_block(
                    label="Market Scan",
                    ticker=sym,
                    q=cand.get("quant") or {},
                    setup_type=cand.get("setup_type", ""),
                    headlines=arts,
                )
            )

        # 3. Assemble compact grounded Scout Dossier
        cash_usd = float(summary.get("available_cash_usd") or 0.0)
        cash_pct = float(summary.get("cash_pct_of_capital") or 0.0)
        total_eq = float(summary.get("total_market_value_usd") or 0.0)
        sector_weights: Dict[str, float] = {}
        holding_lines = []
        for h in holdings:
            sec = (h.get("quant") or {}).get("sector") or "ETF/Other"
            sector_weights[sec] = sector_weights.get(sec, 0.0) + float(h.get("weight_pct") or 0.0)
            holding_lines.append(
                f"{h['ticker']} ({(h.get('strategy_tag') or 'core').upper()}, {h['weight_pct']:.1f}%, P&L {h['unrealized_pnl_pct']:+.1f}%)"
            )
        sec_summary = ", ".join(
            f"{k} {v:.0f}%" for k, v in sorted(sector_weights.items(), key=lambda x: -x[1])
        )

        dossier_parts = [
            "# ON-DEMAND 1–3 MONTH OPPORTUNITY SCOUT DOSSIER",
            f"- **Available Cash (Dry Powder):** ${cash_usd:,.2f} ({cash_pct:.1f}% of total capital; Equities: ${total_eq:,.2f})",
            f"- **Current Holdings:** {', '.join(holding_lines) if holding_lines else 'None'}",
            f"- **Current Sector Weights:** {sec_summary or 'N/A'}",
            "",
            f"## A. USER WATCHLIST CANDIDATES ({len(watch_blocks)})",
            "\n\n".join(watch_blocks) if watch_blocks else "No tickers in Watchlist yet.",
            "",
            f"## B. AUTO-SCANNED US MARKET SETUPS ({len(scan_blocks)})",
            "\n\n".join(scan_blocks)
            if scan_blocks
            else "Market scanner returned no setups right now.",
            "",
            "Please recommend the top 1–3 concrete 1–3 month Trade/Satellite opportunities from these live candidates, tailored to my holdings and cash balance.",
        ]

        scan_duration_ms = int((time.monotonic() - t_start) * 1000)
        scanned_syms = [c["ticker"] for c in scanned]
        scout_parts = []
        if watch_syms:
            scout_parts.append(f"Watchlist: {', '.join(watch_syms)}")
        if scanned_syms:
            scout_parts.append(f"Scanned: {', '.join(scanned_syms)}")
        display_prompt = (
            f"Scout 1–3 month trade opportunities ({' | '.join(scout_parts)})"
            if scout_parts
            else "Scout 1–3 month trade opportunities"
        )
        scout_meta = {
            "universe_size": len(SCOUT_SCAN_UNIVERSE),
            "data_prep_ms": scan_duration_ms,
            "available_cash_usd": cash_usd,
            "cash_pct_of_capital": cash_pct,
            "watchlist_tickers": watch_syms,
            "scanned_candidates": [
                {
                    "ticker": c["ticker"],
                    "setup_type": c.get("setup_type", ""),
                    "price": c.get("price", 0.0),
                    "rsi_14": c.get("rsi_14"),
                    "score": c.get("score"),
                }
                for c in scanned
            ],
        }
        logger.info(
            "Scout dossier built in %dms (watchlist=%s, scanned=%s, cash=$%.2f)",
            scan_duration_ms,
            watch_syms,
            scanned_syms,
            cash_usd,
        )
        return dossier_parts, display_prompt, len(watch_blocks), len(scan_blocks), scout_meta

    async def _watch_prep_disconnect() -> bool:
        while True:
            if await request.is_disconnected():
                return True
            await asyncio.sleep(0.15)

    try:
        prep_task = asyncio.create_task(_build_scout_dossier())
        prep_watchers = [
            asyncio.create_task(scout_entry.cancel_event.wait()),
            asyncio.create_task(_watch_prep_disconnect()),
        ]
        try:
            done, _ = await asyncio.wait(
                {prep_task, *prep_watchers},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if scout_entry.cancel_event.is_set() or (
                any(w in done for w in prep_watchers) and not prep_task.done()
            ):
                if not prep_task.done():
                    prep_task.cancel()
                try:
                    await prep_task
                except (asyncio.CancelledError, Exception):
                    pass
                if scout_entry.cancel_reason == "briefing_reset":
                    raise SessionConflictError(
                        "Today's briefing was refreshed while Opportunity Scout was scanning. Reloading the latest briefing."
                    )
                raise ChatCancelledError("Opportunity Scout cancelled.")
            dossier_parts, display_prompt, watch_cnt, scan_cnt, scout_meta = await prep_task
        finally:
            for w in prep_watchers:
                if not w.done():
                    w.cancel()
                    try:
                        await w
                    except (asyncio.CancelledError, Exception):
                        pass

        res = await chat_with_advisor(
            session_id=target_session_id,
            user_message="\n".join(dossier_parts),
            display_user_message=display_prompt,
            extra_system_instruction=SCOUT_OPPORTUNITIES_DIRECTIVE,
            channel="web",
            is_disconnected_cb=request.is_disconnected,
            request_id=payload.request_id,
            mode="scout",
            pre_registered_entry=scout_entry,
        )
        updated_session = get_session_by_id(target_session_id, channel="web")
        return {
            "session_id": target_session_id,
            "user_message": res["user_message"],
            "assistant_message": res["assistant_message"],
            "watchlist_count": watch_cnt,
            "scanned_count": scan_cnt,
            "scout_meta": scout_meta,
            "session": updated_session,
        }
    except ChatCancelledError as exc:
        raise HTTPException(status_code=499, detail=str(exc)) from exc
    except SessionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        unregister_chat_entry(scout_entry)


@router.post("/chat", dependencies=[Depends(require_auth)])
async def web_chat_endpoint(payload: WebChatRequest, request: Request) -> Dict[str, Any]:
    target_session_id = payload.session_id
    if target_session_id is None:
        latest = get_latest_session(channel="web")
        if not latest or not is_session_chat_ready(latest):
            raise HTTPException(
                status_code=400,
                detail="Chat is disabled until daily AI advice has been generated.",
            )
        target_session_id = latest["id"]

    try:
        res = await chat_with_advisor(
            session_id=target_session_id,
            user_message=payload.message,
            channel="web",
            is_disconnected_cb=request.is_disconnected,
            request_id=payload.request_id,
        )
        updated_session = get_session_by_id(target_session_id, channel="web")
        return {
            "session_id": target_session_id,
            "user_message": res["user_message"],
            "assistant_message": res["assistant_message"],
            "session": updated_session,
        }
    except ChatCancelledError as exc:
        raise HTTPException(status_code=499, detail=str(exc)) from exc
    except SessionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.delete(
    "/chat/sessions/{session_id}/messages/{message_id}",
    dependencies=[Depends(require_auth)],
)
async def delete_chat_turn_endpoint(session_id: int, message_id: int) -> Dict[str, Any]:
    deleted_count = delete_chat_turn(
        session_id=session_id, message_id=message_id, channel="web"
    )
    if deleted_count == 0:
        raise HTTPException(status_code=404, detail="Message not found in session.")
    updated_session = get_session_by_id(session_id, channel="web")
    if updated_session:
        broadcast_event(
            "chat_session_updated",
            {
                "session_id": int(session_id),
                "reason": "turn_deleted",
                "completed_request_id": None,
                "session": updated_session,
            },
        )
    return {
        "deleted_count": deleted_count,
        "session": updated_session,
    }


def _resolve_public_base_url(request: Request) -> str:
    configured = get_env_var("STONKS_PUBLIC_APP_URL").rstrip("/")
    if configured:
        return configured
    proto = request.headers.get("X-Forwarded-Proto") or request.url.scheme or "https"
    host = request.headers.get("X-Forwarded-Host") or request.headers.get("Host") or "localhost:8000"
    return f"{proto}://{host}"


async def _format_portfolio_for_line() -> str:
    port = await get_enriched_portfolio(force_refresh=False)
    fx = float(port["fx"]["rate"])
    s = port["summary"]
    holdings = port["holdings"]

    lines = [
        "📊 STONKS LIVE PORTFOLIO",
        f"💰 Equities: ${s['total_market_value_usd']:,.2f} (฿{s['total_market_value_thb']:,.0f})",
        f"🏦 Dry Powder (Cash): ${s.get('available_cash_usd', 0.0):,.2f} ({s.get('cash_pct_of_capital', 0.0):.1f}% of capital)",
        f"💵 Net Cost: ${s['total_net_cost_usd']:,.2f} (฿{s['total_net_cost_thb']:,.0f})",
        f"📈 Total P&L: ${s['total_unrealized_pnl_usd']:+,.2f} ({s['total_unrealized_pnl_pct']:+.2f}%)",
        f"⚡ 1D Change: ${s['total_day_change_usd']:+,.2f} ({s['total_day_change_pct']:+.2f}%)",
        f"💱 FX: 1 USD = {fx:.2f} THB",
        "────────────────────",
    ]
    if not holdings:
        lines.append("Your portfolio is empty. Tap 'Update Port' (!trade) to add holdings.")
    else:
        for h in holdings:
            tag_badge = f" [{h['strategy_tag'].upper()}]" if h.get("strategy_tag") else ""
            lines.append(
                f"🔹 {h['ticker']}{tag_badge} ({h['weight_pct']:.1f}%)\n"
                f"   {h['shares']} sh @ ${h['avg_cost_usd']:,.2f} → Now ${h['current_price_usd']:,.2f} ({h['day_change_pct']:+.2f}%)\n"
                f"   Val: ${h['market_value_usd']:,.2f} | P&L: ${h['unrealized_pnl_usd']:+,.2f} ({h['unrealized_pnl_pct']:+.2f}%)"
            )
    return "\n".join(lines)


@router.post("/webhooks/line")
async def line_webhook_endpoint(
    request: Request,
    x_line_signature: Optional[str] = Header(None, alias="X-Line-Signature"),
) -> Dict[str, Any]:
    body_bytes = await request.body()
    try:
        events = line_plugin.verify_and_parse_webhook(
            body_bytes=body_bytes, signature=x_line_signature or ""
        )
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    if not events:
        return {"ok": True, "processed": 0}

    settings = get_settings()
    whitelisted_uid = (settings.get("line_user_id") or "").strip()
    processed = 0

    for ev in events:
        sender_uid = (ev.get("user_id") or "").strip()
        reply_token = ev.get("reply_token")
        ev_type = ev.get("event_type")
        text = (ev.get("text") or "").strip()

        # 1. Check 1-Time 6-Digit Account Linking Command ("LINK 123456")
        if ev_type == "text":
            link_match = LINK_CMD_REGEX.match(text)
            if link_match:
                code_sent = link_match.group(1)
                expected_code = (settings.get("line_link_code") or "").strip()
                exp_iso = (settings.get("line_link_code_expires_at") or "").strip()
                now_str = datetime.now(timezone.utc).isoformat()
                if expected_code and code_sent == expected_code and exp_iso >= now_str and sender_uid:
                    settings = update_settings(
                        {
                            "line_user_id": sender_uid,
                            "line_enabled": True,
                            "line_link_code": "",
                            "line_link_code_expires_at": "",
                        }
                    )
                    whitelisted_uid = sender_uid
                    await line_plugin.send_chat_reply(
                        reply_token=reply_token,
                        user_id=sender_uid,
                        text=f"✅ Personal LINE account linked!\nYour whitelisted LINE User ID is:\n{sender_uid}",
                    )
                    processed += 1
                    continue

        # 2. Enforce Strict Owner Whitelist (Ignore any non-whitelisted LINE user)
        if not whitelisted_uid or sender_uid != whitelisted_uid:
            logger.warning(
                "Ignored LINE event from non-whitelisted userId=%s", sender_uid
            )
            continue

        # Normalize Rich Menu text triggers (!port, !advice, !trade, !run) into action names
        action: Optional[str] = None
        action_params: Dict[str, List[str]] = {}

        if ev_type == "postback":
            pb_raw = ev.get("postback_data") or ""
            action_params = parse_qs(pb_raw)
            action = (action_params.get("action") or [None])[0]
        elif ev_type == "text":
            low_txt = text.lower()
            if low_txt in ("!port", "/port", "action=view_port"):
                action = "view_port"
            elif low_txt in ("!advice", "/advice", "action=view_advice"):
                action = "view_advice"
            elif low_txt in ("!trade", "/trade", "!edit", "action=open_trade_form"):
                action = "open_trade_form"
            elif low_txt in ("!run", "/run", "action=run_briefing"):
                action = "run_briefing"

        # 3. Handle Rich Menu & Postback Actions
        if action == "view_port":
            port_text = await _format_portfolio_for_line()
            await line_plugin.send_chat_reply(reply_token, sender_uid, port_text)
            processed += 1
            continue

        if action == "view_advice":
            latest = get_latest_session(channel="line")
            if not latest:
                await line_plugin.send_chat_reply(
                    reply_token,
                    sender_uid,
                    "No daily briefing has been generated yet. Tap 'Run Briefing' (!run) to generate one now.",
                )
            else:
                chunks = line_plugin.format_session_digest_chunks(latest)
                await line_plugin.send_message_objects(
                    reply_token,
                    sender_uid,
                    [{"type": "text", "text": c} for c in chunks[:5]],
                )
            processed += 1
            continue

        if action == "open_trade_form":
            ticket = create_line_magic_ticket(ttl_minutes=5)
            base_url = _resolve_public_base_url(request)
            form_url = f"{base_url}/?line_ticket={ticket}&mode=quick-trade"
            await line_plugin.send_trade_form_card(reply_token, sender_uid, form_url)
            processed += 1
            continue

        if action == "confirm_trade":
            try:
                side = (action_params.get("side") or ["BUY"])[0]
                ticker = (action_params.get("ticker") or [""])[0]
                shares = float((action_params.get("shares") or ["0"])[0])
                price = float((action_params.get("price") or ["0"])[0])
                tag_param = (action_params.get("strategy_tag") or [""])[0].strip() or None
                calc = apply_transaction(
                    ticker=ticker,
                    side=side,
                    shares=shares,
                    price_usd=price,
                    strategy_tag=tag_param,
                )
                broadcast_event("portfolio_updated", {"reason": "line_trade", "ticker": calc["ticker"]})
                tag_line = (
                    f"• Strategy: {calc['strategy_tag'].upper()}\n"
                    if calc.get("strategy_tag")
                    else ""
                )
                await dispatch_event_notification(
                    event_id="portfolio_updated",
                    title=f"LINE Trade Confirmed: {calc['side']} {calc['ticker']}",
                    details=(
                        f"• Order: {calc['side']} {calc['transaction_shares']} {calc['ticker']} @ ${calc['transaction_price_usd']:,.2f}\n"
                        f"{tag_line}"
                        f"• New Net Holding: {calc['new_shares']} sh @ ${calc['new_avg_cost_usd']:,.4f} avg (${calc['new_net_cost_usd']:,.2f})"
                    ),
                )
                await line_plugin.send_chat_reply(
                    reply_token,
                    sender_uid,
                    (
                        f"✅ PORTFOLIO UPDATED ({calc['ticker']})\n"
                        f"• Trade: {calc['side']} {calc['transaction_shares']} sh @ ${calc['transaction_price_usd']:,.2f}\n"
                        f"{tag_line}"
                        f"• New Net Shares: {calc['new_shares']}\n"
                        f"• New Avg Cost: ${calc['new_avg_cost_usd']:,.4f}/sh\n"
                        f"• New Net Cost: ${calc['new_net_cost_usd']:,.2f}"
                    ),
                )
            except Exception as exc:
                await line_plugin.send_chat_reply(
                    reply_token, sender_uid, f"⚠️ Failed to confirm trade: {exc}"
                )
            processed += 1
            continue

        if action == "cancel_trade":
            await line_plugin.send_chat_reply(
                reply_token,
                sender_uid,
                "❌ Trade cancelled. No changes were made to your portfolio.",
            )
            processed += 1
            continue

        if action == "run_briefing":
            try:
                run_res = await run_daily_briefing_pipeline(
                    send_notification=False,
                    refresh_news=True,
                    reset_chat=True,
                    source="line",
                )
                chunks = line_plugin.format_session_digest_chunks(run_res["session"])
                await line_plugin.send_message_objects(
                    reply_token,
                    sender_uid,
                    [{"type": "text", "text": c} for c in chunks[:5]],
                )
            except BriefingInProgressError:
                await line_plugin.send_chat_reply(
                    reply_token,
                    sender_uid,
                    "⏳ A daily briefing is already running. Please wait a moment and tap !advice once it completes.",
                )
            processed += 1
            continue

        # 4. Check Regex Trade Command ("BUY MELI 0.25 2010" or "BUY NVDA 2 140 CORE")
        if ev_type == "text":
            trade_match = TRADE_CMD_REGEX.match(text)
            if trade_match:
                side_str, ticker_str, shares_str, price_str, tag_str = trade_match.groups()
                try:
                    prev = preview_transaction(
                        ticker=ticker_str,
                        side=side_str,
                        shares=float(shares_str),
                        price_usd=float(price_str),
                        strategy_tag=tag_str,
                    )
                    if prev["new_shares"] > 1e-8 and not prev.get("strategy_tag"):
                        await line_plugin.send_chat_reply(
                            reply_token,
                            sender_uid,
                            (
                                f"⚠️ Strategy tag is required before buying a new stock ({prev['ticker']}).\n"
                                f"Reply with: {prev['side']} {prev['ticker']} {shares_str} {price_str} CORE\n"
                                f"(Allowed tags: CORE = Long-Term, SATELLITE = Medium-Term, TRADE = Short-Term)"
                            ),
                        )
                        processed += 1
                        continue
                    fx_data = await get_usd_thb_rate(force_refresh=False)
                    await line_plugin.send_trade_confirm_card(
                        reply_token=reply_token,
                        user_id=sender_uid,
                        preview=prev,
                        fx_rate=float(fx_data["rate"]),
                    )
                except ValueError as exc:
                    await line_plugin.send_chat_reply(
                        reply_token, sender_uid, f"⚠️ Trade Preview Error: {exc}"
                    )
                processed += 1
                continue

            # 5. Otherwise, route to AI Advisor on today's separated LINE chat session
            latest = get_latest_session(channel="line")
            if not latest or not is_session_chat_ready(latest):
                await line_plugin.send_chat_reply(
                    reply_token=reply_token,
                    user_id=sender_uid,
                    text="Chat is currently locked because no AI briefing advice has been generated yet. Tap !run on the Rich Menu first.",
                )
                continue

            try:
                chat_res = await chat_with_advisor(
                    session_id=latest["id"],
                    user_message=text,
                    channel="line",
                )
                reply_text = chat_res["assistant_message"]["content"]
                await line_plugin.send_chat_reply(
                    reply_token=reply_token,
                    user_id=sender_uid,
                    text=reply_text,
                )
                processed += 1
            except Exception as exc:
                logger.warning("LINE chat failed (not saved to DB): %s", exc)
                await line_plugin.send_chat_reply(
                    reply_token=reply_token,
                    user_id=sender_uid,
                    text=f"⚠️ Could not process message right now (not saved to history): {exc}",
                )

    return {"ok": True, "processed": processed}

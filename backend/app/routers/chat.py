import asyncio
from collections import OrderedDict
from datetime import datetime, timezone
import hmac
import logging
import re
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request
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
    preview_transaction,
    update_settings,
)
from app.plugins.line_plugin import consume_trade_confirm_nonce, line_plugin
from app.routers.auth import require_auth
from app.services.ai_advisor import (
    ChatCancelledError,
    SessionConflictError,
    build_scout_directive,
    cancel_active_chat_request,
    chat_with_advisor,
)
from app.services.ai_cfo import chat_with_cfo_strategist, run_money_plan_cfo_review
from app.services.concurrency import (
    BriefingInProgressError,
    CfoReviewInProgressError,
    broadcast_event,
    is_briefing_running,
    is_web_scout_running,
    register_chat_entry,
    unregister_chat_entry,
)
from app.services.event_notifier import dispatch_event_notification
from app.services.market_data import get_usd_thb_rate
from app.services.market_discovery import build_full_scout_dossier
from app.services.pipeline import get_enriched_portfolio, run_daily_briefing_pipeline
from app.services.security import redact_url_secrets

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["chat"])

_SEEN_LINE_EVENT_IDS: "OrderedDict[str, float]" = OrderedDict()
_LINE_LINK_FAIL_COUNT = 0
_SAFE_HOST_RE = re.compile(r"^[A-Za-z0-9.\-]+(?::\d{1,5})?$")

TRADE_CMD_REGEX = re.compile(
    r"^(BUY|SELL)\s+([A-Za-z0-9.\-]+)\s+(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)(?:\s+(CORE|SATELLITE|TRADE))?$",
    re.IGNORECASE,
)
CASH_CMD_REGEX = re.compile(
    r"^(DEPOSIT|WITHDRAW)\s+(\d+(?:\.\d+)?)(?:\s+(.+))?$",
    re.IGNORECASE,
)
LINK_CMD_REGEX = re.compile(r"^LINK[-\s:]+(\d{6})$", re.IGNORECASE)


class WebChatRequest(BaseModel):
    message: str = Field("", max_length=8000)
    images: Optional[List[str]] = Field(
        None, max_length=3, description="Optional base64 image data URIs (max 3) for vision models"
    )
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
    focus: Optional[str] = Field(
        "all",
        max_length=32,
        description="Scout focus lens: 'all' | 'core' | 'etf' | 'trades'",
    )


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

    scout_focus = (payload.focus or "all").strip().lower()
    if scout_focus not in ("all", "core", "etf", "trades"):
        scout_focus = "all"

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
        dossier_parts, display_prompt, watch_cnt, scan_cnt, scout_meta = await build_full_scout_dossier(
            focus=scout_focus,
            finnhub_key=finnhub_key,
            port_data=port,
        )
        logger.info(
            "Scout dossier (%s) built in %dms (watchlist=%s, etfs=%s, core=%s)",
            scout_focus,
            scout_meta.get("data_prep_ms", 0),
            scout_meta.get("watchlist_tickers"),
            scout_meta.get("etf_candidates"),
            scout_meta.get("core_candidates"),
        )
        return dossier_parts, display_prompt, watch_cnt, scan_cnt, scout_meta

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
            extra_system_instruction=build_scout_directive(scout_focus),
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
            images=payload.images,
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
    raw_proto = (request.headers.get("X-Forwarded-Proto") or request.url.scheme or "https").split(",")[0].strip().lower()
    proto = raw_proto if raw_proto in ("http", "https") else "https"
    raw_host = (request.headers.get("X-Forwarded-Host") or request.headers.get("Host") or "localhost:8000").split(",")[0].strip()
    host = raw_host if _SAFE_HOST_RE.match(raw_host) else "localhost:8000"
    return f"{proto}://{host}"


async def _format_portfolio_for_line() -> str:
    port = await get_enriched_portfolio(force_refresh=False)
    fx = float(port["fx"]["rate"])
    s = port["summary"]
    holdings = port["holdings"]
    cash_usd = float(s.get("available_cash_usd", 0.0))

    lines = [
        "📊 STONKS LIVE PORTFOLIO",
        f"💼 Total Capital: ${s.get('total_capital_usd', 0.0):,.2f} (฿{s.get('total_capital_thb', 0.0):,.0f})",
        f"💰 Equities: ${s['total_market_value_usd']:,.2f}",
        f"🏦 Cash: ${cash_usd:,.2f} ({s.get('cash_pct_of_capital', 0.0):.1f}% of capital)",
    ]
    if s.get("is_cash_negative"):
        lines.append(
            f"⚠️ INVALID CASH (-${s.get('cash_deficit_usd', 0.0):,.2f}): Register a DEPOSIT to reconcile!"
        )
    lines.extend(
        [
            f"🏆 All-Time P&L: ${s.get('all_time_pnl_usd', 0.0):+,.2f} ({s.get('all_time_return_pct', 0.0):+.2f}%)",
            f"   Open: ${s['total_unrealized_pnl_usd']:+,.2f} | Realized: ${s.get('realized_pnl_usd', 0.0):+,.2f}",
            f"⚡ 1D Change: ${s['total_day_change_usd']:+,.2f} ({s['total_day_change_pct']:+.2f}%)",
            f"💱 FX: 1 USD = {fx:.2f} THB",
            "────────────────────",
        ]
    )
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
    background_tasks: BackgroundTasks,
    x_line_signature: Optional[str] = Header(None, alias="X-Line-Signature"),
) -> Dict[str, Any]:
    global _LINE_LINK_FAIL_COUNT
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
        event_id = str(ev.get("event_id") or "").strip()
        if event_id:
            if event_id in _SEEN_LINE_EVENT_IDS:
                continue
            _SEEN_LINE_EVENT_IDS[event_id] = datetime.now(timezone.utc).timestamp()
            while len(_SEEN_LINE_EVENT_IDS) > 512:
                _SEEN_LINE_EVENT_IDS.popitem(last=False)

        sender_uid = (ev.get("user_id") or "").strip()
        reply_token = ev.get("reply_token")
        ev_type = ev.get("event_type")
        text = (ev.get("text") or "").strip()

        # 1. Check 1-Time 6-Digit Account Linking Command ("LINK 123456") with constant-time check & lockout
        if ev_type == "text":
            link_match = LINK_CMD_REGEX.match(text)
            if link_match:
                code_sent = link_match.group(1)
                expected_code = (settings.get("line_link_code") or "").strip()
                exp_iso = (settings.get("line_link_code_expires_at") or "").strip()
                now_str = datetime.now(timezone.utc).isoformat()
                if expected_code and exp_iso >= now_str and sender_uid:
                    if hmac.compare_digest(code_sent, expected_code):
                        _LINE_LINK_FAIL_COUNT = 0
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
                    _LINE_LINK_FAIL_COUNT += 1
                    if _LINE_LINK_FAIL_COUNT >= 5:
                        _LINE_LINK_FAIL_COUNT = 0
                        settings = update_settings(
                            {"line_link_code": "", "line_link_code_expires_at": ""}
                        )
                        logger.warning("Cleared LINE link code after 5 failed LINK attempts.")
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
            elif low_txt in ("!scout", "/scout", "!diversify", "/diversify", "action=scout"):
                action = "scout_ideas"
            elif low_txt in ("!plan", "/plan", "!cfo", "/cfo", "action=view_plan"):
                action = "view_plan"
            elif low_txt.startswith(("!plan ", "/plan ", "!cfo ", "/cfo ")):
                action = "chat_plan"
                action_params["question"] = [text.split(None, 1)[1].strip()]

        # 3. Handle Rich Menu & Postback Actions (long-running LLM jobs run in BackgroundTasks for instant ACK)
        if action == "chat_plan":
            question = (action_params.get("question") or [""])[0].strip()

            async def _run_chat_plan(q: str, rtok: Optional[str], uid: str) -> None:
                try:
                    res = await chat_with_cfo_strategist(user_message=q, channel="line")
                    await line_plugin.send_chat_reply(rtok, uid, res["assistant_message"]["content"])
                except Exception as exc:
                    await line_plugin.send_chat_reply(
                        rtok, uid, f"⚠️ Could not reach your Money Plan strategist right now: {redact_url_secrets(exc)}"
                    )

            background_tasks.add_task(_run_chat_plan, question, reply_token, sender_uid)
            processed += 1
            continue

        if action == "view_plan":
            async def _run_view_plan(rtok: Optional[str], uid: str) -> None:
                try:
                    cfo_res = await run_money_plan_cfo_review(digest_type="line_plan", send_line=False)
                    digest = cfo_res["digest"]
                    chunks = line_plugin.format_cfo_digest_chunks(
                        markdown_content=digest["markdown_content"],
                        total_net_worth_thb=float(digest["total_net_worth_thb"]),
                        goal_progress_pct=float(digest["goal_progress_pct"]),
                        runway_months=float(digest["runway_months"]),
                        digest_type="line_plan",
                    )
                    await line_plugin.send_message_objects(
                        rtok, uid, [{"type": "text", "text": c} for c in chunks[:5]]
                    )
                except CfoReviewInProgressError:
                    await line_plugin.send_chat_reply(
                        rtok, uid, "⏳ Your Personal CFO review is already running. Please wait a moment and try again."
                    )
                except Exception as exc:
                    await line_plugin.send_chat_reply(
                        rtok, uid, f"⚠️ Could not run Personal CFO review right now: {redact_url_secrets(exc)}"
                    )

            background_tasks.add_task(_run_view_plan, reply_token, sender_uid)
            processed += 1
            continue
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
            nonce = (action_params.get("nonce") or [""])[0]
            if not consume_trade_confirm_nonce(nonce):
                await line_plugin.send_chat_reply(
                    reply_token,
                    sender_uid,
                    "⚠️ This trade confirmation has already been processed or expired (10m limit).",
                )
                processed += 1
                continue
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
                pnl_line = (
                    f"• Realized P&L: ${calc['realized_pnl_usd']:+,.2f}\n"
                    if calc["event_type"] == "SELL"
                    else ""
                )
                cash_warn = (
                    "\n⚠️ Cash balance is negative — register a DEPOSIT to reconcile."
                    if calc.get("is_cash_negative")
                    else ""
                )
                await dispatch_event_notification(
                    event_id="portfolio_updated",
                    title=f"LINE Trade Confirmed: {calc['side']} {calc['ticker']}",
                    details=(
                        f"• Order: {calc['side']} {calc['transaction_shares']} {calc['ticker']} @ ${calc['transaction_price_usd']:,.2f}\n"
                        f"{tag_line}"
                        f"{pnl_line}"
                        f"• Cash Balance: ${calc['new_cash_usd']:,.2f}\n"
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
                        f"{pnl_line}"
                        f"• New Net Shares: {calc['new_shares']}\n"
                        f"• New Avg Cost: ${calc['new_avg_cost_usd']:,.4f}/sh\n"
                        f"• Resulting Cash: ${calc['new_cash_usd']:,.2f}{cash_warn}"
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

        if action == "scout_ideas":
            latest = get_latest_session(channel="line")
            if not latest or not is_session_chat_ready(latest):
                await line_plugin.send_chat_reply(
                    reply_token=reply_token,
                    user_id=sender_uid,
                    text="Run a daily briefing first (!run) so Opportunity Scout has your full portfolio context.",
                )
            else:
                finnhub_key = (settings.get("finnhub_api_key") or "").strip()

                async def _run_scout(sid: int, fkey: str, rtok: Optional[str], uid: str) -> None:
                    try:
                        dossier_parts, display_prompt, _, _, _ = await build_full_scout_dossier(
                            focus="all", finnhub_key=fkey
                        )
                        scout_res = await chat_with_advisor(
                            session_id=sid,
                            user_message="\n".join(dossier_parts),
                            display_user_message=display_prompt,
                            extra_system_instruction=build_scout_directive("all"),
                            channel="line",
                            mode="scout",
                        )
                        await line_plugin.send_chat_reply(
                            reply_token=rtok, user_id=uid, text=scout_res["assistant_message"]["content"]
                        )
                    except Exception as exc:
                        await line_plugin.send_chat_reply(
                            reply_token=rtok, user_id=uid, text=f"⚠️ Could not run Market Scout right now: {redact_url_secrets(exc)}"
                        )

                background_tasks.add_task(_run_scout, latest["id"], finnhub_key, reply_token, sender_uid)
            processed += 1
            continue

        if action == "run_briefing":
            async def _run_brief(rtok: Optional[str], uid: str) -> None:
                try:
                    run_res = await run_daily_briefing_pipeline(
                        send_notification=False, refresh_news=True, reset_chat=True, source="line"
                    )
                    if not run_res.get("ai_failed"):
                        chunks = line_plugin.format_session_digest_chunks(run_res["session"])
                        await line_plugin.send_message_objects(
                            rtok, uid, [{"type": "text", "text": c} for c in chunks[:5]]
                        )
                except BriefingInProgressError:
                    await line_plugin.send_chat_reply(
                        rtok, uid, "⏳ A daily briefing is already running. Please wait a moment and tap !advice once it completes."
                    )

            background_tasks.add_task(_run_brief, reply_token, sender_uid)
            processed += 1
            continue

        # 4. Check Regex Cash / Trade Commands ("DEPOSIT 500", "BUY MELI 0.25 2010", "BUY NVDA 2 140 CORE")
        if ev_type == "text":
            cash_match = CASH_CMD_REGEX.match(text)
            if cash_match:
                ev_str, amt_str, note_str = cash_match.groups()
                try:
                    calc = apply_transaction(
                        side=ev_str.upper(),
                        amount_usd=float(amt_str),
                        notes=(note_str or "").strip(),
                    )
                    broadcast_event("portfolio_updated", {"reason": "line_cash", "ticker": "CASH"})
                    await line_plugin.send_chat_reply(
                        reply_token,
                        sender_uid,
                        (
                            f"✅ CASH LEDGER UPDATED\n"
                            f"• Event: {calc['event_type']} ${calc['amount_usd']:,.2f}\n"
                            f"• Resulting Cash: ${calc['new_cash_usd']:,.2f}"
                        ),
                    )
                except ValueError as exc:
                    await line_plugin.send_chat_reply(
                        reply_token, sender_uid, f"⚠️ Cash Ledger Error: {exc}"
                    )
                processed += 1
                continue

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

            async def _run_line_chat(sid: int, msg_text: str, rtok: Optional[str], uid: str) -> None:
                try:
                    chat_res = await chat_with_advisor(
                        session_id=sid, user_message=msg_text, channel="line"
                    )
                    await line_plugin.send_chat_reply(
                        reply_token=rtok, user_id=uid, text=chat_res["assistant_message"]["content"]
                    )
                except Exception as exc:
                    logger.warning("LINE chat failed (not saved to DB): %s", redact_url_secrets(exc))
                    await line_plugin.send_chat_reply(
                        reply_token=rtok,
                        user_id=uid,
                        text=f"⚠️ Could not process message right now (not saved to history): {redact_url_secrets(exc)}",
                    )

            background_tasks.add_task(_run_line_chat, latest["id"], text, reply_token, sender_uid)
            processed += 1

    return {"ok": True, "processed": processed}

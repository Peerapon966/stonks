from collections import OrderedDict
from datetime import datetime, timezone
import hmac
import logging
import re
from typing import Any, Awaitable, Callable, Dict, List, NoReturn, Optional, Tuple, Type
from urllib.parse import parse_qs

from app.http import (
    BackgroundTasks,
    Field,
    HTTPException,
    JSONResponse,
    Request,
    Response,
    Router,
    parse_validated,
    path_int,
)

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
    run_cancellable_task,
    unregister_chat_entry,
)
from app.services.event_notifier import dispatch_event_notification
from app.services.market_data import get_usd_thb_rate
from app.services.market_discovery import build_full_scout_dossier
from app.services.pipeline import get_enriched_portfolio, run_daily_briefing_pipeline
from app.services.security import redact_url_secrets

logger = logging.getLogger(__name__)

router = Router(prefix="/api")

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


_WEB_CHAT_SCHEMA = {
    "message": Field("str", default="", max_len=8000),
    "images": Field("list", default=None, nullable=True, max_len=3, item_kind="str"),
    "session_id": Field("int", default=None, nullable=True),
    "request_id": Field("str", default=None, nullable=True, max_len=128),
}

_CANCEL_CHAT_SCHEMA = {
    "request_id": Field("str", required=True, min_len=1, max_len=128),
}

_SCOUT_SCHEMA = {
    "session_id": Field("int", default=None, nullable=True),
    "request_id": Field("str", default=None, nullable=True, max_len=128),
    "focus": Field("str", default="all", nullable=True, max_len=32),
}


_LINE_TEXT_ACTIONS: Dict[str, str] = {
    cmd: act
    for act, cmds in (
        ("view_port", ("!port", "/port", "action=view_port")),
        ("view_advice", ("!advice", "/advice", "action=view_advice")),
        ("open_trade_form", ("!trade", "/trade", "!edit", "action=open_trade_form")),
        ("run_briefing", ("!run", "/run", "action=run_briefing")),
        ("scout_ideas", ("!scout", "/scout", "!diversify", "/diversify", "action=scout")),
        ("view_plan", ("!plan", "/plan", "!cfo", "/cfo", "action=view_plan")),
    )
    for cmd in cmds
}


def _require_ready_web_session(session_id: Optional[int], err_msg: str) -> Dict[str, Any]:
    sess = (
        get_latest_session(channel="web")
        if session_id is None
        else get_session_by_id(session_id, channel="web")
    )
    if not sess or not is_session_chat_ready(sess):
        raise HTTPException(status_code=400, detail=err_msg)
    return sess


def _raise_chat_http_error(exc: Exception) -> NoReturn:
    if isinstance(exc, ChatCancelledError):
        raise HTTPException(status_code=499, detail=str(exc)) from exc
    if isinstance(exc, SessionConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if isinstance(exc, RuntimeError):
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    raise exc


def _enqueue_line_task(
    background_tasks: BackgroundTasks,
    reply_token: Optional[str],
    user_id: str,
    runner: Callable[[], Awaitable[Optional[Tuple[str, Any]]]],
    error_prefix: str = "",
    *,
    busy_exc: Optional[Type[BaseException]] = None,
    busy_msg: str = "",
    log_warning: bool = False,
) -> None:
    """Enqueue an async LINE background job with uniform reply/chunks dispatch & error handling."""
    async def _task() -> None:
        try:
            outcome = await runner()
            if outcome is None:
                return
            kind, data = outcome
            if kind == "chunks":
                await line_plugin.send_message_objects(
                    reply_token, user_id, [{"type": "text", "text": c} for c in data[:5]]
                )
            else:
                await line_plugin.send_chat_reply(reply_token=reply_token, user_id=user_id, text=data)
        except Exception as exc:
            if busy_exc is not None and isinstance(exc, busy_exc):
                await line_plugin.send_chat_reply(reply_token, user_id, busy_msg)
                return
            if log_warning:
                logger.warning("LINE chat failed (not saved to DB): %s", redact_url_secrets(exc))
            if error_prefix:
                await line_plugin.send_chat_reply(
                    reply_token=reply_token,
                    user_id=user_id,
                    text=f"{error_prefix}: {redact_url_secrets(exc)}",
                )

    background_tasks.add_task(_task)


@router.post("/chat/cancel", auth_dep=require_auth)
async def cancel_web_chat_endpoint(request: Request) -> Dict[str, Any]:
    payload = await parse_validated(request, _CANCEL_CHAT_SCHEMA)
    return {"ok": True, "cancelled": cancel_active_chat_request(payload["request_id"])}


@router.post("/chat/scout", auth_dep=require_auth)
async def scout_opportunities_endpoint(request: Request) -> Dict[str, Any]:
    """On-demand Opportunity Scout: combines user's Watchlist + live US auto-scanner."""
    payload = await parse_validated(request, _SCOUT_SCHEMA)
    target_session = _require_ready_web_session(
        payload["session_id"],
        "Run a daily briefing first so the advisor has your full portfolio context.",
    )
    target_session_id = target_session["id"]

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

    scout_focus = (payload["focus"] or "all").strip().lower()
    if scout_focus not in ("all", "core", "etf", "trades"):
        scout_focus = "all"

    scout_entry = register_chat_entry(
        session_id=target_session_id,
        channel="web",
        request_id=payload["request_id"],
        mode="scout",
        initial_status="prep",
    )

    async def _build_scout_dossier() -> tuple[list[str], str, int, int, Dict[str, Any]]:
        finnhub_key = (get_settings().get("finnhub_api_key") or "").strip()
        port = await get_enriched_portfolio(force_refresh=False)
        res_tuple = await build_full_scout_dossier(
            focus=scout_focus, finnhub_key=finnhub_key, port_data=port
        )
        scout_meta = res_tuple[4]
        logger.info(
            "Scout dossier (%s) built in %dms (watchlist=%s, etfs=%s, core=%s)",
            scout_focus,
            scout_meta.get("data_prep_ms", 0),
            scout_meta.get("watchlist_tickers"),
            scout_meta.get("etf_candidates"),
            scout_meta.get("core_candidates"),
        )
        return res_tuple

    try:
        completed, prep_res = await run_cancellable_task(
            _build_scout_dossier(),
            scout_entry.cancel_event,
            is_disconnected_cb=request.is_disconnected,
            poll_interval=0.15,
        )
        if not completed:
            if scout_entry.cancel_reason == "briefing_reset":
                raise SessionConflictError(
                    "Today's briefing was refreshed while Opportunity Scout was scanning. Reloading the latest briefing."
                )
            raise ChatCancelledError("Opportunity Scout cancelled.")
        dossier_parts, display_prompt, watch_cnt, scan_cnt, scout_meta = prep_res

        res = await chat_with_advisor(
            session_id=target_session_id,
            user_message="\n".join(dossier_parts),
            display_user_message=display_prompt,
            extra_system_instruction=build_scout_directive(scout_focus),
            channel="web",
            is_disconnected_cb=request.is_disconnected,
            request_id=payload["request_id"],
            mode="scout",
            pre_registered_entry=scout_entry,
        )
        return {
            "session_id": target_session_id,
            "user_message": res["user_message"],
            "assistant_message": res["assistant_message"],
            "watchlist_count": watch_cnt,
            "scanned_count": scan_cnt,
            "scout_meta": scout_meta,
            "session": get_session_by_id(target_session_id, channel="web"),
        }
    except (ChatCancelledError, SessionConflictError, ValueError, RuntimeError) as exc:
        _raise_chat_http_error(exc)
    finally:
        unregister_chat_entry(scout_entry)


@router.post("/chat", auth_dep=require_auth)
async def web_chat_endpoint(request: Request) -> Dict[str, Any]:
    payload = await parse_validated(request, _WEB_CHAT_SCHEMA)
    target_session_id = (
        payload["session_id"]
        if payload["session_id"] is not None
        else _require_ready_web_session(
            None, "Chat is disabled until daily AI advice has been generated."
        )["id"]
    )
    try:
        res = await chat_with_advisor(
            session_id=target_session_id,
            user_message=payload["message"],
            channel="web",
            is_disconnected_cb=request.is_disconnected,
            request_id=payload["request_id"],
            images=payload["images"],
        )
        return {
            "session_id": target_session_id,
            "user_message": res["user_message"],
            "assistant_message": res["assistant_message"],
            "session": get_session_by_id(target_session_id, channel="web"),
        }
    except (ChatCancelledError, SessionConflictError, ValueError, RuntimeError) as exc:
        _raise_chat_http_error(exc)


@router.delete("/chat/sessions/{session_id}/messages/{message_id}", auth_dep=require_auth)
async def delete_chat_turn_endpoint(request: Request) -> Dict[str, Any]:
    session_id = path_int(request, "session_id")
    message_id = path_int(request, "message_id")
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
async def line_webhook_endpoint(request: Request) -> Response:
    global _LINE_LINK_FAIL_COUNT
    background_tasks = BackgroundTasks()
    x_line_signature = request.headers.get("X-Line-Signature")
    body_bytes = await request.body()
    try:
        events = line_plugin.verify_and_parse_webhook(
            body_bytes=body_bytes, signature=x_line_signature or ""
        )
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    if not events:
        return JSONResponse({"ok": True, "processed": 0})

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
            action = _LINE_TEXT_ACTIONS.get(low_txt)
            if action is None and low_txt.startswith(("!plan ", "/plan ", "!cfo ", "/cfo ")):
                action = "chat_plan"
                action_params["question"] = [text.split(None, 1)[1].strip()]

        # 3. Handle Rich Menu & Postback Actions (long-running LLM jobs run in BackgroundTasks for instant ACK)
        if action == "chat_plan":
            question = (action_params.get("question") or [""])[0].strip()

            async def _run_chat_plan(q: str = question) -> Tuple[str, str]:
                res = await chat_with_cfo_strategist(user_message=q, channel="line")
                return ("text", res["assistant_message"]["content"])

            _enqueue_line_task(
                background_tasks, reply_token, sender_uid, _run_chat_plan,
                "⚠️ Could not reach your Money Plan strategist right now",
            )
            processed += 1
            continue

        if action == "view_plan":
            async def _run_view_plan() -> Tuple[str, List[str]]:
                cfo_res = await run_money_plan_cfo_review(digest_type="line_plan", send_line=False)
                digest = cfo_res["digest"]
                return ("chunks", line_plugin.format_cfo_digest_chunks(
                    markdown_content=digest["markdown_content"],
                    total_net_worth_thb=float(digest["total_net_worth_thb"]),
                    goal_progress_pct=float(digest["goal_progress_pct"]),
                    runway_months=float(digest["runway_months"]),
                    digest_type="line_plan",
                ))

            _enqueue_line_task(
                background_tasks, reply_token, sender_uid, _run_view_plan,
                "⚠️ Could not run Personal CFO review right now",
                busy_exc=CfoReviewInProgressError,
                busy_msg="⏳ Your Personal CFO review is already running. Please wait a moment and try again.",
            )
            processed += 1
            continue

        if action == "view_port":
            await line_plugin.send_chat_reply(reply_token, sender_uid, await _format_portfolio_for_line())
            processed += 1
            continue

        if action == "view_advice":
            latest = get_latest_session(channel="line")
            if not latest:
                await line_plugin.send_chat_reply(
                    reply_token, sender_uid,
                    "No daily briefing has been generated yet. Tap 'Run Briefing' (!run) to generate one now.",
                )
            else:
                chunks = line_plugin.format_session_digest_chunks(latest)
                await line_plugin.send_message_objects(
                    reply_token, sender_uid, [{"type": "text", "text": c} for c in chunks[:5]]
                )
            processed += 1
            continue

        if action == "open_trade_form":
            ticket = create_line_magic_ticket(ttl_minutes=5)
            form_url = f"{_resolve_public_base_url(request)}/?line_ticket={ticket}&mode=quick-trade"
            await line_plugin.send_trade_form_card(reply_token, sender_uid, form_url)
            processed += 1
            continue

        if action == "confirm_trade":
            nonce = (action_params.get("nonce") or [""])[0]
            if not consume_trade_confirm_nonce(nonce):
                await line_plugin.send_chat_reply(
                    reply_token, sender_uid,
                    "⚠️ This trade confirmation has already been processed or expired (10m limit).",
                )
                processed += 1
                continue
            try:
                calc = apply_transaction(
                    ticker=(action_params.get("ticker") or [""])[0],
                    side=(action_params.get("side") or ["BUY"])[0],
                    shares=float((action_params.get("shares") or ["0"])[0]),
                    price_usd=float((action_params.get("price") or ["0"])[0]),
                    strategy_tag=(action_params.get("strategy_tag") or [""])[0].strip() or None,
                )
                broadcast_event("portfolio_updated", {"reason": "line_trade", "ticker": calc["ticker"]})
                common_meta = "".join(
                    x for x in (
                        f"• Strategy: {calc['strategy_tag'].upper()}\n" if calc.get("strategy_tag") else "",
                        f"• Realized P&L: ${calc['realized_pnl_usd']:+,.2f}\n" if calc["event_type"] == "SELL" else "",
                    ) if x
                )
                cash_warn = "\n⚠️ Cash balance is negative — register a DEPOSIT to reconcile." if calc.get("is_cash_negative") else ""
                await dispatch_event_notification(
                    event_id="portfolio_updated",
                    title=f"LINE Trade Confirmed: {calc['side']} {calc['ticker']}",
                    details=(
                        f"• Order: {calc['side']} {calc['transaction_shares']} {calc['ticker']} @ ${calc['transaction_price_usd']:,.2f}\n"
                        f"{common_meta}"
                        f"• Cash Balance: ${calc['new_cash_usd']:,.2f}\n"
                        f"• New Net Holding: {calc['new_shares']} sh @ ${calc['new_avg_cost_usd']:,.4f} avg (${calc['new_net_cost_usd']:,.2f})"
                    ),
                )
                await line_plugin.send_chat_reply(
                    reply_token, sender_uid,
                    (
                        f"✅ PORTFOLIO UPDATED ({calc['ticker']})\n"
                        f"• Trade: {calc['side']} {calc['transaction_shares']} sh @ ${calc['transaction_price_usd']:,.2f}\n"
                        f"{common_meta}"
                        f"• New Net Shares: {calc['new_shares']}\n"
                        f"• New Avg Cost: ${calc['new_avg_cost_usd']:,.4f}/sh\n"
                        f"• Resulting Cash: ${calc['new_cash_usd']:,.2f}{cash_warn}"
                    ),
                )
            except Exception as exc:
                await line_plugin.send_chat_reply(reply_token, sender_uid, f"⚠️ Failed to confirm trade: {exc}")
            processed += 1
            continue

        if action == "cancel_trade":
            await line_plugin.send_chat_reply(
                reply_token, sender_uid, "❌ Trade cancelled. No changes were made to your portfolio."
            )
            processed += 1
            continue

        if action == "scout_ideas":
            latest = get_latest_session(channel="line")
            if not latest or not is_session_chat_ready(latest):
                await line_plugin.send_chat_reply(
                    reply_token=reply_token, user_id=sender_uid,
                    text="Run a daily briefing first (!run) so Opportunity Scout has your full portfolio context.",
                )
            else:
                finnhub_key = (settings.get("finnhub_api_key") or "").strip()

                async def _run_scout(sid: int = latest["id"], fkey: str = finnhub_key) -> Tuple[str, str]:
                    dossier_parts, display_prompt, _, _, _ = await build_full_scout_dossier(focus="all", finnhub_key=fkey)
                    scout_res = await chat_with_advisor(
                        session_id=sid, user_message="\n".join(dossier_parts),
                        display_user_message=display_prompt,
                        extra_system_instruction=build_scout_directive("all"),
                        channel="line", mode="scout",
                    )
                    return ("text", scout_res["assistant_message"]["content"])

                _enqueue_line_task(
                    background_tasks, reply_token, sender_uid, _run_scout,
                    "⚠️ Could not run Market Scout right now",
                )
            processed += 1
            continue

        if action == "run_briefing":
            async def _run_brief() -> Optional[Tuple[str, List[str]]]:
                run_res = await run_daily_briefing_pipeline(
                    send_notification=False, refresh_news=True, reset_chat=True, source="line"
                )
                if not run_res.get("ai_failed"):
                    return ("chunks", line_plugin.format_session_digest_chunks(run_res["session"]))
                return None

            _enqueue_line_task(
                background_tasks, reply_token, sender_uid, _run_brief,
                busy_exc=BriefingInProgressError,
                busy_msg="⏳ A daily briefing is already running. Please wait a moment and tap !advice once it completes.",
            )
            processed += 1
            continue

        # 4. Check Regex Cash / Trade Commands ("DEPOSIT 500", "BUY MELI 0.25 2010", "BUY NVDA 2 140 CORE")
        if ev_type == "text":
            if cash_match := CASH_CMD_REGEX.match(text):
                ev_str, amt_str, note_str = cash_match.groups()
                try:
                    calc = apply_transaction(
                        side=ev_str.upper(), amount_usd=float(amt_str), notes=(note_str or "").strip()
                    )
                    broadcast_event("portfolio_updated", {"reason": "line_cash", "ticker": "CASH"})
                    reply_msg = (
                        f"✅ CASH LEDGER UPDATED\n"
                        f"• Event: {calc['event_type']} ${calc['amount_usd']:,.2f}\n"
                        f"• Resulting Cash: ${calc['new_cash_usd']:,.2f}"
                    )
                except ValueError as exc:
                    reply_msg = f"⚠️ Cash Ledger Error: {exc}"
                await line_plugin.send_chat_reply(reply_token, sender_uid, reply_msg)
                processed += 1
                continue

            if trade_match := TRADE_CMD_REGEX.match(text):
                side_str, ticker_str, shares_str, price_str, tag_str = trade_match.groups()
                try:
                    prev = preview_transaction(
                        ticker=ticker_str, side=side_str, shares=float(shares_str),
                        price_usd=float(price_str), strategy_tag=tag_str,
                    )
                    if prev["new_shares"] > 1e-8 and not prev.get("strategy_tag"):
                        await line_plugin.send_chat_reply(
                            reply_token, sender_uid,
                            f"⚠️ Strategy tag is required before buying a new stock ({prev['ticker']}).\n"
                            f"Reply with: {prev['side']} {prev['ticker']} {shares_str} {price_str} CORE\n"
                            "(Allowed tags: CORE = Long-Term, SATELLITE = Medium-Term, TRADE = Short-Term)",
                        )
                    else:
                        fx_data = await get_usd_thb_rate(force_refresh=False)
                        await line_plugin.send_trade_confirm_card(
                            reply_token=reply_token, user_id=sender_uid, preview=prev, fx_rate=float(fx_data["rate"])
                        )
                except ValueError as exc:
                    await line_plugin.send_chat_reply(reply_token, sender_uid, f"⚠️ Trade Preview Error: {exc}")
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

            async def _run_line_chat(sid: int = latest["id"], msg_text: str = text) -> Tuple[str, str]:
                chat_res = await chat_with_advisor(session_id=sid, user_message=msg_text, channel="line")
                return ("text", chat_res["assistant_message"]["content"])

            _enqueue_line_task(
                background_tasks, reply_token, sender_uid, _run_line_chat,
                "⚠️ Could not process message right now (not saved to history)",
                log_warning=True,
            )
            processed += 1

    return JSONResponse({"ok": True, "processed": processed}, background=background_tasks)

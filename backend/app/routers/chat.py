from collections import OrderedDict
from datetime import datetime, timezone
import hmac, logging, re
from typing import Any, Awaitable, Callable, Dict, List, NoReturn, Optional, Tuple, Type
from urllib.parse import parse_qs

from app.database import (
    apply_transaction, create_line_magic_ticket, delete_chat_turn, get_env_var,
    get_latest_session, get_session_by_id, get_settings, is_session_chat_ready,
    preview_transaction, update_settings,
)
from app.http import BackgroundTasks, Field, HTTPException, JSONResponse, Request, Response, Router, parse_validated, path_int
from app.plugins.line_plugin import consume_trade_confirm_nonce, line_plugin
from app.routers.auth import require_auth
from app.services.ai_advisor import (
    ChatCancelledError, SessionConflictError, build_scout_directive,
    cancel_active_chat_request, chat_with_advisor,
)
from app.services.ai_cfo import chat_with_cfo_strategist, run_money_plan_cfo_review
from app.services.concurrency import (
    BriefingInProgressError, CfoReviewInProgressError, broadcast_event, is_briefing_running,
    is_web_scout_running, register_chat_entry, run_cancellable_task, unregister_chat_entry,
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
TRADE_CMD_REGEX = re.compile(r"^(BUY|SELL)\s+([A-Za-z0-9.\-]+)\s+(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)(?:\s+(CORE|SATELLITE|TRADE))?$", re.IGNORECASE)
CASH_CMD_REGEX = re.compile(r"^(DEPOSIT|WITHDRAW)\s+(\d+(?:\.\d+)?)(?:\s+(.+))?$", re.IGNORECASE)
LINK_CMD_REGEX = re.compile(r"^LINK[-\s:]+(\d{6})$", re.IGNORECASE)

_WEB_CHAT_SCHEMA = {"message": Field("str", default="", max_len=8000), "images": Field("list", default=None, nullable=True, max_len=3, item_kind="str"), "session_id": Field("int", default=None, nullable=True), "request_id": Field("str", default=None, nullable=True, max_len=128)}
_CANCEL_CHAT_SCHEMA = {"request_id": Field("str", required=True, min_len=1, max_len=128)}
_SCOUT_SCHEMA = {"session_id": Field("int", default=None, nullable=True), "request_id": Field("str", default=None, nullable=True, max_len=128), "focus": Field("str", default="all", nullable=True, max_len=32)}
_LINE_TEXT_ACTIONS: Dict[str, str] = {
    cmd: act for act, cmds in (
        ("view_port", ("!port", "/port", "action=view_port")),
        ("view_advice", ("!advice", "/advice", "action=view_advice")),
        ("open_trade_form", ("!trade", "/trade", "!edit", "action=open_trade_form")),
        ("run_briefing", ("!run", "/run", "action=run_briefing")),
        ("scout_ideas", ("!scout", "/scout", "!diversify", "/diversify", "action=scout")),
        ("view_plan", ("!plan", "/plan", "!cfo", "/cfo", "action=view_plan")),
    ) for cmd in cmds
}


def _require_ready_web_session(session_id: Optional[int], err_msg: str) -> Dict[str, Any]:
    sess = get_latest_session("web") if session_id is None else get_session_by_id(session_id, "web")
    if not sess or not is_session_chat_ready(sess): raise HTTPException(status_code=400, detail=err_msg)
    return sess


def _raise_chat_http_error(exc: Exception) -> NoReturn:
    for cls, code in ((ChatCancelledError, 499), (SessionConflictError, 409), (ValueError, 400), (RuntimeError, 502)):
        if isinstance(exc, cls): raise HTTPException(status_code=code, detail=str(exc)) from exc
    raise exc


def _enqueue_line_task(bg: BackgroundTasks, reply_token: Optional[str], user_id: str, runner: Callable[[], Awaitable[Optional[Tuple[str, Any]]]], error_prefix: str = "", *, busy_exc: Optional[Type[BaseException]] = None, busy_msg: str = "", log_warning: bool = False) -> None:
    async def _task() -> None:
        try:
            if (out := await runner()) is None: return
            kind, data = out
            if kind == "chunks": await line_plugin.send_message_objects(reply_token, user_id, [{"type": "text", "text": c} for c in data[:5]])
            else: await line_plugin.send_chat_reply(reply_token, user_id, data)
        except Exception as exc:
            if busy_exc is not None and isinstance(exc, busy_exc):
                await line_plugin.send_chat_reply(reply_token, user_id, busy_msg)
                return
            if log_warning: logger.warning("LINE chat failed (not saved to DB): %s", redact_url_secrets(exc))
            if error_prefix: await line_plugin.send_chat_reply(reply_token, user_id, f"{error_prefix}: {redact_url_secrets(exc)}")
    bg.add_task(_task)


@router.post("/chat/cancel", auth_dep=require_auth)
async def cancel_web_chat_endpoint(request: Request) -> Dict[str, Any]:
    return {"ok": True, "cancelled": cancel_active_chat_request((await parse_validated(request, _CANCEL_CHAT_SCHEMA))["request_id"])}


@router.post("/chat/scout", auth_dep=require_auth)
async def scout_opportunities_endpoint(request: Request) -> Dict[str, Any]:
    p = await parse_validated(request, _SCOUT_SCHEMA)
    sess = _require_ready_web_session(p["session_id"], "Run a daily briefing first so the advisor has your full portfolio context.")
    sid = sess["id"]
    if is_briefing_running(trading_date=sess["trading_date"]):
        raise HTTPException(status_code=409, detail="Today's daily briefing is currently refreshing. Please wait a moment for the new briefing to finish.")
    if is_web_scout_running(sid):
        raise HTTPException(status_code=409, detail="Opportunity Scout is already running in another session — syncing live here.")
    focus = (p["focus"] or "all").strip().lower()
    focus = focus if focus in ("all", "core", "etf", "trades") else "all"
    entry = register_chat_entry(sid, "web", p["request_id"], mode="scout", initial_status="prep")

    async def _prep() -> tuple[list[str], str, int, int, Dict[str, Any]]:
        port = await get_enriched_portfolio(force_refresh=False)
        res = await build_full_scout_dossier(focus, (get_settings().get("finnhub_api_key") or "").strip(), port)
        logger.info("Scout dossier (%s) built in %dms", focus, res[4].get("data_prep_ms", 0))
        return res

    try:
        ok, prep = await run_cancellable_task(_prep(), entry.cancel_event, is_disconnected_cb=request.is_disconnected, poll_interval=0.15)
        if not ok:
            if entry.cancel_reason == "briefing_reset": raise SessionConflictError("Today's briefing was refreshed while Opportunity Scout was scanning. Reloading the latest briefing.")
            raise ChatCancelledError("Opportunity Scout cancelled.")
        dossier_parts, display_prompt, watch_cnt, scan_cnt, scout_meta = prep
        res = await chat_with_advisor(sid, "\n".join(dossier_parts), "web", request.is_disconnected, p["request_id"], display_prompt, build_scout_directive(focus), "scout", entry)
        return {"session_id": sid, "user_message": res["user_message"], "assistant_message": res["assistant_message"], "watchlist_count": watch_cnt, "scanned_count": scan_cnt, "scout_meta": scout_meta, "session": get_session_by_id(sid, "web")}
    except (ChatCancelledError, SessionConflictError, ValueError, RuntimeError) as exc:
        _raise_chat_http_error(exc)
    finally:
        unregister_chat_entry(entry)


@router.post("/chat", auth_dep=require_auth)
async def web_chat_endpoint(request: Request) -> Dict[str, Any]:
    p = await parse_validated(request, _WEB_CHAT_SCHEMA)
    sid = p["session_id"] if p["session_id"] is not None else _require_ready_web_session(None, "Chat is disabled until daily AI advice has been generated.")["id"]
    try:
        res = await chat_with_advisor(sid, p["message"], "web", request.is_disconnected, p["request_id"], images=p["images"])
        return {"session_id": sid, "user_message": res["user_message"], "assistant_message": res["assistant_message"], "session": get_session_by_id(sid, "web")}
    except (ChatCancelledError, SessionConflictError, ValueError, RuntimeError) as exc:
        _raise_chat_http_error(exc)


@router.delete("/chat/sessions/{session_id}/messages/{message_id}", auth_dep=require_auth)
async def delete_chat_turn_endpoint(request: Request) -> Dict[str, Any]:
    sid, mid = path_int(request, "session_id"), path_int(request, "message_id")
    if not (deleted := delete_chat_turn(sid, mid, "web")):
        raise HTTPException(status_code=404, detail="Message not found in session.")
    if upd := get_session_by_id(sid, "web"):
        broadcast_event("chat_session_updated", {"session_id": sid, "reason": "turn_deleted", "completed_request_id": None, "session": upd})
    return {"deleted_count": deleted, "session": upd}


def _resolve_public_base_url(request: Request) -> str:
    if cfg := get_env_var("STONKS_PUBLIC_APP_URL").rstrip("/"): return cfg
    proto = (request.headers.get("X-Forwarded-Proto") or request.url.scheme or "https").split(",")[0].strip().lower()
    raw_h = (request.headers.get("X-Forwarded-Host") or request.headers.get("Host") or "localhost:8000").split(",")[0].strip()
    return f"{proto if proto in ('http', 'https') else 'https'}://{raw_h if _SAFE_HOST_RE.match(raw_h) else 'localhost:8000'}"


async def _format_portfolio_for_line() -> str:
    port = await get_enriched_portfolio(force_refresh=False)
    fx, s, holdings = float(port["fx"]["rate"]), port["summary"], port["holdings"]
    lines = [
        "📊 STONKS LIVE PORTFOLIO",
        f"💼 Total Capital: ${s.get('total_capital_usd', 0):,.2f} (฿{s.get('total_capital_thb', 0):,.0f})",
        f"💰 Equities: ${s['total_market_value_usd']:,.2f}",
        f"🏦 Cash: ${float(s.get('available_cash_usd', 0)):,.2f} ({s.get('cash_pct_of_capital', 0):.1f}% of capital)",
        *([] if not s.get("is_cash_negative") else [f"⚠️ INVALID CASH (-${s.get('cash_deficit_usd', 0):,.2f}): Register a DEPOSIT to reconcile!"]),
        f"🏆 All-Time P&L: ${s.get('all_time_pnl_usd', 0):+,.2f} ({s.get('all_time_return_pct', 0):+.2f}%)",
        f"   Open: ${s['total_unrealized_pnl_usd']:+,.2f} | Realized: ${s.get('realized_pnl_usd', 0):+,.2f}",
        f"⚡ 1D Change: ${s['total_day_change_usd']:+,.2f} ({s['total_day_change_pct']:+.2f}%)",
        f"💱 FX: 1 USD = {fx:.2f} THB", "────────────────────",
    ]
    if not holdings: lines.append("Your portfolio is empty. Tap 'Update Port' (!trade) to add holdings.")
    else:
        for h in holdings:
            tag = f" [{h['strategy_tag'].upper()}]" if h.get("strategy_tag") else ""
            lines.append(f"🔹 {h['ticker']}{tag} ({h['weight_pct']:.1f}%)\n   {h['shares']} sh @ ${h['avg_cost_usd']:,.2f} → Now ${h['current_price_usd']:,.2f} ({h['day_change_pct']:+.2f}%)\n   Val: ${h['market_value_usd']:,.2f} | P&L: ${h['unrealized_pnl_usd']:+,.2f} ({h['unrealized_pnl_pct']:+.2f}%)")
    return "\n".join(lines)


@router.post("/webhooks/line")
async def line_webhook_endpoint(request: Request) -> Response:
    global _LINE_LINK_FAIL_COUNT
    bg = BackgroundTasks()
    try: events = line_plugin.verify_and_parse_webhook(await request.body(), request.headers.get("X-Line-Signature") or "")
    except ValueError as exc: raise HTTPException(status_code=401, detail=str(exc)) from exc
    if not events: return JSONResponse({"ok": True, "processed": 0})

    settings = get_settings()
    whitelisted_uid, processed = (settings.get("line_user_id") or "").strip(), 0
    for ev in events:
        if eid := str(ev.get("event_id") or "").strip():
            if eid in _SEEN_LINE_EVENT_IDS: continue
            _SEEN_LINE_EVENT_IDS[eid] = datetime.now(timezone.utc).timestamp()
            while len(_SEEN_LINE_EVENT_IDS) > 512: _SEEN_LINE_EVENT_IDS.popitem(last=False)

        uid, rtok, ev_type, text = (ev.get("user_id") or "").strip(), ev.get("reply_token"), ev.get("event_type"), (ev.get("text") or "").strip()
        if ev_type == "text" and (lm := LINK_CMD_REGEX.match(text)):
            exp_code, exp_iso = (settings.get("line_link_code") or "").strip(), (settings.get("line_link_code_expires_at") or "").strip()
            if exp_code and exp_iso >= datetime.now(timezone.utc).isoformat() and uid:
                if hmac.compare_digest(lm.group(1), exp_code):
                    _LINE_LINK_FAIL_COUNT = 0
                    settings = update_settings({"line_user_id": uid, "line_enabled": True, "line_link_code": "", "line_link_code_expires_at": ""})
                    whitelisted_uid = uid
                    await line_plugin.send_chat_reply(rtok, uid, f"✅ Personal LINE account linked!\nYour whitelisted LINE User ID is:\n{uid}")
                    processed += 1
                else:
                    _LINE_LINK_FAIL_COUNT += 1
                    if _LINE_LINK_FAIL_COUNT >= 5:
                        _LINE_LINK_FAIL_COUNT = 0
                        settings = update_settings({"line_link_code": "", "line_link_code_expires_at": ""})
                        logger.warning("Cleared LINE link code after 5 failed LINK attempts.")
            continue

        if not whitelisted_uid or uid != whitelisted_uid:
            logger.warning("Ignored LINE event from non-whitelisted userId=%s", uid)
            continue

        action, params = None, {}
        if ev_type == "postback":
            params = parse_qs(ev.get("postback_data") or "")
            action = (params.get("action") or [None])[0]
        elif ev_type == "text":
            low = text.lower()
            action = _LINE_TEXT_ACTIONS.get(low)
            if action is None and low.startswith(("!plan ", "/plan ", "!cfo ", "/cfo ")):
                action, params["question"] = "chat_plan", [text.split(None, 1)[1].strip()]

        if action == "chat_plan":
            q = (params.get("question") or [""])[0].strip()
            _enqueue_line_task(bg, rtok, uid, lambda q=q: _cfo_line_reply(q), "⚠️ Could not reach your Money Plan strategist right now")
        elif action == "view_plan":
            _enqueue_line_task(bg, rtok, uid, _view_plan_chunks, "⚠️ Could not run Personal CFO review right now", busy_exc=CfoReviewInProgressError, busy_msg="⏳ Your Personal CFO review is already running. Please wait a moment and try again.")
        elif action == "view_port":
            await line_plugin.send_chat_reply(rtok, uid, await _format_portfolio_for_line())
        elif action == "view_advice":
            if not (latest := get_latest_session("line")):
                await line_plugin.send_chat_reply(rtok, uid, "No daily briefing has been generated yet. Tap 'Run Briefing' (!run) to generate one now.")
            else:
                await line_plugin.send_message_objects(rtok, uid, [{"type": "text", "text": c} for c in line_plugin.format_session_digest_chunks(latest)[:5]])
        elif action == "open_trade_form":
            await line_plugin.send_trade_form_card(rtok, uid, f"{_resolve_public_base_url(request)}/?line_ticket={create_line_magic_ticket(5)}&mode=quick-trade")
        elif action == "confirm_trade":
            await _handle_confirm_trade(rtok, uid, params)
        elif action == "cancel_trade":
            await line_plugin.send_chat_reply(rtok, uid, "❌ Trade cancelled. No changes were made to your portfolio.")
        elif action == "scout_ideas":
            if not (latest := get_latest_session("line")) or not is_session_chat_ready(latest):
                await line_plugin.send_chat_reply(rtok, uid, "Run a daily briefing first (!run) so Opportunity Scout has your full portfolio context.")
            else:
                fkey = (settings.get("finnhub_api_key") or "").strip()
                _enqueue_line_task(bg, rtok, uid, lambda sid=latest["id"], fk=fkey: _scout_line_reply(sid, fk), "⚠️ Could not run Market Scout right now")
        elif action == "run_briefing":
            _enqueue_line_task(bg, rtok, uid, _run_brief_chunks, busy_exc=BriefingInProgressError, busy_msg="⏳ A daily briefing is already running. Please wait a moment and tap !advice once it completes.")
        elif ev_type == "text" and (cm := CASH_CMD_REGEX.match(text)):
            ev_s, amt_s, note_s = cm.groups()
            try:
                calc = apply_transaction(side=ev_s.upper(), amount_usd=float(amt_s), notes=(note_s or "").strip())
                broadcast_event("portfolio_updated", {"reason": "line_cash", "ticker": "CASH"})
                msg = f"✅ CASH LEDGER UPDATED\n• Event: {calc['event_type']} ${calc['amount_usd']:,.2f}\n• Resulting Cash: ${calc['new_cash_usd']:,.2f}"
            except ValueError as exc: msg = f"⚠️ Cash Ledger Error: {exc}"
            await line_plugin.send_chat_reply(rtok, uid, msg)
        elif ev_type == "text" and (tm := TRADE_CMD_REGEX.match(text)):
            s_str, t_str, sh_str, px_str, tag_str = tm.groups()
            try:
                prev = preview_transaction(t_str, s_str, float(sh_str), float(px_str), tag_str)
                if prev["new_shares"] > 1e-8 and not prev.get("strategy_tag"):
                    await line_plugin.send_chat_reply(rtok, uid, f"⚠️ Strategy tag is required before buying a new stock ({prev['ticker']}).\nReply with: {prev['side']} {prev['ticker']} {sh_str} {px_str} CORE\n(Allowed tags: CORE = Long-Term, SATELLITE = Medium-Term, TRADE = Short-Term)")
                else:
                    await line_plugin.send_trade_confirm_card(rtok, uid, prev, float((await get_usd_thb_rate(False))["rate"]))
            except ValueError as exc:
                await line_plugin.send_chat_reply(rtok, uid, f"⚠️ Trade Preview Error: {exc}")
        elif ev_type == "text":
            if not (latest := get_latest_session("line")) or not is_session_chat_ready(latest):
                await line_plugin.send_chat_reply(rtok, uid, "Chat is currently locked because no AI briefing advice has been generated yet. Tap !run on the Rich Menu first.")
                continue
            _enqueue_line_task(bg, rtok, uid, lambda sid=latest["id"], t=text: _advisor_line_reply(sid, t), "⚠️ Could not process message right now (not saved to history)", log_warning=True)
        else:
            continue
        processed += 1
    return JSONResponse({"ok": True, "processed": processed}, background=bg)


async def _cfo_line_reply(q: str) -> Tuple[str, str]:
    return ("text", (await chat_with_cfo_strategist(q, "line"))["assistant_message"]["content"])


async def _view_plan_chunks() -> Tuple[str, List[str]]:
    d = (await run_money_plan_cfo_review("line_plan", False))["digest"]
    return ("chunks", line_plugin.format_cfo_digest_chunks(d["markdown_content"], float(d["total_net_worth_thb"]), float(d["goal_progress_pct"]), float(d["runway_months"]), "line_plan"))


async def _scout_line_reply(sid: int, fkey: str) -> Tuple[str, str]:
    parts, disp, _, _, _ = await build_full_scout_dossier("all", fkey)
    return ("text", (await chat_with_advisor(sid, "\n".join(parts), "line", display_user_message=disp, extra_system_instruction=build_scout_directive("all"), mode="scout"))["assistant_message"]["content"])


async def _run_brief_chunks() -> Optional[Tuple[str, List[str]]]:
    res = await run_daily_briefing_pipeline(False, refresh_news=True, reset_chat=True, source="line")
    return None if res.get("ai_failed") else ("chunks", line_plugin.format_session_digest_chunks(res["session"]))


async def _advisor_line_reply(sid: int, txt: str) -> Tuple[str, str]:
    return ("text", (await chat_with_advisor(sid, txt, "line"))["assistant_message"]["content"])


async def _handle_confirm_trade(rtok: Optional[str], uid: str, params: Dict[str, List[str]]) -> None:
    if not consume_trade_confirm_nonce((params.get("nonce") or [""])[0]):
        await line_plugin.send_chat_reply(rtok, uid, "⚠️ This trade confirmation has already been processed or expired (10m limit).")
        return
    try:
        c = apply_transaction((params.get("ticker") or [""])[0], (params.get("side") or ["BUY"])[0], float((params.get("shares") or ["0"])[0]), float((params.get("price") or ["0"])[0]), (params.get("strategy_tag") or [""])[0].strip() or None)
        broadcast_event("portfolio_updated", {"reason": "line_trade", "ticker": c["ticker"]})
        meta = (f"• Strategy: {c['strategy_tag'].upper()}\n" if c.get("strategy_tag") else "") + (f"• Realized P&L: ${c['realized_pnl_usd']:+,.2f}\n" if c["event_type"] == "SELL" else "")
        warn = "\n⚠️ Cash balance is negative — register a DEPOSIT to reconcile." if c.get("is_cash_negative") else ""
        await dispatch_event_notification("portfolio_updated", f"LINE Trade Confirmed: {c['side']} {c['ticker']}", f"• Order: {c['side']} {c['transaction_shares']} {c['ticker']} @ ${c['transaction_price_usd']:,.2f}\n{meta}• Cash Balance: ${c['new_cash_usd']:,.2f}\n• New Net Holding: {c['new_shares']} sh @ ${c['new_avg_cost_usd']:,.4f} avg (${c['new_net_cost_usd']:,.2f})")
        await line_plugin.send_chat_reply(rtok, uid, f"✅ PORTFOLIO UPDATED ({c['ticker']})\n• Trade: {c['side']} {c['transaction_shares']} sh @ ${c['transaction_price_usd']:,.2f}\n{meta}• New Net Shares: {c['new_shares']}\n• New Avg Cost: ${c['new_avg_cost_usd']:,.4f}/sh\n• Resulting Cash: ${c['new_cash_usd']:,.2f}{warn}")
    except Exception as exc:
        await line_plugin.send_chat_reply(rtok, uid, f"⚠️ Failed to confirm trade: {exc}")

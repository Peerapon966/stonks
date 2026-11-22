from datetime import datetime, timezone
import logging
import re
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
    preview_transaction,
    update_settings,
)
from app.plugins.line_plugin import line_plugin
from app.routers.auth import require_auth
from app.services.ai_advisor import (
    ChatCancelledError,
    cancel_active_chat_request,
    chat_with_advisor,
)
from app.services.event_notifier import dispatch_event_notification
from app.services.market_data import get_usd_thb_rate
from app.services.pipeline import get_enriched_portfolio, run_daily_briefing_pipeline

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["chat"])

TRADE_CMD_REGEX = re.compile(
    r"^(BUY|SELL)\s+([A-Za-z0-9.\-]+)\s+(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)$",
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


@router.post("/chat/cancel", dependencies=[Depends(require_auth)])
async def cancel_web_chat_endpoint(payload: CancelChatRequest) -> Dict[str, Any]:
    cancelled = cancel_active_chat_request(payload.request_id)
    return {"ok": True, "cancelled": cancelled}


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
    return {
        "deleted_count": deleted_count,
        "session": updated_session,
    }


def _resolve_public_base_url(request: Request) -> str:
    configured = get_env_var("STONK_PUBLIC_APP_URL").rstrip("/")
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
        "📊 STONK LIVE PORTFOLIO",
        f"💰 Value: ${s['total_market_value_usd']:,.2f} (฿{s['total_market_value_thb']:,.0f})",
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
            lines.append(
                f"🔹 {h['ticker']} ({h['weight_pct']:.1f}%)\n"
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
                calc = apply_transaction(
                    ticker=ticker, side=side, shares=shares, price_usd=price
                )
                await dispatch_event_notification(
                    event_id="portfolio_updated",
                    title=f"LINE Trade Confirmed: {calc['side']} {calc['ticker']}",
                    details=(
                        f"• Order: {calc['side']} {calc['transaction_shares']} {calc['ticker']} @ ${calc['transaction_price_usd']:,.2f}\n"
                        f"• New Net Holding: {calc['new_shares']} sh @ ${calc['new_avg_cost_usd']:,.4f} avg (${calc['new_net_cost_usd']:,.2f})"
                    ),
                )
                await line_plugin.send_chat_reply(
                    reply_token,
                    sender_uid,
                    (
                        f"✅ PORTFOLIO UPDATED ({calc['ticker']})\n"
                        f"• Trade: {calc['side']} {calc['transaction_shares']} sh @ ${calc['transaction_price_usd']:,.2f}\n"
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
            run_res = await run_daily_briefing_pipeline(
                send_notification=False,
                refresh_news=True,
                reset_chat=True,
            )
            chunks = line_plugin.format_session_digest_chunks(run_res["session"])
            await line_plugin.send_message_objects(
                reply_token,
                sender_uid,
                [{"type": "text", "text": c} for c in chunks[:5]],
            )
            processed += 1
            continue

        # 4. Check Regex Trade Command ("BUY MELI 0.25 2010" or "SELL NVDA 5 140")
        if ev_type == "text":
            trade_match = TRADE_CMD_REGEX.match(text)
            if trade_match:
                side_str, ticker_str, shares_str, price_str = trade_match.groups()
                try:
                    prev = preview_transaction(
                        ticker=ticker_str,
                        side=side_str,
                        shares=float(shares_str),
                        price_usd=float(price_str),
                    )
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

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

from app.database import get_env_var, get_settings
from app.plugins.base import NotificationPlugin
from app.services.http_client import get_http_client

logger = logging.getLogger(__name__)

LINE_API_BASE = "https://api.line.me/v2/bot/message"
LINE_USER_ID_RE = re.compile(r"^U[0-9a-fA-F]{32}$")

# Single-use trade confirmation nonces (nonce -> expiry monotonic ts) to block double-tap/replay
_TRADE_CONFIRM_NONCES: Dict[str, float] = {}
_TRADE_NONCE_TTL_SECONDS = 600.0


def issue_trade_confirm_nonce() -> str:
    now = time.monotonic()
    for k in [k for k, exp in _TRADE_CONFIRM_NONCES.items() if exp < now]:
        _TRADE_CONFIRM_NONCES.pop(k, None)
    if len(_TRADE_CONFIRM_NONCES) >= 128:
        _TRADE_CONFIRM_NONCES.clear()
    nonce = secrets.token_urlsafe(12)
    _TRADE_CONFIRM_NONCES[nonce] = now + _TRADE_NONCE_TTL_SECONDS
    return nonce


def consume_trade_confirm_nonce(nonce: str) -> bool:
    clean = (nonce or "").strip()
    if not clean:
        return False
    exp = _TRADE_CONFIRM_NONCES.pop(clean, None)
    return bool(exp is not None and exp >= time.monotonic())


def _clean_markdown_for_line(md_text: str) -> str:
    """Convert Markdown headers/bold into clean readable plain text for LINE."""
    if not md_text:
        return ""
    text = re.sub(r"^#{1,4}\s*", "▪ ", md_text, flags=re.MULTILINE)
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    return text.strip()


def _chunk_text_for_line(text: str, max_len: int = 4500) -> List[str]:
    """Split text into chunks of at most max_len characters (max 5 chunks for LINE API)."""
    if len(text) <= max_len:
        return [text]
    chunks: List[str] = []
    remaining = text
    while remaining and len(chunks) < 5:
        if len(remaining) <= max_len:
            chunks.append(remaining)
            break
        split_idx = remaining.rfind("\n", 0, max_len)
        if split_idx <= 0:
            split_idx = max_len
        chunks.append(remaining[:split_idx].strip())
        remaining = remaining[split_idx:].strip()
    return chunks


class LineNotificationPlugin(NotificationPlugin):
    plugin_id = "line"
    display_name = "LINE Messaging API"
    description = (
        "Push daily pre-market briefings, receive security/system alerts, "
        "and interact via Rich Menu or 2-way AI chat."
    )

    def _get_credentials(self) -> Dict[str, Any]:
        s = get_settings()
        return {
            "enabled": bool(s.get("line_enabled", False)),
            "access_token": get_env_var("LINE_CHANNEL_ACCESS_TOKEN"),
            "channel_secret": get_env_var("LINE_CHANNEL_SECRET"),
            "user_id": (s.get("line_user_id") or "").strip(),
        }

    def validate_user_config(
        self, merged_settings: Dict[str, Any], incoming_payload: Dict[str, Any]
    ) -> Dict[str, str]:
        if "line_enabled" not in incoming_payload and "line_user_id" not in incoming_payload:
            return {}
        errors: Dict[str, str] = {}
        if "line_enabled" in incoming_payload and not isinstance(
            incoming_payload["line_enabled"], bool
        ):
            errors["line_enabled"] = "LINE enabled flag must be a boolean."
        if "line_user_id" in incoming_payload and not isinstance(
            incoming_payload["line_user_id"], str
        ):
            errors["line_user_id"] = "LINE User ID must be a string."
            return errors

        enabled = bool(merged_settings.get("line_enabled", False))
        uid = str(merged_settings.get("line_user_id") or "").strip()
        if enabled and not uid:
            errors["line_user_id"] = (
                "LINE User ID is required when LINE notifications are enabled "
                "(use the 6-digit Link Code or disable LINE)."
            )
        elif uid and not LINE_USER_ID_RE.match(uid):
            errors["line_user_id"] = (
                "Invalid LINE User ID format (must start with 'U' followed by 32 hex characters)."
            )
        return errors

    def is_configured_and_enabled(self) -> bool:
        creds = self._get_credentials()
        return bool(
            creds["enabled"]
            and creds["access_token"]
            and creds["channel_secret"]
            and creds["user_id"]
        )

    def get_plugin_manifest(self) -> Dict[str, Any]:
        creds = self._get_credentials()
        server_ready = bool(creds["access_token"] and creds["channel_secret"])
        return {
            "id": self.plugin_id,
            "label": self.display_name,
            "description": self.description,
            "configured": self.is_configured_and_enabled(),
            "server_ready": server_ready,
            "enabled_setting_key": "line_enabled",
            "commands_hint": ["!port", "!plan", "!advice", "!trade", "!run"],
            "supports_account_link_code": True,
            "link_command_prefix": "LINK",
            "fields": [
                {
                    "key": "line_user_id",
                    "label": "Your LINE User ID (U...)",
                    "type": "text",
                    "placeholder": "Uxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx (or use 6-Digit Link Code)",
                },
            ],
        }

    async def _push_message_objects(
        self, user_id: str, access_token: str, message_objects: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        if not message_objects:
            return {"ok": False, "error": "Empty message payload"}
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        }
        payload = {"to": user_id, "messages": message_objects[:5]}
        client = get_http_client()
        resp = await client.post(
            f"{LINE_API_BASE}/push", headers=headers, json=payload, timeout=15.0
        )
        if resp.status_code == 200:
            return {"ok": True}
        return {
            "ok": False,
            "status_code": resp.status_code,
            "error": f"LINE API returned HTTP {resp.status_code}",
        }

    async def _push_messages(
        self, user_id: str, access_token: str, texts: List[str]
    ) -> Dict[str, Any]:
        messages_payload = [{"type": "text", "text": t} for t in texts[:5] if t.strip()]
        return await self._push_message_objects(user_id, access_token, messages_payload)

    async def send_message_objects(
        self,
        reply_token: Optional[str],
        user_id: str,
        message_objects: List[Dict[str, Any]],
    ) -> bool:
        creds = self._get_credentials()
        access_token = creds["access_token"]
        if not access_token or not message_objects:
            return False

        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        }
        client = get_http_client()
        if reply_token:
            resp = await client.post(
                f"{LINE_API_BASE}/reply",
                headers=headers,
                json={
                    "replyToken": reply_token,
                    "messages": message_objects[:5],
                },
                timeout=15.0,
            )
            if resp.status_code == 200:
                return True
            logger.warning(
                "LINE replyToken failed (HTTP %s), falling back to push.",
                resp.status_code,
            )

        target_uid = user_id or creds["user_id"]
        if target_uid:
            res = await self._push_message_objects(
                target_uid, access_token, message_objects[:5]
            )
            return bool(res.get("ok"))
        return False

    async def send_daily_digest(self, session_data: Dict[str, Any]) -> Dict[str, Any]:
        creds = self._get_credentials()
        if not creds["enabled"]:
            return {"ok": False, "skipped": True, "reason": "LINE plugin disabled in settings"}
        if not creds["access_token"] or not creds["user_id"]:
            return {
                "ok": False,
                "skipped": True,
                "reason": "LINE access_token or user_id not configured",
            }

        all_chunks = self.format_session_digest_chunks(session_data)
        return await self._push_messages(
            user_id=creds["user_id"],
            access_token=creds["access_token"],
            texts=all_chunks[:5],
        )

    def format_session_digest_chunks(self, session_data: Dict[str, Any]) -> List[str]:
        """Format daily LINE push as a clean, advice-only strategist brief (no news dump)."""
        trading_date = session_data.get("trading_date", "")
        fx = float(session_data.get("usd_thb_rate_at_gen") or 34.5)
        port_items = session_data.get("portfolio_snapshot") or []
        advice_md = session_data.get("overall_advice_markdown") or ""

        total_val_usd = sum(float(h.get("market_value_usd", 0)) for h in port_items)
        total_cost_usd = sum(float(h.get("net_cost_usd", 0)) for h in port_items)
        total_pnl_usd = total_val_usd - total_cost_usd
        total_pnl_pct = ((total_pnl_usd / total_cost_usd) * 100.0) if total_cost_usd > 0 else 0.0
        total_val_thb = total_val_usd * fx

        clean_advice = _clean_markdown_for_line(advice_md)
        full_msg = (
            f"🎯 STONKS DAILY GAME PLAN ({trading_date})\n"
            f"💰 US Port: ${total_val_usd:,.2f} (฿{total_val_thb:,.0f}) | P&L: ${total_pnl_usd:+,.2f} ({total_pnl_pct:+.1f}%)\n"
            f"💱 FX: ฿{fx:.2f}/$\n"
            f"────────────────────\n"
            f"{clean_advice}\n\n"
            f"💬 Reply to talk strategy, or send !plan <question> for your Money Plan co-pilot."
        )
        return _chunk_text_for_line(full_msg)

    def format_cfo_digest_chunks(
        self,
        markdown_content: str,
        total_net_worth_thb: float,
        goal_progress_pct: float,
        runway_months: float,
        digest_type: str = "weekly",
    ) -> List[str]:
        header_title = (
            "🧭 STONKS WEEKLY MONEY PLAN"
            if digest_type == "weekly"
            else "🧠 PERSONAL CFO PLAN REVIEW"
        )
        clean_body = _clean_markdown_for_line(markdown_content)
        full_text = (
            f"{header_title}\n"
            f"💰 Net Worth: ฿{total_net_worth_thb:,.0f} ({goal_progress_pct:.1f}% of goal)\n"
            f"🛡️ Emergency Runway: {runway_months:.1f} mo\n"
            f"────────────────────\n"
            f"{clean_body}\n\n"
            f"💬 Send !plan anytime for an updated CFO review, or reply to chat."
        )
        return _chunk_text_for_line(full_text)

    async def send_cfo_digest(
        self,
        markdown_content: str,
        total_net_worth_thb: float,
        goal_progress_pct: float,
        runway_months: float,
        digest_type: str = "weekly",
    ) -> Dict[str, Any]:
        creds = self._get_credentials()
        if not creds["enabled"]:
            return {"ok": False, "skipped": True, "reason": "LINE plugin disabled in settings"}
        if not creds["access_token"] or not creds["user_id"]:
            return {
                "ok": False,
                "skipped": True,
                "reason": "LINE access_token or user_id not configured",
            }
        chunks = self.format_cfo_digest_chunks(
            markdown_content=markdown_content,
            total_net_worth_thb=total_net_worth_thb,
            goal_progress_pct=goal_progress_pct,
            runway_months=runway_months,
            digest_type=digest_type,
        )
        return await self._push_messages(
            user_id=creds["user_id"],
            access_token=creds["access_token"],
            texts=chunks[:5],
        )

    async def send_test_message(self) -> Dict[str, Any]:
        creds = self._get_credentials()
        if not creds["access_token"]:
            return {
                "ok": False,
                "error": "LINE messaging bot is not configured on the server yet.",
            }
        if not creds["user_id"]:
            return {
                "ok": False,
                "error": "Please link or enter your personal LINE User ID (U...) first.",
            }
        test_text = (
            "✅ Stonks LINE Notification Connected!\n\n"
            "• Daily pre-market briefings & calm weekly Money Plan pulses will be pushed here.\n"
            "• Rich Menu / chat commands: !port, !plan, !advice, !trade, !run\n"
            "• Any other message chats directly with your AI Advisor."
        )
        return await self._push_messages(
            user_id=creds["user_id"],
            access_token=creds["access_token"],
            texts=[test_text],
        )

    async def send_event_alert(self, title: str, details: str) -> Dict[str, Any]:
        creds = self._get_credentials()
        if not creds["enabled"] or not creds["access_token"] or not creds["user_id"]:
            return {"ok": False, "skipped": True}
        text = f"🔔 STONKS SECURITY / SYSTEM ALERT\n▪ {title}\n{details}"
        return await self._push_messages(
            user_id=creds["user_id"],
            access_token=creds["access_token"],
            texts=[text],
        )

    async def send_trade_form_card(
        self, reply_token: Optional[str], user_id: str, form_url: str
    ) -> bool:
        """Send a LINE Buttons Template card opening the 5-minute authenticated portfolio form."""
        # LINE URI action requires https:// (or line://) in template buttons
        if form_url.startswith("https://"):
            template_msg = {
                "type": "template",
                "altText": f"Open Portfolio Update Form (valid 5m): {form_url}",
                "template": {
                    "type": "buttons",
                    "title": "➕ Update Portfolio",
                    "text": "Tap below to open the 5-min authenticated form, or reply: BUY TICKER SHARES PRICE",
                    "actions": [
                        {
                            "type": "uri",
                            "label": "📝 Open Trade Form",
                            "uri": form_url,
                        }
                    ],
                },
            }
            return await self.send_message_objects(reply_token, user_id, [template_msg])

        # Fallback text message if using http://localhost during local dev
        text = (
            f"➕ UPDATE PORTFOLIO\n"
            f"────────────────────\n"
            f"📝 5-Minute Authenticated Form Link:\n{form_url}\n\n"
            f"💡 Or reply directly in chat with:\n"
            f"BUY <TICKER> <SHARES> <PRICE>\n"
            f"SELL <TICKER> <SHARES> <PRICE>\n"
            f"(Example: BUY MELI 0.25 2010)"
        )
        return await self.send_chat_reply(reply_token, user_id, text)

    async def send_trade_confirm_card(
        self,
        reply_token: Optional[str],
        user_id: str,
        preview: Dict[str, Any],
        fx_rate: float,
    ) -> bool:
        """Send a LINE Confirm Template card with [✅ Confirm] and [❌ Cancel] postback buttons."""
        side = preview["side"]
        ticker = preview["ticker"]
        t_shares = preview["transaction_shares"]
        t_price = preview["transaction_price_usd"]
        new_sh = preview["new_shares"]
        new_avg = preview["new_avg_cost_usd"]
        new_net = preview["new_net_cost_usd"]
        new_net_thb = new_net * fx_rate
        strat_tag = (preview.get("strategy_tag") or "").strip().lower()

        confirm_payload: Dict[str, Any] = {
            "action": "confirm_trade",
            "side": side,
            "ticker": ticker,
            "shares": t_shares,
            "price": t_price,
            "nonce": issue_trade_confirm_nonce(),
        }
        if strat_tag:
            confirm_payload["strategy_tag"] = strat_tag
        confirm_data = urlencode(confirm_payload)

        tag_line = f"• Strategy: {strat_tag.upper()}\n" if strat_tag else ""
        summary_text = (
            f"📋 TRADE PREVIEW ({side} {ticker})\n"
            f"• Order: {side} {t_shares} {ticker} @ ${t_price:,.2f}\n"
            f"{tag_line}"
            f"• Old Holding: {preview['old_shares']} sh @ ${preview['old_avg_cost_usd']:,.2f}\n"
            f"• New Net Holding: {new_sh} sh @ ${new_avg:,.4f}/sh\n"
            f"• New Net Cost: ${new_net:,.2f} (฿{new_net_thb:,.0f})"
        )

        # LINE Confirm template text max length is 240 chars, so send detailed breakdown + compact confirm card
        confirm_card = {
            "type": "template",
            "altText": summary_text,
            "template": {
                "type": "confirm",
                "text": (
                    f"Confirm {side} {t_shares} {ticker} @ ${t_price:,.2f}?\n"
                    f"New Net: {new_sh} sh (Avg ${new_avg:,.2f})"
                )[:235],
                "actions": [
                    {
                        "type": "postback",
                        "label": "✅ Confirm",
                        "data": confirm_data,
                        "displayText": f"Confirm {side} {t_shares} {ticker}",
                    },
                    {
                        "type": "postback",
                        "label": "❌ Cancel",
                        "data": "action=cancel_trade",
                        "displayText": "Cancel trade",
                    },
                ],
            },
        }
        return await self.send_message_objects(
            reply_token,
            user_id,
            [{"type": "text", "text": summary_text}, confirm_card],
        )

    def verify_and_parse_webhook(
        self, body_bytes: bytes, signature: str
    ) -> List[Dict[str, Any]]:
        creds = self._get_credentials()
        secret = creds["channel_secret"]
        if not secret:
            raise ValueError(
                "LINE Channel Secret is not configured; webhook signature verification failed."
            )
        if not signature:
            raise ValueError("Missing X-Line-Signature header.")

        mac = hmac.new(
            secret.encode("utf-8"), body_bytes, hashlib.sha256
        ).digest()
        expected_sig = base64.b64encode(mac).decode("utf-8")
        if not hmac.compare_digest(expected_sig, signature):
            raise ValueError("Invalid X-Line-Signature.")

        try:
            data = json.loads(body_bytes.decode("utf-8"))
        except Exception as exc:
            raise ValueError("Invalid LINE webhook JSON payload.") from exc
        if not isinstance(data, dict):
            raise ValueError("LINE webhook payload must be a JSON object.")
        incoming: List[Dict[str, Any]] = []
        for ev in data.get("events", []) or []:
            if not isinstance(ev, dict):
                continue
            delivery_ctx = ev.get("deliveryContext") or {}
            if isinstance(delivery_ctx, dict) and delivery_ctx.get("isRedelivery") is True:
                continue
            ev_type = ev.get("type")
            user_id = (ev.get("source") or {}).get("userId", "")
            reply_token = ev.get("replyToken")
            event_id = str(ev.get("webhookEventId") or "").strip()

            if ev_type == "message" and (ev.get("message") or {}).get("type") == "text":
                text = ((ev.get("message") or {}).get("text") or "").strip()
                if text:
                    incoming.append(
                        {
                            "event_id": event_id,
                            "event_type": "text",
                            "user_id": user_id,
                            "text": text,
                            "reply_token": reply_token,
                        }
                    )
            elif ev_type == "postback":
                pb_data = ((ev.get("postback") or {}).get("data") or "").strip()
                if pb_data:
                    incoming.append(
                        {
                            "event_id": event_id,
                            "event_type": "postback",
                            "user_id": user_id,
                            "postback_data": pb_data,
                            "reply_token": reply_token,
                        }
                    )
        return incoming

    async def send_chat_reply(
        self, reply_token: Optional[str], user_id: str, text: str
    ) -> bool:
        clean_reply = _clean_markdown_for_line(text)
        chunks = _chunk_text_for_line(clean_reply)
        messages_payload = [{"type": "text", "text": c} for c in chunks[:5]]
        return await self.send_message_objects(reply_token, user_id, messages_payload)


line_plugin = LineNotificationPlugin()

import base64, hashlib, hmac, json, logging, re, secrets, time
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

from app.database import get_env_var, get_settings
from app.services.http_client import get_http_client

logger = logging.getLogger(__name__)
LINE_API_BASE = "https://api.line.me/v2/bot/message"
LINE_USER_ID_RE = re.compile(r"^U[0-9a-fA-F]{32}$")
_TRADE_CONFIRM_NONCES: Dict[str, float] = {}
_TRADE_NONCE_TTL_SECONDS = 600.0


def issue_trade_confirm_nonce() -> str:
    now = time.monotonic()
    for k in [k for k, exp in _TRADE_CONFIRM_NONCES.items() if exp < now]: _TRADE_CONFIRM_NONCES.pop(k, None)
    if len(_TRADE_CONFIRM_NONCES) >= 128: _TRADE_CONFIRM_NONCES.clear()
    nonce = secrets.token_urlsafe(12)
    _TRADE_CONFIRM_NONCES[nonce] = now + _TRADE_NONCE_TTL_SECONDS
    return nonce


def consume_trade_confirm_nonce(nonce: str) -> bool:
    if not (clean := (nonce or "").strip()): return False
    exp = _TRADE_CONFIRM_NONCES.pop(clean, None)
    return bool(exp is not None and exp >= time.monotonic())


def _clean_markdown_for_line(md_text: str) -> str:
    if not md_text: return ""
    return re.sub(r"\*\*(.*?)\*\*", r"\1", re.sub(r"^#{1,4}\s*", "▪ ", md_text, flags=re.MULTILINE)).strip()


def _chunk_text_for_line(text: str, max_len: int = 4500) -> List[str]:
    if len(text) <= max_len: return [text]
    chunks, rem = [], text
    while rem and len(chunks) < 5:
        if len(rem) <= max_len:
            chunks.append(rem)
            break
        idx = rem.rfind("\n", 0, max_len)
        idx = idx if idx > 0 else max_len
        chunks.append(rem[:idx].strip())
        rem = rem[idx:].strip()
    return chunks


class LineNotificationPlugin:
    plugin_id = "line"
    display_name = "LINE Messaging API"
    description = "Push daily pre-market briefings, receive security/system alerts, and interact via Rich Menu or 2-way AI chat."

    def _get_credentials(self) -> Dict[str, Any]:
        s = get_settings()
        return {"enabled": bool(s.get("line_enabled", False)), "access_token": get_env_var("LINE_CHANNEL_ACCESS_TOKEN"), "channel_secret": get_env_var("LINE_CHANNEL_SECRET"), "user_id": (s.get("line_user_id") or "").strip()}

    def validate_user_config(self, merged: Dict[str, Any], incoming: Dict[str, Any]) -> Dict[str, str]:
        if "line_enabled" not in incoming and "line_user_id" not in incoming: return {}
        errors: Dict[str, str] = {}
        if "line_enabled" in incoming and not isinstance(incoming["line_enabled"], bool):
            errors["line_enabled"] = "LINE enabled flag must be a boolean."
        if "line_user_id" in incoming and not isinstance(incoming["line_user_id"], str):
            errors["line_user_id"] = "LINE User ID must be a string."
            return errors
        uid = str(merged.get("line_user_id") or "").strip()
        if bool(merged.get("line_enabled", False)) and not uid:
            errors["line_user_id"] = "LINE User ID is required when LINE notifications are enabled (use the 6-digit Link Code or disable LINE)."
        elif uid and not LINE_USER_ID_RE.match(uid):
            errors["line_user_id"] = "Invalid LINE User ID format (must start with 'U' followed by 32 hex characters)."
        return errors

    def is_configured_and_enabled(self) -> bool:
        c = self._get_credentials()
        return bool(c["enabled"] and c["access_token"] and c["channel_secret"] and c["user_id"])

    def get_plugin_manifest(self) -> Dict[str, Any]:
        c = self._get_credentials()
        return {
            "id": self.plugin_id, "label": self.display_name, "description": self.description,
            "configured": self.is_configured_and_enabled(), "server_ready": bool(c["access_token"] and c["channel_secret"]),
            "enabled_setting_key": "line_enabled", "commands_hint": ["!port", "!plan", "!advice", "!trade", "!run"],
            "supports_account_link_code": True, "link_command_prefix": "LINK",
            "fields": [{"key": "line_user_id", "label": "Your LINE User ID (U...)", "type": "text", "placeholder": "Uxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx (or use 6-Digit Link Code)"}],
        }

    @staticmethod
    def _auth_headers(token: str) -> Dict[str, str]:
        return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    async def _push_message_objects(self, user_id: str, token: str, objs: List[Dict[str, Any]]) -> Dict[str, Any]:
        if not objs: return {"ok": False, "error": "Empty message payload"}
        resp = await get_http_client().post(f"{LINE_API_BASE}/push", headers=self._auth_headers(token), json={"to": user_id, "messages": objs[:5]}, timeout=15.0)
        return {"ok": True} if resp.status_code == 200 else {"ok": False, "status_code": resp.status_code, "error": f"LINE API returned HTTP {resp.status_code}"}

    async def _push_messages(self, user_id: str, token: str, texts: List[str]) -> Dict[str, Any]:
        return await self._push_message_objects(user_id, token, [{"type": "text", "text": t} for t in texts[:5] if t.strip()])

    async def _push_if_enabled(self, texts: List[str]) -> Dict[str, Any]:
        c = self._get_credentials()
        if not c["enabled"]: return {"ok": False, "skipped": True, "reason": "LINE plugin disabled in settings"}
        if not c["access_token"] or not c["user_id"]: return {"ok": False, "skipped": True, "reason": "LINE access_token or user_id not configured"}
        return await self._push_messages(c["user_id"], c["access_token"], texts[:5])

    async def send_message_objects(self, reply_token: Optional[str], user_id: str, objs: List[Dict[str, Any]]) -> bool:
        c = self._get_credentials()
        if not c["access_token"] or not objs: return False
        if reply_token:
            resp = await get_http_client().post(f"{LINE_API_BASE}/reply", headers=self._auth_headers(c["access_token"]), json={"replyToken": reply_token, "messages": objs[:5]}, timeout=15.0)
            if resp.status_code == 200: return True
            logger.warning("LINE replyToken failed (HTTP %s), falling back to push.", resp.status_code)
        target = user_id or c["user_id"]
        return bool((await self._push_message_objects(target, c["access_token"], objs[:5])).get("ok")) if target else False

    def format_session_digest_chunks(self, s: Dict[str, Any]) -> List[str]:
        fx, items = float(s.get("usd_thb_rate_at_gen") or 34.5), s.get("portfolio_snapshot") or []
        val, cost = sum(float(h.get("market_value_usd", 0)) for h in items), sum(float(h.get("net_cost_usd", 0)) for h in items)
        pnl = val - cost
        pct = (pnl / cost * 100.0) if cost > 0 else 0.0
        return _chunk_text_for_line(
            f"🎯 STONKS DAILY GAME PLAN ({s.get('trading_date', '')})\n"
            f"💰 US Port: ${val:,.2f} (฿{val * fx:,.0f}) | P&L: ${pnl:+,.2f} ({pct:+.1f}%)\n"
            f"💱 FX: ฿{fx:.2f}/$\n────────────────────\n{_clean_markdown_for_line(s.get('overall_advice_markdown') or '')}\n\n"
            "💬 Reply to talk strategy, or send !plan <question> for your Money Plan co-pilot."
        )

    def format_cfo_digest_chunks(self, markdown_content: str, total_net_worth_thb: float, goal_progress_pct: float, runway_months: float, digest_type: str = "weekly") -> List[str]:
        title = "🧭 STONKS WEEKLY MONEY PLAN" if digest_type == "weekly" else "🧠 PERSONAL CFO PLAN REVIEW"
        return _chunk_text_for_line(
            f"{title}\n💰 Net Worth: ฿{total_net_worth_thb:,.0f} ({goal_progress_pct:.1f}% of goal)\n"
            f"🛡️ Emergency Runway: {runway_months:.1f} mo\n────────────────────\n{_clean_markdown_for_line(markdown_content)}\n\n"
            "💬 Send !plan anytime for an updated CFO review, or reply to chat."
        )

    async def send_daily_digest(self, session_data: Dict[str, Any]) -> Dict[str, Any]:
        return await self._push_if_enabled(self.format_session_digest_chunks(session_data))

    async def send_cfo_digest(self, markdown_content: str, total_net_worth_thb: float, goal_progress_pct: float, runway_months: float, digest_type: str = "weekly") -> Dict[str, Any]:
        return await self._push_if_enabled(self.format_cfo_digest_chunks(markdown_content, total_net_worth_thb, goal_progress_pct, runway_months, digest_type))

    async def send_test_message(self) -> Dict[str, Any]:
        c = self._get_credentials()
        if not c["access_token"]: return {"ok": False, "error": "LINE messaging bot is not configured on the server yet."}
        if not c["user_id"]: return {"ok": False, "error": "Please link or enter your personal LINE User ID (U...) first."}
        return await self._push_messages(c["user_id"], c["access_token"], [
            "✅ Stonks LINE Notification Connected!\n\n"
            "• Daily pre-market briefings & calm weekly Money Plan pulses will be pushed here.\n"
            "• Rich Menu / chat commands: !port, !plan, !advice, !trade, !run\n"
            "• Any other message chats directly with your AI Advisor."
        ])

    async def send_event_alert(self, title: str, details: str) -> Dict[str, Any]:
        return await self._push_if_enabled([f"🔔 STONKS SECURITY / SYSTEM ALERT\n▪ {title}\n{details}"])

    async def send_trade_form_card(self, reply_token: Optional[str], user_id: str, form_url: str) -> bool:
        if form_url.startswith("https://"):
            return await self.send_message_objects(reply_token, user_id, [{
                "type": "template", "altText": f"Open Portfolio Update Form (valid 5m): {form_url}",
                "template": {"type": "buttons", "title": "➕ Update Portfolio", "text": "Tap below to open the 5-min authenticated form, or reply: BUY TICKER SHARES PRICE", "actions": [{"type": "uri", "label": "📝 Open Trade Form", "uri": form_url}]},
            }])
        return await self.send_chat_reply(reply_token, user_id, f"➕ UPDATE PORTFOLIO\n────────────────────\n📝 5-Minute Authenticated Form Link:\n{form_url}\n\n💡 Or reply directly in chat with:\nBUY <TICKER> <SHARES> <PRICE>\nSELL <TICKER> <SHARES> <PRICE>\n(Example: BUY MELI 0.25 2010)")

    async def send_trade_confirm_card(self, reply_token: Optional[str], user_id: str, p: Dict[str, Any], fx_rate: float) -> bool:
        side, ticker, sh, px = p["side"], p["ticker"], p["transaction_shares"], p["transaction_price_usd"]
        new_sh, new_avg, new_net = p["new_shares"], p["new_avg_cost_usd"], p["new_net_cost_usd"]
        stag = (p.get("strategy_tag") or "").strip().lower()
        payload = {"action": "confirm_trade", "side": side, "ticker": ticker, "shares": sh, "price": px, "nonce": issue_trade_confirm_nonce(), **({"strategy_tag": stag} if stag else {})}
        summary = (
            f"📋 TRADE PREVIEW ({side} {ticker})\n• Order: {side} {sh} {ticker} @ ${px:,.2f}\n"
            f"{f'• Strategy: {stag.upper()}' + chr(10) if stag else ''}"
            f"• Old Holding: {p['old_shares']} sh @ ${p['old_avg_cost_usd']:,.2f}\n"
            f"• New Net Holding: {new_sh} sh @ ${new_avg:,.4f}/sh\n"
            f"• New Net Cost: ${new_net:,.2f} (฿{new_net * fx_rate:,.0f})"
        )
        card = {
            "type": "template", "altText": summary,
            "template": {
                "type": "confirm", "text": f"Confirm {side} {sh} {ticker} @ ${px:,.2f}?\nNew Net: {new_sh} sh (Avg ${new_avg:,.2f})"[:235],
                "actions": [
                    {"type": "postback", "label": "✅ Confirm", "data": urlencode(payload), "displayText": f"Confirm {side} {sh} {ticker}"},
                    {"type": "postback", "label": "❌ Cancel", "data": "action=cancel_trade", "displayText": "Cancel trade"},
                ],
            },
        }
        return await self.send_message_objects(reply_token, user_id, [{"type": "text", "text": summary}, card])

    def verify_and_parse_webhook(self, body_bytes: bytes, signature: str) -> List[Dict[str, Any]]:
        secret = self._get_credentials()["channel_secret"]
        if not secret: raise ValueError("LINE Channel Secret is not configured; webhook signature verification failed.")
        if not signature: raise ValueError("Missing X-Line-Signature header.")
        expected = base64.b64encode(hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).digest()).decode("utf-8")
        if not hmac.compare_digest(expected, signature): raise ValueError("Invalid X-Line-Signature.")
        try: data = json.loads(body_bytes.decode("utf-8"))
        except Exception as exc: raise ValueError("Invalid LINE webhook JSON payload.") from exc
        if not isinstance(data, dict): raise ValueError("LINE webhook payload must be a JSON object.")
        incoming: List[Dict[str, Any]] = []
        for ev in data.get("events", []) or []:
            if not isinstance(ev, dict) or (isinstance(dc := ev.get("deliveryContext"), dict) and dc.get("isRedelivery") is True): continue
            ev_type = ev.get("type")
            base = {"event_id": str(ev.get("webhookEventId") or "").strip(), "user_id": (ev.get("source") or {}).get("userId", ""), "reply_token": ev.get("replyToken")}
            if ev_type == "message" and (ev.get("message") or {}).get("type") == "text":
                if text := ((ev.get("message") or {}).get("text") or "").strip():
                    incoming.append({**base, "event_type": "text", "text": text})
            elif ev_type == "postback":
                if pb := ((ev.get("postback") or {}).get("data") or "").strip():
                    incoming.append({**base, "event_type": "postback", "postback_data": pb})
        return incoming

    async def send_chat_reply(self, reply_token: Optional[str], user_id: str, text: str) -> bool:
        return await self.send_message_objects(reply_token, user_id, [{"type": "text", "text": c} for c in _chunk_text_for_line(_clean_markdown_for_line(text))[:5]])


line_plugin = LineNotificationPlugin()

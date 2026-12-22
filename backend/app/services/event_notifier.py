import logging
from typing import Any, Dict, List

from app.database import get_settings
from app.plugins.line_plugin import line_plugin
from app.services.security import redact_url_secrets

logger = logging.getLogger(__name__)

SUPPORTED_EVENTS: List[Dict[str, str]] = [
    {"id": "login_success", "label": "New Device Login", "description": "Alert when a browser or device signs in with the admin password or magic form ticket."},
    {"id": "login_failed", "label": "Failed Login Attempt", "description": "Alert when an invalid admin password is submitted."},
    {"id": "session_revoked", "label": "Session Revoked / Logout All Devices", "description": "Alert when a device session is revoked or all devices are logged out."},
    {"id": "portfolio_updated", "label": "Portfolio Updated", "description": "Alert when a trade is logged or a holding is manually edited/deleted."},
    {"id": "settings_updated", "label": "Settings / AI Model Changed", "description": "Alert when AI model, schedule, or app settings are modified."},
]


def get_registered_channels() -> List[Dict[str, Any]]:
    return [line_plugin.get_plugin_manifest()]


async def dispatch_event_notification(event_id: str, title: str, details: str) -> Dict[str, Any]:
    settings = get_settings()
    if not settings.get("event_notifications_enabled", True):
        return {"dispatched": False, "reason": "event_notifications_enabled is False"}
    if event_id not in (settings.get("subscribed_events") or []):
        return {"dispatched": False, "reason": f"Event {event_id} not subscribed"}
    if line_plugin.plugin_id not in (settings.get("event_channels") or []) or not line_plugin.is_configured_and_enabled():
        return {"dispatched": False, "results": {}}
    try:
        res = await line_plugin.send_event_alert(title, details)
    except Exception as exc:
        logger.warning("Failed to dispatch event %s to LINE: %s", event_id, redact_url_secrets(exc))
        res = {"ok": False, "error": "Notification delivery failed."}
    return {"dispatched": True, "results": {line_plugin.plugin_id: res}}

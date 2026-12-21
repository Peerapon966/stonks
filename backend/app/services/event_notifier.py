import asyncio
import logging
from typing import Any, Dict, List

from app.database import get_settings
from app.plugins.registry import get_all_plugin_manifests, get_plugin
from app.services.security import redact_url_secrets

logger = logging.getLogger(__name__)

SUPPORTED_EVENTS: List[Dict[str, str]] = [
    {
        "id": "login_success",
        "label": "New Device Login",
        "description": "Alert when a browser or device signs in with the admin password or magic form ticket.",
    },
    {
        "id": "login_failed",
        "label": "Failed Login Attempt",
        "description": "Alert when an invalid admin password is submitted.",
    },
    {
        "id": "session_revoked",
        "label": "Session Revoked / Logout All Devices",
        "description": "Alert when a device session is revoked or all devices are logged out.",
    },
    {
        "id": "portfolio_updated",
        "label": "Portfolio Updated",
        "description": "Alert when a trade is logged or a holding is manually edited/deleted.",
    },
    {
        "id": "settings_updated",
        "label": "Settings / AI Model Changed",
        "description": "Alert when AI model, schedule, or app settings are modified.",
    },
]


def get_registered_channels() -> List[Dict[str, Any]]:
    """Return available notification plugin manifests and whether each is configured & ready."""
    return get_all_plugin_manifests()


async def dispatch_event_notification(
    event_id: str, title: str, details: str
) -> Dict[str, Any]:
    """
    Push an event alert to all user-selected notification plugins if:
    1. event_notifications_enabled is True
    2. event_id is in subscribed_events
    3. At least 1 selected channel in event_channels is configured
    """
    settings = get_settings()
    if not settings.get("event_notifications_enabled", True):
        return {"dispatched": False, "reason": "event_notifications_enabled is False"}

    subscribed = settings.get("subscribed_events") or []
    if event_id not in subscribed:
        return {"dispatched": False, "reason": f"Event {event_id} not subscribed"}

    selected_channels = settings.get("event_channels") or []
    active_plugins = [
        (ch_id, p)
        for ch_id in selected_channels
        if (p := get_plugin(ch_id)) and p.is_configured_and_enabled()
    ]
    if not active_plugins:
        return {"dispatched": False, "results": {}}

    async def _send_one(ch_id: str, plugin: Any) -> tuple[str, Dict[str, Any]]:
        try:
            return ch_id, await plugin.send_event_alert(title, details)
        except Exception as exc:
            safe_err = redact_url_secrets(exc)
            logger.warning("Failed to dispatch event %s to plugin %s: %s", event_id, ch_id, safe_err)
            return ch_id, {"ok": False, "error": "Notification delivery failed."}

    pairs = await asyncio.gather(*(_send_one(cid, p) for cid, p in active_plugins))
    results = dict(pairs)
    return {"dispatched": bool(results), "results": results}

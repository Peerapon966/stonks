import logging
from typing import Any, Dict, List

from app.database import get_settings
from app.plugins.registry import get_all_plugin_manifests, get_plugin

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
    results: Dict[str, Any] = {}

    for ch_id in selected_channels:
        plugin = get_plugin(ch_id)
        if plugin and plugin.is_configured_and_enabled():
            try:
                results[ch_id] = await plugin.send_event_alert(title, details)
            except Exception as exc:
                logger.warning("Failed to dispatch event %s to plugin %s: %s", event_id, ch_id, exc)
                results[ch_id] = {"ok": False, "error": str(exc)}

    return {"dispatched": bool(results), "results": results}

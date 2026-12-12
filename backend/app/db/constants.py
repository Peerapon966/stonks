import copy
from typing import Any, Dict, Optional

VALID_STRATEGY_TAGS = ("core", "satellite", "trade")
STRATEGY_TAG_LABELS: Dict[str, str] = {
    "core": "CORE (Long-Term)",
    "satellite": "SATELLITE (Medium-Term)",
    "trade": "TRADE (Short-Term)",
}

VALID_LEDGER_EVENTS = ("INIT", "BUY", "SELL", "DEPOSIT", "WITHDRAW", "DIVIDEND")


def normalize_strategy_tag(raw: Optional[str], required: bool = False) -> str:
    """Validate and normalize a holding strategy tag ('core' | 'satellite' | 'trade')."""
    val = (raw or "").strip().lower()
    if not val:
        if required:
            raise ValueError(
                "Strategy tag is required before investing (choose 'core', 'satellite', or 'trade')."
            )
        return ""
    if val not in VALID_STRATEGY_TAGS:
        raise ValueError(
            f"Invalid strategy tag '{val}'. Must be one of: core, satellite, trade."
        )
    return val


# Strictly USER CONFIG stored in SQLite (no system API keys or infrastructure secrets)
DEFAULT_SETTINGS: Dict[str, Any] = {
    "ai_flagship_model": "anthropic/claude-opus-4.6",
    "ai_news_model": "",
    "enable_reasoning": True,
    "investor_level": "beginner",  # "beginner" | "intermediate" | "pro"
    "custom_advisor_prompt": "",
    "line_user_id": "",
    "line_enabled": False,
    "available_cash_usd": 0.0,
    "display_currency": "USD",
    "user_timezone": "UTC",
    "market_schedules": {
        "US": {
            "enabled": True,
            "offset_minutes": 30,
        }
    },
    "event_notifications_enabled": True,
    "event_channels": ["line"],
    "subscribed_events": [
        "login_success",
        "login_failed",
        "session_revoked",
        "portfolio_updated",
        "settings_updated",
    ],
    "line_link_code": "",
    "line_link_code_expires_at": "",
}


def clamp_offset_minutes(raw_minutes: Any, default: int = 30) -> int:
    """Clamp pre-market offset to [0, 1435] (0m to 23h 55m) snapped to 5-minute granularity."""
    try:
        val = int(round(float(raw_minutes)))
    except Exception:
        val = default
    val = max(0, min(1435, val))
    snapped = int(round(val / 5.0)) * 5
    return min(1435, max(0, snapped))


def normalize_market_schedules(raw: Any) -> Dict[str, Dict[str, Any]]:
    """Ensure every supported market has a normalized {enabled, offset_minutes} entry."""
    defaults = copy.deepcopy(DEFAULT_SETTINGS["market_schedules"])
    if not isinstance(raw, dict):
        return defaults
    normalized: Dict[str, Dict[str, Any]] = {}
    for market_id, def_cfg in defaults.items():
        incoming = raw.get(market_id)
        if isinstance(incoming, dict):
            normalized[market_id] = {
                "enabled": bool(incoming.get("enabled", def_cfg["enabled"])),
                "offset_minutes": clamp_offset_minutes(
                    incoming.get("offset_minutes", def_cfg["offset_minutes"]),
                    default=def_cfg["offset_minutes"],
                ),
            }
        else:
            normalized[market_id] = dict(def_cfg)
    for market_id, incoming in raw.items():
        if market_id not in normalized and isinstance(incoming, dict):
            normalized[market_id] = {
                "enabled": bool(incoming.get("enabled", True)),
                "offset_minutes": clamp_offset_minutes(
                    incoming.get("offset_minutes", 30), default=30
                ),
            }
    return normalized

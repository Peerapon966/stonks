import copy
import json
from typing import Any, Dict

from app.db.connection import get_db, get_env_var
from app.db.constants import DEFAULT_SETTINGS, normalize_market_schedules


def get_settings(include_raw_secrets: bool = True) -> Dict[str, Any]:
    result = copy.deepcopy(DEFAULT_SETTINGS)
    with get_db() as conn:
        rows = conn.execute("SELECT key, value_json FROM settings").fetchall()
        for row in rows:
            if row["key"].startswith("_") or row["key"] not in DEFAULT_SETTINGS:
                continue
            try:
                result[row["key"]] = json.loads(row["value_json"])
            except Exception:
                result[row["key"]] = row["value_json"]

    result["market_schedules"] = normalize_market_schedules(
        result.get("market_schedules")
    )
    us_sched = result["market_schedules"]["US"]
    result["schedule_minutes_before_open"] = us_sched["offset_minutes"]
    result["schedule_enabled"] = us_sched["enabled"]

    if include_raw_secrets:
        result["openrouter_api_key"] = get_env_var("OPENROUTER_API_KEY")
        result["finnhub_api_key"] = get_env_var("FINNHUB_API_KEY")
    else:
        result["ai_server_ready"] = bool(get_env_var("OPENROUTER_API_KEY"))

    return result


def get_public_settings() -> Dict[str, Any]:
    """Return strictly USER CONFIG safe for frontend responses (zero API keys or system secrets)."""
    return get_settings(include_raw_secrets=False)


def update_settings(updates: Dict[str, Any]) -> Dict[str, Any]:
    with get_db() as conn:
        for k, v in updates.items():
            if k in DEFAULT_SETTINGS:
                if k == "market_schedules":
                    v = normalize_market_schedules(v)
                elif k == "investor_level":
                    v = str(v or "beginner").strip().lower()
                    if v not in ("beginner", "intermediate", "pro"):
                        v = "beginner"
                conn.execute(
                    "INSERT INTO settings (key, value_json) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                    (k, json.dumps(v)),
                )
    return get_settings(include_raw_secrets=True)

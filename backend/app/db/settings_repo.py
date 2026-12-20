import copy
import json
from typing import Any, Dict

from app.db.connection import get_db, get_env_var
from app.db.constants import (
    DEFAULT_SETTINGS,
    VALID_AI_PROVIDERS,
    normalize_market_schedules,
)


def _normalize_ai_provider(raw: Any) -> str:
    val = str(raw or "openrouter").strip().lower()
    return val if val in VALID_AI_PROVIDERS else "openrouter"


def _normalize_base_url(raw: Any) -> str:
    val = str(raw or "").strip().rstrip("/")
    if val.endswith("/chat/completions"):
        val = val[: -len("/chat/completions")].rstrip("/")
    return val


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

    result["ai_provider"] = _normalize_ai_provider(result.get("ai_provider"))
    result["ai_custom_base_url"] = _normalize_base_url(result.get("ai_custom_base_url"))
    saved_custom_key = str(result.get("ai_custom_api_key") or "").strip()

    result["market_schedules"] = normalize_market_schedules(
        result.get("market_schedules")
    )
    us_sched = result["market_schedules"]["US"]
    result["schedule_minutes_before_open"] = us_sched["offset_minutes"]
    result["schedule_enabled"] = us_sched["enabled"]

    openrouter_env_key = get_env_var("OPENROUTER_API_KEY")
    opencode_env_key = get_env_var("OPENCODE_API_KEY")
    custom_env_key = get_env_var("OPENAI_COMPAT_API_KEY")

    provider = result["ai_provider"]
    if provider == "opencode":
        provider_ready = bool(saved_custom_key or opencode_env_key)
    elif provider == "custom":
        provider_ready = bool(
            result["ai_custom_base_url"]
            and (saved_custom_key or custom_env_key or openrouter_env_key)
        )
    else:
        provider_ready = bool(openrouter_env_key or saved_custom_key)

    if include_raw_secrets:
        result["openrouter_api_key"] = openrouter_env_key
        result["opencode_api_key"] = opencode_env_key
        result["openai_compat_api_key"] = custom_env_key
        result["ai_custom_api_key"] = saved_custom_key
        result["finnhub_api_key"] = get_env_var("FINNHUB_API_KEY")
    else:
        result.pop("ai_custom_api_key", None)
        result["ai_custom_api_key_set"] = bool(saved_custom_key)
        result["openrouter_server_ready"] = bool(openrouter_env_key)
        result["opencode_server_ready"] = bool(opencode_env_key)
        result["ai_server_ready"] = provider_ready

    return result


def get_public_settings() -> Dict[str, Any]:
    """Return strictly USER CONFIG safe for frontend responses (zero API keys or system secrets)."""
    return get_settings(include_raw_secrets=False)


def update_settings(updates: Dict[str, Any]) -> Dict[str, Any]:
    clear_custom_key = bool(updates.get("clear_ai_custom_api_key"))
    with get_db() as conn:
        if clear_custom_key:
            conn.execute(
                "INSERT INTO settings (key, value_json) VALUES ('ai_custom_api_key', ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                (json.dumps(""),),
            )
        for k, v in updates.items():
            if k in DEFAULT_SETTINGS:
                if k == "ai_custom_api_key":
                    if clear_custom_key:
                        continue
                    cleaned_key = str(v or "").strip()
                    if not cleaned_key:
                        continue
                    v = cleaned_key
                elif k == "ai_provider":
                    v = _normalize_ai_provider(v)
                elif k == "ai_custom_base_url":
                    v = _normalize_base_url(v)
                elif k == "market_schedules":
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

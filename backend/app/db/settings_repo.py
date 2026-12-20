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


def _normalize_provider_keys(raw: Any, legacy_key: str, provider: str) -> Dict[str, str]:
    keys: Dict[str, str] = {p: "" for p in VALID_AI_PROVIDERS}
    if isinstance(raw, dict):
        for p in VALID_AI_PROVIDERS:
            val = raw.get(p)
            if isinstance(val, str):
                keys[p] = val.strip()
    # Backward-compat migration: if an existing user saved ai_custom_api_key before per-provider keys existed
    clean_legacy = str(legacy_key or "").strip()
    if clean_legacy and not keys.get(provider):
        keys[provider] = clean_legacy
    return keys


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

    provider = _normalize_ai_provider(result.get("ai_provider"))
    result["ai_provider"] = provider
    result["ai_custom_base_url"] = _normalize_base_url(result.get("ai_custom_base_url"))
    legacy_key = str(result.get("ai_custom_api_key") or "").strip()
    provider_keys = _normalize_provider_keys(
        result.get("ai_provider_keys"), legacy_key, provider
    )

    result["market_schedules"] = normalize_market_schedules(
        result.get("market_schedules")
    )
    us_sched = result["market_schedules"]["US"]
    result["schedule_minutes_before_open"] = us_sched["offset_minutes"]
    result["schedule_enabled"] = us_sched["enabled"]

    openrouter_env_key = get_env_var("OPENROUTER_API_KEY")
    opencode_env_key = get_env_var("OPENCODE_API_KEY")
    custom_env_key = get_env_var("OPENAI_COMPAT_API_KEY")

    key_status = {
        "openrouter": {
            "active": bool(provider_keys["openrouter"] or openrouter_env_key),
            "has_saved_override": bool(provider_keys["openrouter"]),
            "has_server_key": bool(openrouter_env_key),
        },
        "opencode": {
            "active": bool(provider_keys["opencode"] or opencode_env_key),
            "has_saved_override": bool(provider_keys["opencode"]),
            "has_server_key": bool(opencode_env_key),
        },
        "custom": {
            "active": bool(provider_keys["custom"] or custom_env_key),
            "has_saved_override": bool(provider_keys["custom"]),
            "has_server_key": bool(custom_env_key),
        },
    }

    if provider == "custom":
        provider_ready = bool(
            result["ai_custom_base_url"]
            and (provider_keys["custom"] or custom_env_key or openrouter_env_key)
        )
    else:
        provider_ready = key_status[provider]["active"]

    if include_raw_secrets:
        result["openrouter_api_key"] = openrouter_env_key
        result["opencode_api_key"] = opencode_env_key
        result["openai_compat_api_key"] = custom_env_key
        result["ai_provider_keys"] = provider_keys
        result["ai_custom_api_key"] = provider_keys[provider]
        result["finnhub_api_key"] = get_env_var("FINNHUB_API_KEY")
    else:
        result.pop("ai_custom_api_key", None)
        result.pop("ai_provider_keys", None)
        result["ai_provider_key_status"] = key_status
        result["ai_custom_api_key_set"] = key_status[provider]["has_saved_override"]
        result["openrouter_server_ready"] = bool(openrouter_env_key)
        result["opencode_server_ready"] = bool(opencode_env_key)
        result["ai_server_ready"] = provider_ready

    return result


def get_public_settings() -> Dict[str, Any]:
    """Return strictly USER CONFIG safe for frontend responses (zero API keys or system secrets)."""
    return get_settings(include_raw_secrets=False)


def update_settings(updates: Dict[str, Any]) -> Dict[str, Any]:
    current = get_settings(include_raw_secrets=True)
    target_provider = _normalize_ai_provider(
        updates.get("ai_provider", current.get("ai_provider"))
    )
    provider_keys = copy.deepcopy(current.get("ai_provider_keys") or {p: "" for p in VALID_AI_PROVIDERS})
    clear_custom_key = bool(updates.get("clear_ai_custom_api_key"))
    keys_dirty = False

    if clear_custom_key:
        provider_keys[target_provider] = ""
        keys_dirty = True
    elif "ai_custom_api_key" in updates:
        cleaned_key = str(updates.get("ai_custom_api_key") or "").strip()
        if cleaned_key:
            provider_keys[target_provider] = cleaned_key
            keys_dirty = True

    with get_db() as conn:
        if keys_dirty:
            conn.execute(
                "INSERT INTO settings (key, value_json) VALUES ('ai_provider_keys', ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                (json.dumps(provider_keys),),
            )
            # Clear legacy single-key slot once migrated into per-provider map
            conn.execute(
                "INSERT INTO settings (key, value_json) VALUES ('ai_custom_api_key', ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                (json.dumps(""),),
            )
        for k, v in updates.items():
            if k in DEFAULT_SETTINGS:
                if k in ("ai_custom_api_key", "ai_provider_keys"):
                    continue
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

import copy
import json
import re
import sqlite3
from typing import Any, Dict, Optional

from app.db.connection import get_db, get_env_var
from app.db.constants import (
    DEFAULT_SETTINGS,
    VALID_AI_PROVIDERS,
    normalize_market_schedules,
)

_OPENROUTER_MODEL_RE = re.compile(r"^[a-zA-Z0-9._-]+/[a-zA-Z0-9._:@/-]+$")
_NON_SLASH_MODEL_RE = re.compile(r"^[a-zA-Z0-9._:@-]+$")
_NON_MODEL_MARKERS = ("no api key", "quantitative-", "raw headlines")


def _clean_recorded_model_id(raw: Any) -> str:
    txt = str(raw or "").strip()
    for suffix in (" (error)", " (fallback)"):
        if txt.lower().endswith(suffix):
            txt = txt[: -len(suffix)].strip()
    low = txt.lower()
    if not txt or any(m in low for m in _NON_MODEL_MARKERS):
        return ""
    return txt


def _infer_historical_provider_models(conn: sqlite3.Connection) -> Dict[str, str]:
    """Recover the user's most recently used OpenRouter / OpenCode model IDs from DB history."""
    found: Dict[str, str] = {"openrouter": "", "opencode": ""}
    queries = [
        "SELECT model_used FROM money_plan_digests ORDER BY id DESC LIMIT 15",
        "SELECT model_used FROM daily_sessions ORDER BY id DESC LIMIT 15",
        "SELECT model_used FROM ticker_news_snapshots ORDER BY updated_at DESC LIMIT 15",
    ]
    for sql in queries:
        try:
            for row in conn.execute(sql).fetchall():
                mid = _clean_recorded_model_id(row["model_used"])
                if not mid:
                    continue
                if not found["openrouter"] and _OPENROUTER_MODEL_RE.match(mid):
                    found["openrouter"] = mid
                elif not found["opencode"] and "/" not in mid and _NON_SLASH_MODEL_RE.match(mid):
                    found["opencode"] = mid
                if found["openrouter"] and found["opencode"]:
                    return found
        except Exception:
            continue
    return found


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


def _normalize_provider_models(
    raw: Any,
    provider: str,
    current_flagship: str,
    current_news: str,
    historical: Optional[Dict[str, str]] = None,
) -> Dict[str, Dict[str, str]]:
    models: Dict[str, Dict[str, str]] = {
        p: {"flagship": "", "news": ""} for p in VALID_AI_PROVIDERS
    }
    if isinstance(raw, dict):
        for p in VALID_AI_PROVIDERS:
            entry = raw.get(p)
            if isinstance(entry, dict):
                models[p] = {
                    "flagship": str(entry.get("flagship") or "").strip(),
                    "news": str(entry.get("news") or "").strip(),
                }
    # Always keep the active provider's slot seeded with its active configured models
    clean_flagship = str(current_flagship or "").strip()
    clean_news = str(current_news or "").strip()
    if clean_flagship and not models[provider]["flagship"]:
        models[provider]["flagship"] = clean_flagship
    if clean_news and not models[provider]["news"]:
        models[provider]["news"] = clean_news

    hist = historical or {}
    if not models["openrouter"]["flagship"]:
        models["openrouter"]["flagship"] = (
            hist.get("openrouter")
            or str(DEFAULT_SETTINGS.get("ai_flagship_model") or "anthropic/claude-opus-4.6")
        )
    if not models["opencode"]["flagship"]:
        models["opencode"]["flagship"] = hist.get("opencode") or "glm-5.3-flash"
    return models


def _read_settings_on_conn(
    conn: sqlite3.Connection, include_raw_secrets: bool = True
) -> Dict[str, Any]:
    result = copy.deepcopy(DEFAULT_SETTINGS)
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

    # Only scan historical DB tables when openrouter/opencode model slots are actually missing
    raw_pm = result.get("ai_provider_models")
    needs_hist = True
    if isinstance(raw_pm, dict):
        or_f = str((raw_pm.get("openrouter") or {}).get("flagship") or "").strip() if isinstance(raw_pm.get("openrouter"), dict) else ""
        oc_f = str((raw_pm.get("opencode") or {}).get("flagship") or "").strip() if isinstance(raw_pm.get("opencode"), dict) else ""
        if provider == "openrouter" and not or_f:
            or_f = str(result.get("ai_flagship_model") or "").strip()
        elif provider == "opencode" and not oc_f:
            oc_f = str(result.get("ai_flagship_model") or "").strip()
        needs_hist = not (or_f and oc_f)
    historical_models = _infer_historical_provider_models(conn) if needs_hist else None

    result["ai_provider_models"] = _normalize_provider_models(
        raw_pm,
        provider,
        str(result.get("ai_flagship_model") or ""),
        str(result.get("ai_news_model") or ""),
        historical=historical_models,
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
        # Never fall back to OPENROUTER_API_KEY for arbitrary custom endpoints (SSRF secret leak guard)
        provider_ready = bool(
            result["ai_custom_base_url"] and (provider_keys["custom"] or custom_env_key)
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


def get_settings(include_raw_secrets: bool = True) -> Dict[str, Any]:
    with get_db() as conn:
        return _read_settings_on_conn(conn, include_raw_secrets=include_raw_secrets)


def get_public_settings() -> Dict[str, Any]:
    """Return strictly USER CONFIG safe for frontend responses (zero API keys or system secrets)."""
    return get_settings(include_raw_secrets=False)


def update_settings(updates: Dict[str, Any]) -> Dict[str, Any]:
    with get_db() as conn:
        current = _read_settings_on_conn(conn, include_raw_secrets=True)
        target_provider = _normalize_ai_provider(
            updates.get("ai_provider", current.get("ai_provider"))
        )
        provider_keys = copy.deepcopy(
            current.get("ai_provider_keys") or {p: "" for p in VALID_AI_PROVIDERS}
        )
        provider_models = copy.deepcopy(
            current.get("ai_provider_models")
            or {p: {"flagship": "", "news": ""} for p in VALID_AI_PROVIDERS}
        )
        prev_provider = _normalize_ai_provider(current.get("ai_provider"))
        if prev_provider in provider_models and not provider_models[prev_provider]["flagship"]:
            provider_models[prev_provider]["flagship"] = str(current.get("ai_flagship_model") or "").strip()
            provider_models[prev_provider]["news"] = str(current.get("ai_news_model") or "").strip()

        models_dirty = False
        incoming_pm = updates.get("ai_provider_models")
        if isinstance(incoming_pm, dict):
            for p in VALID_AI_PROVIDERS:
                entry = incoming_pm.get(p)
                if isinstance(entry, dict):
                    f_val = str(entry.get("flagship") or "").strip()
                    n_val = str(entry.get("news") or "").strip()
                    if f_val or n_val:
                        provider_models[p] = {"flagship": f_val, "news": n_val}
                        models_dirty = True

        if "ai_flagship_model" in updates or "ai_news_model" in updates or "ai_provider" in updates:
            eff_flagship = str(
                updates.get("ai_flagship_model", current.get("ai_flagship_model")) or ""
            ).strip()
            eff_news = str(
                updates.get("ai_news_model", current.get("ai_news_model")) or ""
            ).strip()
            provider_models[target_provider] = {
                "flagship": eff_flagship,
                "news": eff_news,
            }
            models_dirty = True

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

        def _upsert(k: str, val: Any) -> None:
            conn.execute(
                "INSERT INTO settings (key, value_json) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                (k, json.dumps(val)),
            )

        if models_dirty:
            _upsert("ai_provider_models", provider_models)
        if keys_dirty:
            _upsert("ai_provider_keys", provider_keys)
            _upsert("ai_custom_api_key", "")

        for k, v in updates.items():
            if k in DEFAULT_SETTINGS:
                if k in ("ai_custom_api_key", "ai_provider_keys", "ai_provider_models"):
                    continue
                if k == "ai_provider":
                    v = _normalize_ai_provider(v)
                elif k == "ai_custom_base_url":
                    v = _normalize_base_url(v)
                elif k == "market_schedules":
                    v = normalize_market_schedules(v)
                elif k == "investor_level":
                    v = str(v or "beginner").strip().lower()
                    if v not in ("beginner", "intermediate", "pro"):
                        v = "beginner"
                _upsert(k, v)
        return _read_settings_on_conn(conn, include_raw_secrets=True)

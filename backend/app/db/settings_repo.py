import copy, json, re, sqlite3
from typing import Any, Dict, Optional

from app.db.connection import get_db, get_env_var, upsert_setting
from app.db.constants import (
    DEFAULT_SETTINGS,
    VALID_AI_PROVIDERS,
    normalize_base_url as _normalize_base_url,
    normalize_market_schedules,
)

_OR_MODEL_RE, _OC_MODEL_RE = re.compile(r"^[a-zA-Z0-9._-]+/[a-zA-Z0-9._:@/-]+$"), re.compile(r"^[a-zA-Z0-9._:@-]+$")


def _infer_historical_models(conn: sqlite3.Connection) -> Dict[str, str]:
    found = {"openrouter": "", "opencode": ""}
    for sql in ("SELECT model_used FROM money_plan_digests ORDER BY id DESC LIMIT 15", "SELECT model_used FROM daily_sessions ORDER BY id DESC LIMIT 15", "SELECT model_used FROM ticker_news_snapshots ORDER BY updated_at DESC LIMIT 15"):
        try:
            for row in conn.execute(sql).fetchall():
                txt = re.sub(r"\s+\((error|fallback)\)$", "", str(row["model_used"] or "").strip(), flags=re.I).strip()
                if not txt or any(m in txt.lower() for m in ("no api key", "quantitative-", "raw headlines")): continue
                if not found["openrouter"] and _OR_MODEL_RE.match(txt): found["openrouter"] = txt
                elif not found["opencode"] and "/" not in txt and _OC_MODEL_RE.match(txt): found["opencode"] = txt
                if found["openrouter"] and found["opencode"]: return found
        except Exception: continue
    return found


def _norm_provider(raw: Any) -> str:
    val = str(raw or "openrouter").strip().lower()
    return val if val in VALID_AI_PROVIDERS else "openrouter"


def _norm_provider_keys(raw: Any) -> Dict[str, str]:
    d = raw if isinstance(raw, dict) else {}
    return {p: val.strip() if isinstance((val := d.get(p)), str) else "" for p in VALID_AI_PROVIDERS}


def _norm_provider_models(raw: Any, provider: str, flagship: str, news: str, hist: Optional[Dict[str, str]] = None) -> Dict[str, Dict[str, str]]:
    d = raw if isinstance(raw, dict) else {}
    models = {
        p: {
            "flagship": str(e.get("flagship") or "").strip(),
            "news": str(e.get("news") or "").strip(),
        } if isinstance((e := d.get(p)), dict) else {"flagship": "", "news": ""}
        for p in VALID_AI_PROVIDERS
    }
    if (cf := str(flagship or "").strip()) and not models[provider]["flagship"]:
        models[provider]["flagship"] = cf
    if (cn := str(news or "").strip()) and not models[provider]["news"]:
        models[provider]["news"] = cn
    h = hist or {}
    models["openrouter"]["flagship"] = models["openrouter"]["flagship"] or h.get("openrouter") or str(DEFAULT_SETTINGS.get("ai_flagship_model") or "anthropic/claude-opus-4.6")
    models["opencode"]["flagship"] = models["opencode"]["flagship"] or h.get("opencode") or "glm-5.3-flash"
    return models


def _read_settings_on_conn(conn: sqlite3.Connection, include_raw_secrets: bool = True) -> Dict[str, Any]:
    res = copy.deepcopy(DEFAULT_SETTINGS)
    for row in conn.execute("SELECT key, value_json FROM settings").fetchall():
        if row["key"].startswith("_") or row["key"] not in DEFAULT_SETTINGS:
            continue
        try: res[row["key"]] = json.loads(row["value_json"])
        except Exception: res[row["key"]] = row["value_json"]

    provider = res["ai_provider"] = _norm_provider(res.get("ai_provider"))
    res["ai_custom_base_url"] = _normalize_base_url(res.get("ai_custom_base_url"))
    provider_keys = _norm_provider_keys(res.get("ai_provider_keys"))
    raw_pm = res.get("ai_provider_models")
    pm = _norm_provider_models(raw_pm, provider, str(res.get("ai_flagship_model") or ""), str(res.get("ai_news_model") or ""))
    if not (isinstance(raw_pm, dict) and all(str((raw_pm.get(p) or {}).get("flagship") or "").strip() for p in ("openrouter", "opencode") if isinstance(raw_pm.get(p), dict)) and all(p in raw_pm for p in ("openrouter", "opencode"))):
        pm = _norm_provider_models(raw_pm, provider, str(res.get("ai_flagship_model") or ""), str(res.get("ai_news_model") or ""), _infer_historical_models(conn))
    res["ai_provider_models"] = pm
    res["market_schedules"] = normalize_market_schedules(res.get("market_schedules"))
    us_sched = res["market_schedules"]["US"]
    res["schedule_minutes_before_open"], res["schedule_enabled"] = us_sched["offset_minutes"], us_sched["enabled"]

    env_keys = {
        "openrouter": get_env_var("OPENROUTER_API_KEY"),
        "opencode": get_env_var("OPENCODE_API_KEY"),
        "custom": get_env_var("CUSTOM_AI_API_KEY"),
    }
    key_status = {
        p: {"active": bool(provider_keys[p] or env_keys[p]), "has_saved_override": bool(provider_keys[p]), "has_server_key": bool(env_keys[p])}
        for p in VALID_AI_PROVIDERS
    }
    provider_ready = bool(res["ai_custom_base_url"] and key_status["custom"]["active"]) if provider == "custom" else key_status[provider]["active"]

    if include_raw_secrets:
        res.update(
            openrouter_api_key=env_keys["openrouter"], opencode_api_key=env_keys["opencode"],
            custom_ai_api_key=env_keys["custom"], ai_provider_keys=provider_keys,
            ai_custom_api_key=provider_keys[provider], finnhub_api_key=get_env_var("FINNHUB_API_KEY"),
        )
    else:
        res.pop("ai_custom_api_key", None)
        res.pop("ai_provider_keys", None)
        res.update(
            ai_provider_key_status=key_status, ai_custom_api_key_set=key_status[provider]["has_saved_override"],
            openrouter_server_ready=bool(env_keys["openrouter"]), opencode_server_ready=bool(env_keys["opencode"]),
            ai_server_ready=provider_ready,
        )
    return res


def get_settings(include_raw_secrets: bool = True) -> Dict[str, Any]:
    with get_db() as conn:
        return _read_settings_on_conn(conn, include_raw_secrets=include_raw_secrets)


def get_public_settings() -> Dict[str, Any]:
    return get_settings(include_raw_secrets=False)


def update_settings(updates: Dict[str, Any]) -> Dict[str, Any]:
    with get_db() as conn:
        current = _read_settings_on_conn(conn, include_raw_secrets=True)
        prev_p = _norm_provider(current.get("ai_provider"))
        target_p = _norm_provider(updates.get("ai_provider", prev_p))
        provider_keys = copy.deepcopy(current.get("ai_provider_keys") or {p: "" for p in VALID_AI_PROVIDERS})
        provider_models = copy.deepcopy(current.get("ai_provider_models") or {p: {"flagship": "", "news": ""} for p in VALID_AI_PROVIDERS})
        if prev_p in provider_models and not provider_models[prev_p]["flagship"]:
            provider_models[prev_p] = {
                "flagship": str(current.get("ai_flagship_model") or "").strip(),
                "news": str(current.get("ai_news_model") or "").strip(),
            }

        models_dirty = False
        if isinstance((inc_pm := updates.get("ai_provider_models")), dict):
            for p in VALID_AI_PROVIDERS:
                if isinstance((entry := inc_pm.get(p)), dict):
                    f_val, n_val = str(entry.get("flagship") or "").strip(), str(entry.get("news") or "").strip()
                    if f_val or n_val:
                        provider_models[p], models_dirty = {"flagship": f_val, "news": n_val}, True
        if any(k in updates for k in ("ai_flagship_model", "ai_news_model", "ai_provider")):
            provider_models[target_p] = {
                "flagship": str(updates.get("ai_flagship_model", current.get("ai_flagship_model")) or "").strip(),
                "news": str(updates.get("ai_news_model", current.get("ai_news_model")) or "").strip(),
            }
            models_dirty = True

        keys_dirty = False
        if updates.get("clear_ai_custom_api_key"):
            provider_keys[target_p], keys_dirty = "", True
        elif "ai_custom_api_key" in updates and (cleaned_key := str(updates.get("ai_custom_api_key") or "").strip()):
            provider_keys[target_p], keys_dirty = cleaned_key, True

        if models_dirty:
            upsert_setting(conn, "ai_provider_models", provider_models)
        if keys_dirty:
            upsert_setting(conn, "ai_provider_keys", provider_keys)
            upsert_setting(conn, "ai_custom_api_key", "")

        for k, v in updates.items():
            if k not in DEFAULT_SETTINGS or k in ("ai_custom_api_key", "ai_provider_keys", "ai_provider_models"):
                continue
            if k == "ai_provider": v = _norm_provider(v)
            elif k == "ai_custom_base_url": v = _normalize_base_url(v)
            elif k == "market_schedules": v = normalize_market_schedules(v)
            elif k == "investor_level":
                v = str(v or "beginner").strip().lower()
                if v not in ("beginner", "intermediate", "pro"): v = "beginner"
            upsert_setting(conn, k, v)
        return _read_settings_on_conn(conn, include_raw_secrets=True)

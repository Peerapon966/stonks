import re
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

from app.database import generate_line_link_code, get_public_settings, get_settings, update_settings
from app.db.constants import VALID_AI_PROVIDERS
from app.http import Field, HTTPException, Request, Router, parse_validated, q_bool, q_str, read_json_object
from app.plugins.line_plugin import line_plugin
from app.routers.auth import require_auth
from app.scheduler import VALID_WEEKLY_DAYS, get_scheduler_status, reschedule_briefing_job
from app.services.ai_advisor import fetch_openrouter_models, get_core_system_prompt
from app.services.ai_news import resolve_ai_provider_config, verify_ai_provider_connection
from app.services.concurrency import broadcast_event
from app.services.event_notifier import SUPPORTED_EVENTS, dispatch_event_notification, get_registered_channels
from app.services.security import rate_limiter, validate_safe_external_url

MODEL_ID_FORMAT_RE = re.compile(r"^[a-zA-Z0-9._-]+/[a-zA-Z0-9._:@/-]+$")
FLEX_MODEL_ID_FORMAT_RE = re.compile(r"^[a-zA-Z0-9._:@/-]+$")
VALID_INVESTOR_LEVELS, VALID_CURRENCIES, MAX_CUSTOM_PROMPT_LEN = {"beginner", "intermediate", "pro"}, {"USD", "THB"}, 4000
_STRIP_FIELDS = ("ai_custom_base_url", "ai_custom_api_key", "ai_flagship_model", "ai_news_model", "line_user_id", "user_timezone", "money_plan_timezone")
_LOWER_FIELDS = ("ai_provider", "money_plan_weekly_day")
_SETTINGS_NOTIFY_KEYS = ("ai_provider", "ai_custom_base_url", "ai_flagship_model", "ai_news_model", "investor_level", "custom_advisor_prompt", "market_schedules", "user_timezone")
_TEST_AI_SCHEMA = {
    "ai_provider": Field("str", default=None, nullable=True, max_len=32),
    "ai_custom_base_url": Field("str", default=None, nullable=True, max_len=300),
    "ai_custom_api_key": Field("str", default=None, nullable=True, max_len=400),
    "ai_flagship_model": Field("str", default=None, nullable=True, max_len=200),
    "clear_ai_custom_api_key": Field("bool", default=False),
}

router = Router(prefix="/api/settings", auth_dep=require_auth)


def _settings_response(pub: Optional[Dict[str, Any]] = None, sched: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {"settings": pub if pub is not None else get_public_settings(), "scheduler": sched if sched is not None else get_scheduler_status(), "supported_events": SUPPORTED_EVENTS, "registered_channels": get_registered_channels(), "core_system_prompt": get_core_system_prompt()}


def _resolve_candidate_provider_cfg(raw: Dict[str, Any], provider_override: Optional[str] = None, base_url_override: Optional[str] = None, api_key_override: Optional[str] = None, *, clear_api_key: bool = False, require_custom_url: bool = False) -> Dict[str, Any]:
    raw_p = str(provider_override or raw.get("ai_provider") or "openrouter").strip().lower()
    eff_p = raw_p if raw_p in VALID_AI_PROVIDERS else "openrouter"
    saved_url = str(raw.get("ai_custom_base_url") or "").strip().rstrip("/")
    cand_url = str(base_url_override).strip().rstrip("/") if base_url_override is not None else saved_url
    if eff_p == "custom" and (cand_url or require_custom_url):
        cand_url = validate_safe_external_url(cand_url, allow_http=False)
    pkeys = dict(raw.get("ai_provider_keys") or {})
    if clean_k := str(api_key_override or "").strip(): pkeys[eff_p] = clean_k
    elif clear_api_key or (eff_p == "custom" and cand_url and cand_url != saved_url): pkeys[eff_p] = ""
    return resolve_ai_provider_config({**raw, "ai_provider": eff_p, "ai_custom_base_url": cand_url, "ai_provider_keys": pkeys, "ai_custom_api_key": pkeys.get(eff_p, "")})


async def validate_settings_payload(payload: Dict[str, Any]) -> Dict[str, str]:
    if not isinstance(payload, dict): return {"_form": "Settings payload must be a JSON object."}
    current = get_settings(include_raw_secrets=False)
    merged, errors = {**current, **payload}, {}

    for k, msg in (("enable_reasoning", "Extended reasoning flag must be true or false."), ("money_plan_weekly_digest_enabled", "Weekly Money Plan digest toggle must be true or false."), ("event_notifications_enabled", "Event notifications toggle must be a boolean.")):
        if k in payload and not isinstance(payload[k], bool): errors[k] = msg
    for k, allowed, upper, msg in (
        ("ai_provider", VALID_AI_PROVIDERS, False, "AI provider must be one of: openrouter, opencode, custom."),
        ("investor_level", VALID_INVESTOR_LEVELS, False, "Investment experience level must be one of: beginner, intermediate, pro."),
        ("display_currency", VALID_CURRENCIES, True, "Display currency must be USD or THB."),
        ("money_plan_weekly_day", VALID_WEEKLY_DAYS, False, "Weekly digest day must be one of: mon, tue, wed, thu, fri, sat, sun."),
    ):
        if k in payload:
            v = payload[k]
            norm = (v.strip().upper() if upper else v.strip().lower()) if isinstance(v, str) else None
            if norm not in allowed:
                errors[k] = msg
    for k, lo, hi, msg in (("money_plan_weekly_hour", 0, 23, "Weekly digest hour must be a whole number between 0 and 23."), ("money_plan_weekly_minute", 0, 59, "Weekly digest minute must be a whole number between 0 and 59.")):
        if k in payload and (isinstance(v := payload[k], bool) or not isinstance(v, int) or v < lo or v > hi): errors[k] = msg
    for k, req_msg in (("user_timezone", "Display timezone is required."), ("money_plan_timezone", "Weekly digest timezone is required.")):
        if k in payload:
            if not isinstance(v := payload[k], str) or not v.strip(): errors[k] = req_msg
            else:
                try: ZoneInfo(v.strip())
                except Exception: errors[k] = f"Unknown IANA timezone '{v.strip()}'."
    for k, valid_ids, tmsg, upref in (("event_channels", {line_plugin.plugin_id}, "Event channels must be a list of channel IDs.", "Unknown notification channel(s)"), ("subscribed_events", {e["id"] for e in SUPPORTED_EVENTS}, "Subscribed events must be a list of event IDs.", "Unknown event ID(s)")):
        if k in payload:
            if not isinstance(raw := payload[k], list) or not all(isinstance(x, str) for x in raw): errors[k] = tmsg
            elif unk := [x for x in raw if x not in valid_ids]: errors[k] = f"{upref}: {', '.join(unk)}."

    eff_p = str(merged.get("ai_provider") or "openrouter").strip().lower()
    eff_p = eff_p if eff_p in VALID_AI_PROVIDERS else "openrouter"
    if "ai_custom_base_url" in payload or eff_p == "custom":
        raw_url = merged.get("ai_custom_base_url")
        if raw_url is not None and not isinstance(raw_url, str): errors["ai_custom_base_url"] = "Custom Base URL must be a valid URL string."
        else:
            clean_url = str(raw_url or "").strip().rstrip("/")
            if eff_p == "custom" and not clean_url: errors["ai_custom_base_url"] = "Base URL is required when using a Custom OpenAI-compatible provider (e.g. https://api.example.com/v1)."
            elif clean_url:
                try: validate_safe_external_url(clean_url, allow_http=False)
                except ValueError as exc: errors["ai_custom_base_url"] = str(exc)

    if "ai_custom_api_key" in payload:
        rk = payload["ai_custom_api_key"]
        if rk is not None and not isinstance(rk, str): errors["ai_custom_api_key"] = "Provider API key must be text."
        elif isinstance(rk, str) and len(rk) > 400: errors["ai_custom_api_key"] = "Provider API key is too long."

    clear_key = bool(payload.get("clear_ai_custom_api_key"))
    new_key = isinstance(payload.get("ai_custom_api_key"), str) and bool(payload["ai_custom_api_key"].strip()) and not clear_key
    prov_chg = "ai_provider" in payload and eff_p != str(current.get("ai_provider") or "openrouter").strip().lower()
    url_chg = eff_p == "custom" and "ai_custom_base_url" in payload and str(merged.get("ai_custom_base_url") or "").strip().rstrip("/") != str(current.get("ai_custom_base_url") or "").strip().rstrip("/")
    if (new_key or clear_key or prov_chg or url_chg) and not any(k in errors for k in ("ai_provider", "ai_custom_base_url", "ai_custom_api_key")):
        raw_s = get_settings(include_raw_secrets=True)
        pcfg = _resolve_candidate_provider_cfg(raw_s, eff_p, str(merged.get("ai_custom_base_url") or ""), payload.get("ai_custom_api_key") if new_key else None, clear_api_key=clear_key)
        if pcfg["api_key"]:
            ver = await verify_ai_provider_connection(eff_p, pcfg["base_url"], pcfg["api_key"], str(merged.get("ai_flagship_model") or "").strip())
            if not ver.get("ok"):
                field, emsg = str(ver.get("field") or "ai_custom_api_key"), str(ver.get("error") or "API key verification failed.")
                if not new_key and (clear_key or not str((raw_s.get("ai_provider_keys") or {}).get(eff_p) or "").strip()) and field == "ai_custom_api_key":
                    emsg = f"Server .env API key failed verification — {emsg}"
                errors[field] = emsg

    catalog_ids = {m["id"] for m in await fetch_openrouter_models(False, "openrouter") if m.get("id")} if (("ai_flagship_model" in payload or "ai_news_model" in payload) and eff_p == "openrouter") else set()
    m_re = MODEL_ID_FORMAT_RE if eff_p == "openrouter" else FLEX_MODEL_ID_FORMAT_RE
    for k, req in (("ai_flagship_model", True), ("ai_news_model", False)):
        if k not in payload: continue
        if not isinstance(rm := payload[k], str): errors[k] = "Briefing & Chat model ID is required." if req else "News Summarizer model ID must be a string."
        elif not (mid := rm.strip()):
            if req: errors[k] = "Briefing & Chat model ID is required."
        elif len(mid) > 200 or not m_re.match(mid):
            errors[k] = "Invalid model ID format (expected 'provider/model-name', e.g. 'anthropic/claude-opus-4.6')." if eff_p == "openrouter" else "Invalid model ID format (letters, numbers, '.', '_', '-', ':', '/', '@' only)."
        elif eff_p == "openrouter" and catalog_ids and mid not in catalog_ids:
            errors[k] = f"Model '{mid}' was not found in OpenRouter's live catalog. Select a valid model from the list."

    if "custom_advisor_prompt" in payload:
        rp = payload["custom_advisor_prompt"]
        if not isinstance(rp, str): errors["custom_advisor_prompt"] = "Additional instructions must be text."
        elif len(rp) > MAX_CUSTOM_PROMPT_LEN: errors["custom_advisor_prompt"] = f"Additional instructions cannot exceed {MAX_CUSTOM_PROMPT_LEN:,} characters."

    if "market_schedules" in payload:
        rs = payload["market_schedules"]
        if not isinstance(rs, dict): errors["market_schedules"] = "Market schedules must be an object."
        else:
            for mid, cfg in rs.items():
                if not isinstance(cfg, dict): errors["market_schedules"] = f"Invalid schedule entry for '{mid}'."; break
                if "enabled" in cfg and not isinstance(cfg["enabled"], bool): errors["market_schedules"] = f"Schedule 'enabled' for '{mid}' must be a boolean."; break
                if "offset_minutes" in cfg:
                    off = cfg["offset_minutes"]
                    if isinstance(off, bool) or not isinstance(off, int): errors["market_schedules"] = f"Schedule offset for '{mid}' must be a whole number of minutes."; break
                    if off < 0 or off > 1435 or (off % 5) != 0: errors["market_schedules"] = f"Schedule offset for '{mid}' must be between 0 and 1435 minutes in 5-minute increments."; break

    errors.update(line_plugin.validate_user_config(merged, payload))
    return errors


@router.get("")
async def get_settings_endpoint(_request: Request) -> Dict[str, Any]: return _settings_response()


@router.put("")
async def update_settings_endpoint(request: Request) -> Dict[str, Any]:
    payload = await read_json_object(request)
    if errs := await validate_settings_payload(payload):
        raise HTTPException(status_code=422, detail={"message": next(iter(errs.values())), "field_errors": errs})
    san = {k: v for k, v in payload.items() if k not in ("line_link_code", "line_link_code_expires_at", "available_cash_usd")}
    for k in _STRIP_FIELDS:
        if isinstance(san.get(k), str): san[k] = san[k].strip()
    for k in _LOWER_FIELDS:
        if isinstance(san.get(k), str): san[k] = san[k].strip().lower()
    if isinstance(san.get("display_currency"), str): san["display_currency"] = san["display_currency"].strip().upper()

    updated, sched, pub = update_settings(san), reschedule_briefing_job(), get_public_settings()
    broadcast_event("settings_updated", {"settings": pub, "scheduler": sched})
    if any(k in payload for k in _SETTINGS_NOTIFY_KEYS):
        hrs, rem = divmod(int(updated.get("schedule_minutes_before_open") or 0), 60)
        await dispatch_event_notification(
            "settings_updated", "Settings / Schedule Updated",
            f"• AI Provider: {resolve_ai_provider_config(updated)['provider_label']}\n• Briefing Model: {updated.get('ai_flagship_model')}\n"
            f"• News Model: {(updated.get('ai_news_model') or '').strip() or 'Same as Briefing'}\n• Advisor Level: {str(updated.get('investor_level') or 'beginner').title()}\n"
            f"• Timezone: {updated.get('user_timezone')}\n• US Briefing: {hrs}h {rem:02d}m before open ({'Enabled' if updated.get('schedule_enabled') else 'Paused'})",
        )
    return _settings_response(pub, sched)


@router.get("/models")
async def get_openrouter_models_endpoint(request: Request) -> Dict[str, Any]:
    bu = q_str(request, "base_url", default="", max_len=300)
    try:
        cfg = _resolve_candidate_provider_cfg(get_settings(True), q_str(request, "provider", default="") or None, bu if bu.strip() else None)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    models = await fetch_openrouter_models(q_bool(request, "force_refresh", default=False), cfg["provider"], cfg["base_url"], cfg["api_key"])
    return {"provider": cfg["provider"], "count": len(models), "models": models}


@router.post("/test-ai")
async def test_ai_provider_endpoint(request: Request) -> Dict[str, Any]:
    p = await parse_validated(request, _TEST_AI_SCHEMA)
    if not rate_limiter.allow("test_ai_provider", limit=20, window_seconds=60.0):
        raise HTTPException(status_code=429, detail="Too many provider verification requests. Please wait a minute.")
    raw = get_settings(True)
    try:
        cfg = _resolve_candidate_provider_cfg(raw, p["ai_provider"], p["ai_custom_base_url"], p["ai_custom_api_key"], clear_api_key=bool(p["clear_ai_custom_api_key"]), require_custom_url=True)
    except ValueError as exc:
        return {"ok": False, "field": "ai_custom_base_url", "error": str(exc)}
    return await verify_ai_provider_connection(cfg["provider"], cfg["base_url"], cfg["api_key"], str(p["ai_flagship_model"] or raw.get("ai_flagship_model") or "").strip())


def _require_plugin(pid: str) -> Any:
    if pid != line_plugin.plugin_id: raise HTTPException(status_code=404, detail=f"Plugin '{pid}' not found")
    return line_plugin


@router.post("/plugins/{plugin_id}/test")
async def test_plugin_notification_endpoint(request: Request) -> Dict[str, Any]:
    return await _require_plugin(request.path_params["plugin_id"]).send_test_message()


@router.post("/plugins/{plugin_id}/link-code")
async def generate_plugin_link_code_endpoint(request: Request) -> Dict[str, Any]:
    _require_plugin(request.path_params["plugin_id"])
    return generate_line_link_code(ttl_minutes=10)

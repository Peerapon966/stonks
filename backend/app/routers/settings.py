import re
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

from app.http import Field, HTTPException, Request, Router, parse_validated, q_bool, q_str, read_json_object

from app.database import (
    generate_line_link_code,
    get_public_settings,
    get_settings,
    update_settings,
)
from app.db.constants import VALID_AI_PROVIDERS
from app.plugins.line_plugin import line_plugin
from app.routers.auth import require_auth
from app.scheduler import VALID_WEEKLY_DAYS, get_scheduler_status, reschedule_briefing_job
from app.services.ai_advisor import fetch_openrouter_models, get_core_system_prompt
from app.services.ai_news import resolve_ai_provider_config, verify_ai_provider_connection
from app.services.concurrency import broadcast_event
from app.services.event_notifier import (
    SUPPORTED_EVENTS,
    dispatch_event_notification,
    get_registered_channels,
)
from app.services.security import rate_limiter, validate_safe_external_url

MODEL_ID_FORMAT_RE = re.compile(r"^[a-zA-Z0-9._-]+/[a-zA-Z0-9._:@/-]+$")
FLEX_MODEL_ID_FORMAT_RE = re.compile(r"^[a-zA-Z0-9._:@/-]+$")
VALID_INVESTOR_LEVELS = {"beginner", "intermediate", "pro"}
VALID_CURRENCIES = {"USD", "THB"}
MAX_CUSTOM_PROMPT_LEN = 4000
_STRIP_FIELDS = (
    "ai_custom_base_url",
    "ai_custom_api_key",
    "ai_flagship_model",
    "ai_news_model",
    "line_user_id",
    "user_timezone",
    "money_plan_timezone",
)
_LOWER_FIELDS = ("ai_provider", "money_plan_weekly_day")
_SETTINGS_NOTIFY_KEYS = (
    "ai_provider",
    "ai_custom_base_url",
    "ai_flagship_model",
    "ai_news_model",
    "investor_level",
    "custom_advisor_prompt",
    "market_schedules",
    "user_timezone",
)

router = Router(prefix="/api/settings", auth_dep=require_auth)


def _settings_response(
    pub_settings: Optional[Dict[str, Any]] = None,
    scheduler_data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return {
        "settings": pub_settings if pub_settings is not None else get_public_settings(),
        "scheduler": scheduler_data if scheduler_data is not None else get_scheduler_status(),
        "supported_events": SUPPORTED_EVENTS,
        "registered_channels": get_registered_channels(),
        "core_system_prompt": get_core_system_prompt(),
    }


def _resolve_candidate_provider_cfg(
    raw_settings: Dict[str, Any],
    provider_override: Optional[str] = None,
    base_url_override: Optional[str] = None,
    api_key_override: Optional[str] = None,
    *,
    clear_api_key: bool = False,
    require_custom_url: bool = False,
) -> Dict[str, Any]:
    """Resolve candidate AI provider config with SSRF validation & unpersisted-URL key isolation."""
    raw_prov = str(provider_override or raw_settings.get("ai_provider") or "openrouter").strip().lower()
    eff_provider = raw_prov if raw_prov in VALID_AI_PROVIDERS else "openrouter"
    saved_custom_url = str(raw_settings.get("ai_custom_base_url") or "").strip().rstrip("/")
    candidate_url = (
        str(base_url_override).strip().rstrip("/")
        if base_url_override is not None
        else saved_custom_url
    )
    if eff_provider == "custom" and (candidate_url or require_custom_url):
        candidate_url = validate_safe_external_url(candidate_url, allow_http=False)

    provider_keys = dict(raw_settings.get("ai_provider_keys") or {})
    clean_key = str(api_key_override or "").strip()
    if clean_key:
        provider_keys[eff_provider] = clean_key
    elif clear_api_key or (eff_provider == "custom" and candidate_url and candidate_url != saved_custom_url):
        # Clear saved override when reverting to .env or switching to a different unpersisted custom URL
        provider_keys[eff_provider] = ""

    eff_settings = {
        **raw_settings,
        "ai_provider": eff_provider,
        "ai_custom_base_url": candidate_url,
        "ai_provider_keys": provider_keys,
        "ai_custom_api_key": provider_keys.get(eff_provider, ""),
    }
    return resolve_ai_provider_config(eff_settings)


async def validate_settings_payload(payload: Dict[str, Any]) -> Dict[str, str]:
    """
    Server-side validation for PUT /api/settings (never trust frontend input).
    Returns a dict of {field_key: human_readable_error}. Empty dict means valid.
    """
    if not isinstance(payload, dict):
        return {"_form": "Settings payload must be a JSON object."}

    current = get_settings(include_raw_secrets=False)
    merged = {**current, **payload}
    errors: Dict[str, str] = {}

    def _check_bool(key: str, msg: str) -> None:
        if key in payload and not isinstance(payload[key], bool):
            errors[key] = msg

    def _check_enum(key: str, allowed: Any, msg: str, *, upper: bool = False) -> None:
        if key not in payload:
            return
        val = payload[key]
        norm = (val.strip().upper() if upper else val.strip().lower()) if isinstance(val, str) else None
        if norm not in allowed:
            errors[key] = msg

    def _check_tz(key: str, req_msg: str) -> None:
        if key not in payload:
            return
        val = payload[key]
        if not isinstance(val, str) or not val.strip():
            errors[key] = req_msg
        else:
            try:
                ZoneInfo(val.strip())
            except Exception:
                errors[key] = f"Unknown IANA timezone '{val.strip()}'."

    def _check_int_range(key: str, lo: int, hi: int, msg: str) -> None:
        if key not in payload:
            return
        val = payload[key]
        if isinstance(val, bool) or not isinstance(val, int) or val < lo or val > hi:
            errors[key] = msg

    def _check_id_list(key: str, valid_ids: set[str], type_msg: str, unknown_prefix: str) -> None:
        if key not in payload:
            return
        raw = payload[key]
        if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
            errors[key] = type_msg
        elif unknown := [x for x in raw if x not in valid_ids]:
            errors[key] = f"{unknown_prefix}: {', '.join(unknown)}."

    # 0. AI Provider & Custom Base URL validation
    _check_enum("ai_provider", VALID_AI_PROVIDERS, "AI provider must be one of: openrouter, opencode, custom.")
    eff_provider = str(merged.get("ai_provider") or "openrouter").strip().lower()
    if eff_provider not in VALID_AI_PROVIDERS:
        eff_provider = "openrouter"

    if "ai_custom_base_url" in payload or eff_provider == "custom":
        raw_url = merged.get("ai_custom_base_url")
        if raw_url is not None and not isinstance(raw_url, str):
            errors["ai_custom_base_url"] = "Custom Base URL must be a valid URL string."
        else:
            clean_url = str(raw_url or "").strip().rstrip("/")
            if eff_provider == "custom" and not clean_url:
                errors["ai_custom_base_url"] = (
                    "Base URL is required when using a Custom OpenAI-compatible provider (e.g. https://api.example.com/v1)."
                )
            elif clean_url:
                try:
                    validate_safe_external_url(clean_url, allow_http=False)
                except ValueError as exc:
                    errors["ai_custom_base_url"] = str(exc)

    if "ai_custom_api_key" in payload:
        raw_k = payload["ai_custom_api_key"]
        if raw_k is not None and not isinstance(raw_k, str):
            errors["ai_custom_api_key"] = "Provider API key must be text."
        elif isinstance(raw_k, str) and len(raw_k) > 400:
            errors["ai_custom_api_key"] = "Provider API key is too long."

    # Live-verify new API key, or effective (.env / saved) key when switching provider,
    # reverting to .env server key, or changing custom base URL.
    clear_key = bool(payload.get("clear_ai_custom_api_key"))
    new_key_submitted = (
        isinstance(payload.get("ai_custom_api_key"), str)
        and bool(payload["ai_custom_api_key"].strip())
        and not clear_key
    )
    curr_provider = str(current.get("ai_provider") or "openrouter").strip().lower()
    provider_changed = "ai_provider" in payload and eff_provider != curr_provider
    custom_url_changed = (
        eff_provider == "custom"
        and "ai_custom_base_url" in payload
        and str(merged.get("ai_custom_base_url") or "").strip().rstrip("/")
        != str(current.get("ai_custom_base_url") or "").strip().rstrip("/")
    )
    if (new_key_submitted or clear_key or provider_changed or custom_url_changed) and not any(
        k in errors for k in ("ai_provider", "ai_custom_base_url", "ai_custom_api_key")
    ):
        raw_settings = get_settings(include_raw_secrets=True)
        probe_cfg = _resolve_candidate_provider_cfg(
            raw_settings,
            provider_override=eff_provider,
            base_url_override=str(merged.get("ai_custom_base_url") or ""),
            api_key_override=payload.get("ai_custom_api_key") if new_key_submitted else None,
            clear_api_key=clear_key,
        )
        if probe_cfg["api_key"]:
            ver = await verify_ai_provider_connection(
                provider=eff_provider,
                base_url=probe_cfg["base_url"],
                api_key=probe_cfg["api_key"],
                model_id=str(merged.get("ai_flagship_model") or "").strip(),
            )
            if not ver.get("ok"):
                field = str(ver.get("field") or "ai_custom_api_key")
                err_msg = str(ver.get("error") or "API key verification failed.")
                using_env_key = not new_key_submitted and (
                    clear_key or not str((raw_settings.get("ai_provider_keys") or {}).get(eff_provider) or "").strip()
                )
                if using_env_key and field == "ai_custom_api_key":
                    err_msg = f"Server .env API key failed verification — {err_msg}"
                errors[field] = err_msg

    # 1. AI Model validation (checked against live OpenRouter catalog when using OpenRouter)
    catalog_ids: set[str] = set()
    if ("ai_flagship_model" in payload or "ai_news_model" in payload) and eff_provider == "openrouter":
        catalog = await fetch_openrouter_models(force_refresh=False, provider="openrouter")
        catalog_ids = {m["id"] for m in catalog if m.get("id")}

    model_re = MODEL_ID_FORMAT_RE if eff_provider == "openrouter" else FLEX_MODEL_ID_FORMAT_RE
    for key, required in (("ai_flagship_model", True), ("ai_news_model", False)):
        if key not in payload:
            continue
        raw_m = payload[key]
        if not isinstance(raw_m, str):
            errors[key] = "Briefing & Chat model ID is required." if required else "News Summarizer model ID must be a string."
            continue
        m_id = raw_m.strip()
        if not m_id:
            if required:
                errors[key] = "Briefing & Chat model ID is required."
            continue
        if len(m_id) > 200 or not model_re.match(m_id):
            errors[key] = (
                "Invalid model ID format (expected 'provider/model-name', e.g. 'anthropic/claude-opus-4.6')."
                if eff_provider == "openrouter"
                else "Invalid model ID format (letters, numbers, '.', '_', '-', ':', '/', '@' only)."
            )
        elif eff_provider == "openrouter" and catalog_ids and m_id not in catalog_ids:
            errors[key] = f"Model '{m_id}' was not found in OpenRouter's live catalog. Select a valid model from the list."

    _check_bool("enable_reasoning", "Extended reasoning flag must be true or false.")
    _check_enum("investor_level", VALID_INVESTOR_LEVELS, "Investment experience level must be one of: beginner, intermediate, pro.")

    if "custom_advisor_prompt" in payload:
        raw_p = payload["custom_advisor_prompt"]
        if not isinstance(raw_p, str):
            errors["custom_advisor_prompt"] = "Additional instructions must be text."
        elif len(raw_p) > MAX_CUSTOM_PROMPT_LEN:
            errors["custom_advisor_prompt"] = f"Additional instructions cannot exceed {MAX_CUSTOM_PROMPT_LEN:,} characters."

    # 2. Display Currency & Timezone (Cash is owned exclusively by the Cash Ledger)
    _check_enum("display_currency", VALID_CURRENCIES, "Display currency must be USD or THB.", upper=True)
    _check_tz("user_timezone", "Display timezone is required.")

    # 3. Market Schedules (0m .. 1435m, 5-minute steps)
    if "market_schedules" in payload:
        raw_sched = payload["market_schedules"]
        if not isinstance(raw_sched, dict):
            errors["market_schedules"] = "Market schedules must be an object."
        else:
            for mkt_id, cfg in raw_sched.items():
                if not isinstance(cfg, dict):
                    errors["market_schedules"] = f"Invalid schedule entry for '{mkt_id}'."
                    break
                if "enabled" in cfg and not isinstance(cfg["enabled"], bool):
                    errors["market_schedules"] = f"Schedule 'enabled' for '{mkt_id}' must be a boolean."
                    break
                if "offset_minutes" in cfg:
                    off = cfg["offset_minutes"]
                    if isinstance(off, bool) or not isinstance(off, int):
                        errors["market_schedules"] = f"Schedule offset for '{mkt_id}' must be a whole number of minutes."
                        break
                    if off < 0 or off > 1435 or (off % 5) != 0:
                        errors["market_schedules"] = (
                            f"Schedule offset for '{mkt_id}' must be between 0 and 1435 minutes in 5-minute increments."
                        )
                        break

    # 3b. Weekly Money Plan Digest Schedule
    _check_bool("money_plan_weekly_digest_enabled", "Weekly Money Plan digest toggle must be true or false.")
    _check_enum("money_plan_weekly_day", VALID_WEEKLY_DAYS, "Weekly digest day must be one of: mon, tue, wed, thu, fri, sat, sun.")
    _check_int_range("money_plan_weekly_hour", 0, 23, "Weekly digest hour must be a whole number between 0 and 23.")
    _check_int_range("money_plan_weekly_minute", 0, 59, "Weekly digest minute must be a whole number between 0 and 59.")
    _check_tz("money_plan_timezone", "Weekly digest timezone is required.")

    errors.update(line_plugin.validate_user_config(merged, payload))
    _check_bool("event_notifications_enabled", "Event notifications toggle must be a boolean.")
    _check_id_list("event_channels", {line_plugin.plugin_id}, "Event channels must be a list of channel IDs.", "Unknown notification channel(s)")
    _check_id_list("subscribed_events", {e["id"] for e in SUPPORTED_EVENTS}, "Subscribed events must be a list of event IDs.", "Unknown event ID(s)")
    return errors


@router.get("")
async def get_settings_endpoint(_request: Request) -> Dict[str, Any]:
    return _settings_response()


@router.put("")
async def update_settings_endpoint(request: Request) -> Dict[str, Any]:
    payload = await read_json_object(request)
    field_errors = await validate_settings_payload(payload)
    if field_errors:
        first_err = next(iter(field_errors.values()))
        raise HTTPException(
            status_code=422,
            detail={"message": first_err, "field_errors": field_errors},
        )

    sanitized = dict(payload)
    # Never allow client PUT /api/settings to forge server-managed link codes or overwrite ledger cash
    for protected in ("line_link_code", "line_link_code_expires_at", "available_cash_usd"):
        sanitized.pop(protected, None)
    for key in _STRIP_FIELDS:
        if isinstance(sanitized.get(key), str):
            sanitized[key] = sanitized[key].strip()
    for key in _LOWER_FIELDS:
        if isinstance(sanitized.get(key), str):
            sanitized[key] = sanitized[key].strip().lower()
    if isinstance(sanitized.get("display_currency"), str):
        sanitized["display_currency"] = sanitized["display_currency"].strip().upper()

    updated = update_settings(sanitized)
    sched = reschedule_briefing_job()
    pub_settings = get_public_settings()
    broadcast_event("settings_updated", {"settings": pub_settings, "scheduler": sched})
    if any(k in payload for k in _SETTINGS_NOTIFY_KEYS):
        mins = int(updated.get("schedule_minutes_before_open") or 0)
        hrs, rem = divmod(mins, 60)
        news_model_label = (updated.get("ai_news_model") or "").strip() or "Same as Briefing"
        provider_cfg = resolve_ai_provider_config(updated)
        await dispatch_event_notification(
            event_id="settings_updated",
            title="Settings / Schedule Updated",
            details=(
                f"• AI Provider: {provider_cfg['provider_label']}\n"
                f"• Briefing Model: {updated.get('ai_flagship_model')}\n"
                f"• News Model: {news_model_label}\n"
                f"• Advisor Level: {str(updated.get('investor_level') or 'beginner').title()}\n"
                f"• Timezone: {updated.get('user_timezone')}\n"
                f"• US Briefing: {hrs}h {rem:02d}m before open "
                f"({'Enabled' if updated.get('schedule_enabled') else 'Paused'})"
            ),
        )
    return _settings_response(pub_settings, sched)


_TEST_AI_SCHEMA = {
    "ai_provider": Field("str", default=None, nullable=True, max_len=32),
    "ai_custom_base_url": Field("str", default=None, nullable=True, max_len=300),
    "ai_custom_api_key": Field("str", default=None, nullable=True, max_len=400),
    "ai_flagship_model": Field("str", default=None, nullable=True, max_len=200),
    "clear_ai_custom_api_key": Field("bool", default=False),
}


@router.get("/models")
async def get_openrouter_models_endpoint(request: Request) -> Dict[str, Any]:
    force_refresh = q_bool(request, "force_refresh", default=False)
    provider = q_str(request, "provider", default="")
    base_url = q_str(request, "base_url", default="", max_len=300)
    raw_settings = get_settings(include_raw_secrets=True)
    try:
        cfg = _resolve_candidate_provider_cfg(
            raw_settings,
            provider_override=provider or None,
            base_url_override=base_url if base_url.strip() else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    models = await fetch_openrouter_models(
        force_refresh=force_refresh,
        provider=cfg["provider"],
        base_url=cfg["base_url"],
        api_key=cfg["api_key"],
    )
    return {"provider": cfg["provider"], "count": len(models), "models": models}


@router.post("/test-ai")
async def test_ai_provider_endpoint(request: Request) -> Dict[str, Any]:
    """Live-verify either the active saved/server API key or a newly entered API key."""
    payload = await parse_validated(request, _TEST_AI_SCHEMA)
    if not rate_limiter.allow("test_ai_provider", limit=20, window_seconds=60.0):
        raise HTTPException(
            status_code=429,
            detail="Too many provider verification requests. Please wait a minute.",
        )

    raw_settings = get_settings(include_raw_secrets=True)
    try:
        cfg = _resolve_candidate_provider_cfg(
            raw_settings,
            provider_override=payload["ai_provider"],
            base_url_override=payload["ai_custom_base_url"],
            api_key_override=payload["ai_custom_api_key"],
            clear_api_key=bool(payload["clear_ai_custom_api_key"]),
            require_custom_url=True,
        )
    except ValueError as exc:
        return {"ok": False, "field": "ai_custom_base_url", "error": str(exc)}

    candidate_model = str(
        payload["ai_flagship_model"] or raw_settings.get("ai_flagship_model") or ""
    ).strip()
    return await verify_ai_provider_connection(
        provider=cfg["provider"],
        base_url=cfg["base_url"],
        api_key=cfg["api_key"],
        model_id=candidate_model,
    )


def _require_plugin(plugin_id: str) -> Any:
    if plugin_id != line_plugin.plugin_id:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not found")
    return line_plugin


@router.post("/plugins/{plugin_id}/test")
async def test_plugin_notification_endpoint(request: Request) -> Dict[str, Any]:
    return await _require_plugin(request.path_params["plugin_id"]).send_test_message()


@router.post("/plugins/{plugin_id}/link-code")
async def generate_plugin_link_code_endpoint(request: Request) -> Dict[str, Any]:
    _require_plugin(request.path_params["plugin_id"])
    return generate_line_link_code(ttl_minutes=10)

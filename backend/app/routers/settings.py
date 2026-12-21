import re
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.database import (
    generate_line_link_code,
    get_public_settings,
    get_settings,
    update_settings,
)
from app.db.constants import VALID_AI_PROVIDERS
from app.plugins.registry import get_all_plugins, get_plugin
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
VALID_BASE_URL_RE = re.compile(r"^https?://[^\s/$.?#].[^\s]*$", re.IGNORECASE)
VALID_INVESTOR_LEVELS = {"beginner", "intermediate", "pro"}
VALID_CURRENCIES = {"USD", "THB"}
MAX_CUSTOM_PROMPT_LEN = 4000

router = APIRouter(
    prefix="/api/settings",
    tags=["settings"],
    dependencies=[Depends(require_auth)],
)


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

    # 0. AI Provider & Custom Base URL validation
    if "ai_provider" in payload:
        raw_prov = payload["ai_provider"]
        if not isinstance(raw_prov, str) or raw_prov.strip().lower() not in VALID_AI_PROVIDERS:
            errors["ai_provider"] = "AI provider must be one of: openrouter, opencode, custom."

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

    # Live-verify new API key before accepting & saving config
    new_key_submitted = (
        isinstance(payload.get("ai_custom_api_key"), str)
        and bool(payload["ai_custom_api_key"].strip())
        and not bool(payload.get("clear_ai_custom_api_key"))
    )
    if new_key_submitted and not any(
        k in errors for k in ("ai_provider", "ai_custom_base_url", "ai_custom_api_key")
    ):
        raw_full = get_settings(include_raw_secrets=True)
        probe_settings = {
            **raw_full,
            "ai_provider": eff_provider,
            "ai_custom_base_url": str(merged.get("ai_custom_base_url") or "").strip(),
            "ai_provider_keys": {
                **(raw_full.get("ai_provider_keys") or {}),
                eff_provider: payload["ai_custom_api_key"].strip(),
            },
            "ai_custom_api_key": payload["ai_custom_api_key"].strip(),
        }
        probe_cfg = resolve_ai_provider_config(probe_settings)
        probe_model = str(merged.get("ai_flagship_model") or "").strip()
        ver = await verify_ai_provider_connection(
            provider=eff_provider,
            base_url=probe_cfg["base_url"],
            api_key=probe_cfg["api_key"],
            model_id=probe_model,
        )
        if not ver.get("ok"):
            err_field = str(ver.get("field") or "ai_custom_api_key")
            errors[err_field] = str(ver.get("error") or "API key verification failed.")

    # 1. AI Model validation (checked against live OpenRouter catalog when using OpenRouter)
    checking_models = "ai_flagship_model" in payload or "ai_news_model" in payload
    catalog_ids: set[str] = set()
    if checking_models and eff_provider == "openrouter":
        catalog = await fetch_openrouter_models(force_refresh=False, provider="openrouter")
        catalog_ids = {m["id"] for m in catalog if m.get("id")}

    model_re = MODEL_ID_FORMAT_RE if eff_provider == "openrouter" else FLEX_MODEL_ID_FORMAT_RE

    if "ai_flagship_model" in payload:
        raw_m = payload["ai_flagship_model"]
        if not isinstance(raw_m, str) or not raw_m.strip():
            errors["ai_flagship_model"] = "Briefing & Chat model ID is required."
        else:
            m_id = raw_m.strip()
            if len(m_id) > 200 or not model_re.match(m_id):
                errors["ai_flagship_model"] = (
                    "Invalid model ID format (expected 'provider/model-name', e.g. 'anthropic/claude-opus-4.6')."
                    if eff_provider == "openrouter"
                    else "Invalid model ID format (letters, numbers, '.', '_', '-', ':', '/', '@' only)."
                )
            elif eff_provider == "openrouter" and catalog_ids and m_id not in catalog_ids:
                errors["ai_flagship_model"] = (
                    f"Model '{m_id}' was not found in OpenRouter's live catalog. Select a valid model from the list."
                )

    if "ai_news_model" in payload:
        raw_nm = payload["ai_news_model"]
        if not isinstance(raw_nm, str):
            errors["ai_news_model"] = "News Summarizer model ID must be a string."
        else:
            nm_id = raw_nm.strip()
            if nm_id:
                if len(nm_id) > 200 or not model_re.match(nm_id):
                    errors["ai_news_model"] = (
                        "Invalid model ID format (expected 'provider/model-name', or leave blank to reuse Briefing model)."
                        if eff_provider == "openrouter"
                        else "Invalid model ID format (or leave blank to reuse Briefing model)."
                    )
                elif eff_provider == "openrouter" and catalog_ids and nm_id not in catalog_ids:
                    errors["ai_news_model"] = (
                        f"Model '{nm_id}' was not found in OpenRouter's live catalog. Select a valid model or leave blank."
                    )

    if "enable_reasoning" in payload and not isinstance(payload["enable_reasoning"], bool):
        errors["enable_reasoning"] = "Extended reasoning flag must be true or false."

    if "investor_level" in payload:
        raw_lvl = payload["investor_level"]
        if not isinstance(raw_lvl, str) or raw_lvl.strip().lower() not in VALID_INVESTOR_LEVELS:
            errors["investor_level"] = (
                "Investment experience level must be one of: beginner, intermediate, pro."
            )

    if "custom_advisor_prompt" in payload:
        raw_p = payload["custom_advisor_prompt"]
        if not isinstance(raw_p, str):
            errors["custom_advisor_prompt"] = "Additional instructions must be text."
        elif len(raw_p) > MAX_CUSTOM_PROMPT_LEN:
            errors["custom_advisor_prompt"] = (
                f"Additional instructions cannot exceed {MAX_CUSTOM_PROMPT_LEN:,} characters."
            )

    # 2. Display Currency & Timezone (Cash is owned exclusively by the Cash Ledger)
    if "display_currency" in payload:
        raw_c = payload["display_currency"]
        if not isinstance(raw_c, str) or raw_c.strip().upper() not in VALID_CURRENCIES:
            errors["display_currency"] = "Display currency must be USD or THB."

    if "user_timezone" in payload:
        raw_tz = payload["user_timezone"]
        if not isinstance(raw_tz, str) or not raw_tz.strip():
            errors["user_timezone"] = "Display timezone is required."
        else:
            try:
                ZoneInfo(raw_tz.strip())
            except Exception:
                errors["user_timezone"] = f"Unknown IANA timezone '{raw_tz.strip()}'."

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
                        errors["market_schedules"] = (
                            f"Schedule offset for '{mkt_id}' must be a whole number of minutes."
                        )
                        break
                    if off < 0 or off > 1435 or (off % 5) != 0:
                        errors["market_schedules"] = (
                            f"Schedule offset for '{mkt_id}' must be between 0 and 1435 minutes in 5-minute increments."
                        )
                        break

    # 3b. Weekly Money Plan Digest Schedule
    if "money_plan_weekly_digest_enabled" in payload and not isinstance(
        payload["money_plan_weekly_digest_enabled"], bool
    ):
        errors["money_plan_weekly_digest_enabled"] = (
            "Weekly Money Plan digest toggle must be true or false."
        )

    if "money_plan_weekly_day" in payload:
        raw_day = payload["money_plan_weekly_day"]
        if not isinstance(raw_day, str) or raw_day.strip().lower() not in VALID_WEEKLY_DAYS:
            errors["money_plan_weekly_day"] = (
                "Weekly digest day must be one of: mon, tue, wed, thu, fri, sat, sun."
            )

    if "money_plan_weekly_hour" in payload:
        raw_hr = payload["money_plan_weekly_hour"]
        if isinstance(raw_hr, bool) or not isinstance(raw_hr, int) or raw_hr < 0 or raw_hr > 23:
            errors["money_plan_weekly_hour"] = (
                "Weekly digest hour must be a whole number between 0 and 23."
            )

    if "money_plan_weekly_minute" in payload:
        raw_min = payload["money_plan_weekly_minute"]
        if isinstance(raw_min, bool) or not isinstance(raw_min, int) or raw_min < 0 or raw_min > 59:
            errors["money_plan_weekly_minute"] = (
                "Weekly digest minute must be a whole number between 0 and 59."
            )

    if "money_plan_timezone" in payload:
        raw_mptz = payload["money_plan_timezone"]
        if not isinstance(raw_mptz, str) or not raw_mptz.strip():
            errors["money_plan_timezone"] = "Weekly digest timezone is required."
        else:
            try:
                ZoneInfo(raw_mptz.strip())
            except Exception:
                errors["money_plan_timezone"] = f"Unknown IANA timezone '{raw_mptz.strip()}'."

    # 4. Generic Notification Plugin Validations (e.g. LINE User ID required when enabled)
    for plugin in get_all_plugins():
        plugin_errors = plugin.validate_user_config(merged, payload)
        errors.update(plugin_errors)

    # 5. Event Notifications & Subscriptions
    if "event_notifications_enabled" in payload and not isinstance(
        payload["event_notifications_enabled"], bool
    ):
        errors["event_notifications_enabled"] = "Event notifications toggle must be a boolean."

    if "event_channels" in payload:
        raw_ch = payload["event_channels"]
        valid_channel_ids = {p.plugin_id for p in get_all_plugins()}
        if not isinstance(raw_ch, list) or not all(isinstance(c, str) for c in raw_ch):
            errors["event_channels"] = "Event channels must be a list of channel IDs."
        else:
            unknown = [c for c in raw_ch if c not in valid_channel_ids]
            if unknown:
                errors["event_channels"] = f"Unknown notification channel(s): {', '.join(unknown)}."

    if "subscribed_events" in payload:
        raw_ev = payload["subscribed_events"]
        valid_event_ids = {e["id"] for e in SUPPORTED_EVENTS}
        if not isinstance(raw_ev, list) or not all(isinstance(e, str) for e in raw_ev):
            errors["subscribed_events"] = "Subscribed events must be a list of event IDs."
        else:
            unknown_ev = [e for e in raw_ev if e not in valid_event_ids]
            if unknown_ev:
                errors["subscribed_events"] = f"Unknown event ID(s): {', '.join(unknown_ev)}."

    return errors


@router.get("")
async def get_settings_endpoint() -> Dict[str, Any]:
    return {
        "settings": get_public_settings(),
        "scheduler": get_scheduler_status(),
        "supported_events": SUPPORTED_EVENTS,
        "registered_channels": get_registered_channels(),
        "core_system_prompt": get_core_system_prompt(),
    }


@router.put("")
async def update_settings_endpoint(payload: Dict[str, Any]) -> Dict[str, Any]:
    field_errors = await validate_settings_payload(payload)
    if field_errors:
        first_err = next(iter(field_errors.values()))
        raise HTTPException(
            status_code=422,
            detail={
                "message": first_err,
                "field_errors": field_errors,
            },
        )

    sanitized = dict(payload)
    # Never allow client PUT /api/settings to forge server-managed link codes or overwrite ledger cash
    sanitized.pop("line_link_code", None)
    sanitized.pop("line_link_code_expires_at", None)
    sanitized.pop("available_cash_usd", None)
    if "ai_provider" in sanitized and isinstance(sanitized["ai_provider"], str):
        sanitized["ai_provider"] = sanitized["ai_provider"].strip().lower()
    if "ai_custom_base_url" in sanitized and isinstance(sanitized["ai_custom_base_url"], str):
        sanitized["ai_custom_base_url"] = sanitized["ai_custom_base_url"].strip()
    if "ai_custom_api_key" in sanitized and isinstance(sanitized["ai_custom_api_key"], str):
        sanitized["ai_custom_api_key"] = sanitized["ai_custom_api_key"].strip()
    if "ai_flagship_model" in sanitized and isinstance(sanitized["ai_flagship_model"], str):
        sanitized["ai_flagship_model"] = sanitized["ai_flagship_model"].strip()
    if "ai_news_model" in sanitized and isinstance(sanitized["ai_news_model"], str):
        sanitized["ai_news_model"] = sanitized["ai_news_model"].strip()
    if "line_user_id" in sanitized and isinstance(sanitized["line_user_id"], str):
        sanitized["line_user_id"] = sanitized["line_user_id"].strip()
    if "user_timezone" in sanitized and isinstance(sanitized["user_timezone"], str):
        sanitized["user_timezone"] = sanitized["user_timezone"].strip()
    if "display_currency" in sanitized and isinstance(sanitized["display_currency"], str):
        sanitized["display_currency"] = sanitized["display_currency"].strip().upper()
    if "money_plan_weekly_day" in sanitized and isinstance(sanitized["money_plan_weekly_day"], str):
        sanitized["money_plan_weekly_day"] = sanitized["money_plan_weekly_day"].strip().lower()
    if "money_plan_timezone" in sanitized and isinstance(sanitized["money_plan_timezone"], str):
        sanitized["money_plan_timezone"] = sanitized["money_plan_timezone"].strip()

    updated = update_settings(sanitized)
    sched = reschedule_briefing_job()
    pub_settings = get_public_settings()
    broadcast_event(
        "settings_updated",
        {
            "settings": pub_settings,
            "scheduler": sched,
        },
    )
    if any(
        k in payload
        for k in (
            "ai_provider",
            "ai_custom_base_url",
            "ai_flagship_model",
            "ai_news_model",
            "investor_level",
            "custom_advisor_prompt",
            "market_schedules",
            "user_timezone",
        )
    ):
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
    return {
        "settings": pub_settings,
        "scheduler": sched,
        "supported_events": SUPPORTED_EVENTS,
        "registered_channels": get_registered_channels(),
        "core_system_prompt": get_core_system_prompt(),
    }


class TestAiProviderPayload(BaseModel):
    ai_provider: Optional[str] = Field(None, max_length=32)
    ai_custom_base_url: Optional[str] = Field(None, max_length=300)
    ai_custom_api_key: Optional[str] = Field(None, max_length=400)
    ai_flagship_model: Optional[str] = Field(None, max_length=200)


@router.get("/models")
async def get_openrouter_models_endpoint(
    force_refresh: bool = Query(
        False, description="Force refresh live model catalog"
    ),
    provider: str = Query(
        "", description="Optional provider override: openrouter | opencode | custom"
    ),
    base_url: str = Query(
        "", max_length=300, description="Optional custom base URL override when provider=custom"
    ),
) -> Dict[str, Any]:
    raw_settings = get_settings(include_raw_secrets=True)
    eff_provider = (provider or raw_settings.get("ai_provider") or "openrouter").strip().lower()
    if eff_provider not in VALID_AI_PROVIDERS:
        eff_provider = "openrouter"
    saved_custom_url = str(raw_settings.get("ai_custom_base_url") or "").strip().rstrip("/")
    override_url = base_url.strip().rstrip("/")
    eff_custom_url = override_url or saved_custom_url
    if eff_provider == "custom" and eff_custom_url:
        try:
            eff_custom_url = validate_safe_external_url(eff_custom_url, allow_http=False)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Never forward saved keys to an unpersisted override base_url
    send_key = ""
    eff_settings = {
        **raw_settings,
        "ai_provider": eff_provider,
        "ai_custom_base_url": eff_custom_url,
    }
    provider_cfg = resolve_ai_provider_config(eff_settings)
    if eff_provider != "custom" or not override_url or override_url == saved_custom_url:
        send_key = provider_cfg["api_key"]

    models = await fetch_openrouter_models(
        force_refresh=force_refresh,
        provider=eff_provider,
        base_url=provider_cfg["base_url"],
        api_key=send_key,
    )
    return {
        "provider": eff_provider,
        "count": len(models),
        "models": models,
    }


@router.post("/test-ai")
async def test_ai_provider_endpoint(payload: TestAiProviderPayload) -> Dict[str, Any]:
    """Live-verify either the active saved/server API key or a newly entered API key."""
    if not rate_limiter.allow("test_ai_provider", limit=20, window_seconds=60.0):
        raise HTTPException(
            status_code=429,
            detail="Too many provider verification requests. Please wait a minute.",
        )

    raw_settings = get_settings(include_raw_secrets=True)
    raw_prov = str(payload.ai_provider or raw_settings.get("ai_provider") or "openrouter").strip().lower()
    eff_provider = raw_prov if raw_prov in VALID_AI_PROVIDERS else "openrouter"
    candidate_key = str(payload.ai_custom_api_key or "").strip()
    saved_custom_url = str(raw_settings.get("ai_custom_base_url") or "").strip().rstrip("/")
    candidate_url = str(
        payload.ai_custom_base_url
        if payload.ai_custom_base_url is not None
        else saved_custom_url
    ).strip().rstrip("/")
    candidate_model = str(
        payload.ai_flagship_model or raw_settings.get("ai_flagship_model") or ""
    ).strip()

    if eff_provider == "custom":
        try:
            candidate_url = validate_safe_external_url(candidate_url, allow_http=False)
        except ValueError as exc:
            return {"ok": False, "field": "ai_custom_base_url", "error": str(exc)}

    provider_keys = dict(raw_settings.get("ai_provider_keys") or {})
    if candidate_key:
        provider_keys[eff_provider] = candidate_key
    elif eff_provider == "custom" and candidate_url != saved_custom_url:
        # Do not forward a previously saved key to a different unpersisted URL
        provider_keys["custom"] = ""

    eff_settings = {
        **raw_settings,
        "ai_provider": eff_provider,
        "ai_custom_base_url": candidate_url,
        "ai_provider_keys": provider_keys,
        "ai_custom_api_key": provider_keys.get(eff_provider, ""),
    }
    cfg = resolve_ai_provider_config(eff_settings)
    return await verify_ai_provider_connection(
        provider=eff_provider,
        base_url=cfg["base_url"],
        api_key=cfg["api_key"],
        model_id=candidate_model,
    )


@router.post("/plugins/{plugin_id}/test")
async def test_plugin_notification_endpoint(plugin_id: str) -> Dict[str, Any]:
    plugin = get_plugin(plugin_id)
    if not plugin:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not found")
    return await plugin.send_test_message()


@router.post("/plugins/{plugin_id}/link-code")
async def generate_plugin_link_code_endpoint(plugin_id: str) -> Dict[str, Any]:
    plugin = get_plugin(plugin_id)
    if not plugin:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not found")
    return generate_line_link_code(ttl_minutes=10)

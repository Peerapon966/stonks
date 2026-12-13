import re
from typing import Any, Dict
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query

from app.database import (
    generate_line_link_code,
    get_public_settings,
    get_settings,
    update_settings,
)
from app.plugins.registry import get_all_plugins, get_plugin
from app.routers.auth import require_auth
from app.scheduler import VALID_WEEKLY_DAYS, get_scheduler_status, reschedule_briefing_job
from app.services.ai_advisor import fetch_openrouter_models, get_core_system_prompt
from app.services.concurrency import broadcast_event
from app.services.event_notifier import (
    SUPPORTED_EVENTS,
    dispatch_event_notification,
    get_registered_channels,
)

MODEL_ID_FORMAT_RE = re.compile(r"^[a-zA-Z0-9._-]+/[a-zA-Z0-9._:@/-]+$")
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

    # 1. AI Model validation (checked against live OpenRouter catalog when available)
    checking_models = "ai_flagship_model" in payload or "ai_news_model" in payload
    catalog_ids: set[str] = set()
    if checking_models:
        catalog = await fetch_openrouter_models(force_refresh=False)
        catalog_ids = {m["id"] for m in catalog if m.get("id")}

    if "ai_flagship_model" in payload:
        raw_m = payload["ai_flagship_model"]
        if not isinstance(raw_m, str) or not raw_m.strip():
            errors["ai_flagship_model"] = "Briefing & Chat model ID is required."
        else:
            m_id = raw_m.strip()
            if len(m_id) > 200 or not MODEL_ID_FORMAT_RE.match(m_id):
                errors["ai_flagship_model"] = (
                    "Invalid model ID format (expected 'provider/model-name', e.g. 'anthropic/claude-opus-4.6')."
                )
            elif catalog_ids and m_id not in catalog_ids:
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
                if len(nm_id) > 200 or not MODEL_ID_FORMAT_RE.match(nm_id):
                    errors["ai_news_model"] = (
                        "Invalid model ID format (expected 'provider/model-name', or leave blank to reuse Briefing model)."
                    )
                elif catalog_ids and nm_id not in catalog_ids:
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
        await dispatch_event_notification(
            event_id="settings_updated",
            title="Settings / Schedule Updated",
            details=(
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


@router.get("/models")
async def get_openrouter_models_endpoint(
    force_refresh: bool = Query(
        False, description="Force refresh live OpenRouter model catalog"
    ),
) -> Dict[str, Any]:
    models = await fetch_openrouter_models(force_refresh=force_refresh)
    return {
        "count": len(models),
        "models": models,
    }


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


# Legacy aliases
@router.post("/line/test")
async def test_line_notification_endpoint() -> Dict[str, Any]:
    return await test_plugin_notification_endpoint("line")


@router.post("/line/link-code")
async def generate_line_link_code_endpoint() -> Dict[str, Any]:
    return await generate_plugin_link_code_endpoint("line")

import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.database import (
    clamp_offset_minutes,
    get_session_by_id,
    get_session_id_by_trading_date,
    get_settings,
    is_session_chat_ready,
    normalize_market_schedules,
    purge_expired_tokens,
    purge_old_sessions,
    sync_admin_password_from_env,
)
from app.services.ai_cfo import run_money_plan_cfo_review
from app.services.concurrency import BriefingInProgressError, CfoReviewInProgressError
from app.services.market_calendar import (
    get_nyse_holiday_name,
    get_us_market_status,
    is_nyse_trading_day,
)
from app.services.pipeline import get_current_us_trading_date, run_daily_briefing_pipeline

logger = logging.getLogger(__name__)

UTC_TZ = ZoneInfo("UTC")
NY_TZ = ZoneInfo("America/New_York")
BKK_TZ = ZoneInfo("Asia/Bangkok")

WEEKLY_DIGEST_JOB_ID = "weekly_money_plan_digest"
WEEKLY_DIGEST_RETRY_JOB_ID = "retry_weekly_money_plan_digest"
RETRY_DELAYS_MINUTES = (2, 5, 10, 15)
MAX_BRIEFING_RETRIES = 24
MAX_WEEKLY_DIGEST_RETRIES = 48
VALID_WEEKLY_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WEEKLY_DAY_LABELS: Dict[str, str] = {
    "mon": "Monday",
    "tue": "Tuesday",
    "wed": "Wednesday",
    "thu": "Thursday",
    "fri": "Friday",
    "sat": "Saturday",
    "sun": "Sunday",
}

# Extensible Market Registry — add future exchanges (e.g. TH/SET, JP/TSE) here
MARKETS: Dict[str, Dict[str, Any]] = {
    "US": {
        "id": "US",
        "name": "US Market (NYSE / NASDAQ)",
        "timezone": "America/New_York",
        "open_hour": 9,
        "open_minute": 30,
        "trading_days": "mon-fri",
        "prev_trading_days": "mon-thu,sun",
    }
}

scheduler = AsyncIOScheduler(timezone=UTC_TZ)


def _job_id_for_market(market_id: str) -> str:
    return f"daily_premarket_briefing_{market_id.upper()}"


def _retry_job_id_for_market(market_id: str) -> str:
    return f"retry_daily_briefing_{market_id.upper()}"


def _retry_delay_minutes(attempt: int) -> int:
    idx = max(0, min(attempt - 1, len(RETRY_DELAYS_MINUTES) - 1))
    return RETRY_DELAYS_MINUTES[idx]


def cancel_briefing_retry(market_id: str = "US") -> None:
    job_id = _retry_job_id_for_market(market_id)
    if scheduler.get_job(job_id):
        try:
            scheduler.remove_job(job_id)
        except Exception:
            pass


def cancel_weekly_digest_retry() -> None:
    if scheduler.get_job(WEEKLY_DIGEST_RETRY_JOB_ID):
        try:
            scheduler.remove_job(WEEKLY_DIGEST_RETRY_JOB_ID)
        except Exception:
            pass


async def _retry_briefing_task(
    market_id: str,
    trading_date: str,
    send_notification: bool,
    attempt: int,
) -> None:
    if attempt > MAX_BRIEFING_RETRIES:
        logger.warning(
            "Stopped retrying daily briefing for %s (%s) after %d attempts.",
            market_id,
            trading_date,
            MAX_BRIEFING_RETRIES,
        )
        return
    if get_current_us_trading_date() != trading_date:
        logger.info(
            "Cancelling stale briefing retry for %s: trading date rolled over past %s.",
            market_id,
            trading_date,
        )
        return

    existing_sid = get_session_id_by_trading_date(trading_date)
    if existing_sid is not None and is_session_chat_ready(get_session_by_id(existing_sid)):
        logger.info("Briefing for %s already succeeded — cancelling retry.", trading_date)
        return

    logger.info(
        "Retrying daily AI briefing (market=%s, date=%s, attempt=%d)...",
        market_id,
        trading_date,
        attempt,
    )
    try:
        res = await run_daily_briefing_pipeline(
            send_notification=send_notification,
            skip_if_holiday=False,
            refresh_news=False,
            reset_chat=True,
            source="retry",
        )
        if res.get("ai_failed"):
            schedule_briefing_retry(
                market_id=market_id,
                trading_date=trading_date,
                send_notification=send_notification,
                attempt=attempt + 1,
            )
    except BriefingInProgressError:
        schedule_briefing_retry(
            market_id=market_id,
            trading_date=trading_date,
            send_notification=send_notification,
            attempt=attempt + 1,
        )
    except Exception as exc:
        logger.error("Briefing retry attempt %d failed unexpectedly: %s", attempt, exc)
        schedule_briefing_retry(
            market_id=market_id,
            trading_date=trading_date,
            send_notification=send_notification,
            attempt=attempt + 1,
        )


def schedule_briefing_retry(
    market_id: str = "US",
    trading_date: Optional[str] = None,
    send_notification: bool = True,
    attempt: int = 1,
) -> Optional[datetime]:
    """Queue a one-shot background retry until the daily AI briefing succeeds."""
    if not scheduler.running or attempt > MAX_BRIEFING_RETRIES:
        return None
    tdate = trading_date or get_current_us_trading_date()
    delay_mins = _retry_delay_minutes(attempt)
    run_at = datetime.now(UTC_TZ) + timedelta(minutes=delay_mins)
    job_id = _retry_job_id_for_market(market_id)
    scheduler.add_job(
        _retry_briefing_task,
        trigger=DateTrigger(run_date=run_at, timezone=UTC_TZ),
        id=job_id,
        kwargs={
            "market_id": market_id,
            "trading_date": tdate,
            "send_notification": send_notification,
            "attempt": attempt,
        },
        replace_existing=True,
    )
    logger.warning(
        "Scheduled daily briefing retry #%d for %s (%s) in %d min (%s).",
        attempt,
        market_id,
        tdate,
        delay_mins,
        run_at.isoformat(),
    )
    return run_at


async def _retry_weekly_digest_task(attempt: int) -> None:
    if attempt > MAX_WEEKLY_DIGEST_RETRIES:
        logger.warning(
            "Stopped retrying weekly Money Plan digest after %d attempts.",
            MAX_WEEKLY_DIGEST_RETRIES,
        )
        return
    cfg = _resolve_weekly_digest_config(get_settings())
    if not cfg["enabled"]:
        return

    logger.info("Retrying scheduled weekly Money Plan digest (attempt=%d)...", attempt)
    try:
        res = await run_money_plan_cfo_review(digest_type="weekly", send_line=True)
        if res.get("ai_failed"):
            schedule_weekly_digest_retry(attempt=attempt + 1)
    except CfoReviewInProgressError:
        schedule_weekly_digest_retry(attempt=attempt + 1)
    except Exception as exc:
        logger.error("Weekly Money Plan digest retry attempt %d failed: %s", attempt, exc)
        schedule_weekly_digest_retry(attempt=attempt + 1)


def schedule_weekly_digest_retry(attempt: int = 1) -> Optional[datetime]:
    """Queue a one-shot background retry until the weekly Money Plan pulse succeeds."""
    if not scheduler.running or attempt > MAX_WEEKLY_DIGEST_RETRIES:
        return None
    delay_mins = _retry_delay_minutes(attempt)
    run_at = datetime.now(UTC_TZ) + timedelta(minutes=delay_mins)
    scheduler.add_job(
        _retry_weekly_digest_task,
        trigger=DateTrigger(run_date=run_at, timezone=UTC_TZ),
        id=WEEKLY_DIGEST_RETRY_JOB_ID,
        kwargs={"attempt": attempt},
        replace_existing=True,
    )
    logger.warning(
        "Scheduled weekly Money Plan digest retry #%d in %d min (%s).",
        attempt,
        delay_mins,
        run_at.isoformat(),
    )
    return run_at


def compute_market_cron_spec(market_id: str, offset_minutes: int) -> Dict[str, Any]:
    """
    Calculate the exact CronTrigger schedule for `offset_minutes` (0 to 1435, step 5m)
    before a market's local opening time, accurately wrapping across midnight to the
    previous day (`sun-thu`) whenever `offset_minutes` exceeds the open hour/minute.
    """
    mkt = MARKETS[market_id]
    snapped = clamp_offset_minutes(offset_minutes, default=30)
    open_total_mins = int(mkt["open_hour"]) * 60 + int(mkt["open_minute"])
    diff = open_total_mins - snapped

    if diff >= 0:
        wraps_previous_day = False
        day_of_week = mkt["trading_days"]
        trigger_total_mins = diff
        days_label = "Mon–Fri"
    else:
        wraps_previous_day = True
        day_of_week = mkt["prev_trading_days"]
        trigger_total_mins = diff + 1440
        days_label = "Sun–Thu (prev day)"

    hour = trigger_total_mins // 60
    minute = trigger_total_mins % 60

    return {
        "market_id": market_id,
        "offset_minutes": snapped,
        "hour": hour,
        "minute": minute,
        "day_of_week": day_of_week,
        "wraps_previous_day": wraps_previous_day,
        "days_label": days_label,
        "trigger_market_time": f"{hour:02d}:{minute:02d} {mkt['timezone']} ({days_label})",
    }


async def _scheduled_briefing_task(market_id: str = "US"):
    settings = get_settings()
    schedules = normalize_market_schedules(settings.get("market_schedules"))
    mkt_cfg = schedules.get(market_id) or {"enabled": True, "offset_minutes": 30}
    if not mkt_cfg.get("enabled", True):
        logger.info("Scheduled briefing for %s skipped because enabled is False.", market_id)
        return

    if market_id == "US":
        spec = compute_market_cron_spec(market_id, mkt_cfg["offset_minutes"])
        ny_now = datetime.now(NY_TZ)
        target_trading_date = (
            (ny_now + timedelta(days=1)).date()
            if spec["wraps_previous_day"]
            else ny_now.date()
        )
        holiday_name = get_nyse_holiday_name(target_trading_date)
        if holiday_name:
            logger.info(
                "Scheduled US briefing skipped: %s is an NYSE holiday (%s).",
                target_trading_date,
                holiday_name,
            )
            return

    logger.info("Executing scheduled pre-market Stonks news refresh + briefing for market=%s...", market_id)
    try:
        res = await run_daily_briefing_pipeline(
            send_notification=True,
            skip_if_holiday=False,
            refresh_news=True,
            reset_chat=True,
            source="cron",
        )
        if res.get("ai_failed"):
            schedule_briefing_retry(
                market_id=market_id,
                trading_date=res.get("current_trading_date"),
                send_notification=True,
                attempt=1,
            )
    except BriefingInProgressError:
        logger.warning(
            "Scheduled briefing deferred for market=%s: another briefing is already running.",
            market_id,
        )
        schedule_briefing_retry(market_id=market_id, send_notification=True, attempt=1)
    except Exception as exc:
        logger.error("Scheduled briefing for %s raised error (%s) — scheduling retry.", market_id, exc)
        schedule_briefing_retry(market_id=market_id, send_notification=True, attempt=1)


def _resolve_weekly_digest_config(settings: Dict[str, Any]) -> Dict[str, Any]:
    enabled = bool(settings.get("money_plan_weekly_digest_enabled", True))
    raw_day = str(settings.get("money_plan_weekly_day") or "sun").strip().lower()
    day = raw_day if raw_day in VALID_WEEKLY_DAYS else "sun"
    try:
        hour = max(0, min(23, int(settings.get("money_plan_weekly_hour", 19))))
    except Exception:
        hour = 19
    try:
        minute = max(0, min(59, int(settings.get("money_plan_weekly_minute", 0))))
    except Exception:
        minute = 0
    tz_name = str(settings.get("money_plan_timezone") or "Asia/Bangkok").strip() or "Asia/Bangkok"
    try:
        ZoneInfo(tz_name)
    except Exception:
        tz_name = "Asia/Bangkok"
    return {
        "enabled": enabled,
        "day": day,
        "hour": hour,
        "minute": minute,
        "timezone": tz_name,
    }


async def _scheduled_weekly_digest_task() -> None:
    settings = get_settings()
    cfg = _resolve_weekly_digest_config(settings)
    if not cfg["enabled"]:
        logger.info("Scheduled weekly Money Plan digest skipped because enabled is False.")
        return
    logger.info("Executing scheduled calm weekly Money Plan digest...")
    try:
        res = await run_money_plan_cfo_review(digest_type="weekly", send_line=True)
        if res.get("ai_failed"):
            schedule_weekly_digest_retry(attempt=1)
    except CfoReviewInProgressError:
        logger.warning("Scheduled weekly Money Plan digest deferred: CFO review already running.")
        schedule_weekly_digest_retry(attempt=1)
    except Exception as exc:
        logger.error("Scheduled weekly Money Plan digest failed (%s) — scheduling retry.", exc)
        schedule_weekly_digest_retry(attempt=1)


def reschedule_briefing_job() -> Dict[str, Any]:
    settings = get_settings()
    schedules = normalize_market_schedules(settings.get("market_schedules"))

    for market_id, mkt in MARKETS.items():
        cfg = schedules.get(market_id) or {"enabled": True, "offset_minutes": 30}
        spec = compute_market_cron_spec(market_id, cfg["offset_minutes"])
        mkt_tz = ZoneInfo(mkt["timezone"])
        trigger = CronTrigger(
            day_of_week=spec["day_of_week"],
            hour=spec["hour"],
            minute=spec["minute"],
            timezone=mkt_tz,
        )
        job_id = _job_id_for_market(market_id)
        if scheduler.get_job(job_id):
            scheduler.reschedule_job(job_id, trigger=trigger)
        else:
            scheduler.add_job(
                _scheduled_briefing_task,
                trigger=trigger,
                id=job_id,
                kwargs={"market_id": market_id},
                replace_existing=True,
            )

    # Weekly Calm Money Plan Digest (default Sunday 19:00 Asia/Bangkok)
    mp_cfg = _resolve_weekly_digest_config(settings)
    mp_tz = ZoneInfo(mp_cfg["timezone"])
    mp_trigger = CronTrigger(
        day_of_week=mp_cfg["day"],
        hour=mp_cfg["hour"],
        minute=mp_cfg["minute"],
        timezone=mp_tz,
    )
    if scheduler.get_job(WEEKLY_DIGEST_JOB_ID):
        scheduler.reschedule_job(WEEKLY_DIGEST_JOB_ID, trigger=mp_trigger)
    else:
        scheduler.add_job(
            _scheduled_weekly_digest_task,
            trigger=mp_trigger,
            id=WEEKLY_DIGEST_JOB_ID,
            replace_existing=True,
        )

    # Ensure daily 7-day cleanup job exists
    if not scheduler.get_job("daily_7d_purge"):
        scheduler.add_job(
            lambda: (purge_old_sessions(days=7), purge_expired_tokens()),
            trigger=CronTrigger(hour=0, minute=5, timezone=NY_TZ),
            id="daily_7d_purge",
            replace_existing=True,
        )

    # 60-second live .env password rotation watcher & expired token cleanup
    if not scheduler.get_job("auth_token_maintenance"):
        scheduler.add_job(
            lambda: (sync_admin_password_from_env(), purge_expired_tokens()),
            trigger=IntervalTrigger(seconds=60, timezone=UTC_TZ),
            id="auth_token_maintenance",
            replace_existing=True,
        )

    return get_scheduler_status()


def start_scheduler() -> None:
    if not scheduler.running:
        scheduler.start()
    reschedule_briefing_job()


def stop_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)


def get_scheduler_status() -> Dict[str, Any]:
    settings = get_settings()
    schedules = normalize_market_schedules(settings.get("market_schedules"))
    user_tz_name = (settings.get("user_timezone") or "UTC").strip() or "UTC"
    try:
        user_tz = ZoneInfo(user_tz_name)
    except Exception:
        user_tz_name = "UTC"
        user_tz = UTC_TZ

    market_statuses: List[Dict[str, Any]] = []

    for market_id, mkt in MARKETS.items():
        cfg = schedules.get(market_id) or {"enabled": True, "offset_minutes": 30}
        spec = compute_market_cron_spec(market_id, cfg["offset_minutes"])
        mkt_tz = ZoneInfo(mkt["timezone"])
        now_mkt = datetime.now(mkt_tz)

        # Compute next open trading day in market timezone (skipping weekends & NYSE holidays)
        open_trigger = CronTrigger(
            day_of_week=mkt["trading_days"],
            hour=mkt["open_hour"],
            minute=mkt["open_minute"],
            timezone=mkt_tz,
        )
        next_open_dt = open_trigger.get_next_fire_time(None, now_mkt)
        if market_id == "US" and next_open_dt is not None:
            while not is_nyse_trading_day(next_open_dt.date()):
                next_open_dt = open_trigger.get_next_fire_time(
                    next_open_dt, next_open_dt + timedelta(seconds=1)
                )
                if next_open_dt is None:
                    break

        # Compute next briefing trigger in UTC (aligned with next non-holiday trading session)
        run_trigger = CronTrigger(
            day_of_week=spec["day_of_week"],
            hour=spec["hour"],
            minute=spec["minute"],
            timezone=mkt_tz,
        )
        next_run: Optional[datetime] = run_trigger.get_next_fire_time(None, now_mkt)
        if market_id == "US" and next_run is not None:
            for _ in range(15):
                target_td = (
                    (next_run + timedelta(days=1)).date()
                    if spec["wraps_previous_day"]
                    else next_run.date()
                )
                if is_nyse_trading_day(target_td):
                    break
                next_run = run_trigger.get_next_fire_time(
                    next_run, next_run + timedelta(seconds=1)
                )
                if next_run is None:
                    break

        market_statuses.append(
            {
                "id": market_id,
                "name": mkt["name"],
                "market_timezone": mkt["timezone"],
                "open_time_local": f"{mkt['open_hour']:02d}:{mkt['open_minute']:02d}",
                "enabled": bool(cfg["enabled"]),
                "offset_minutes": spec["offset_minutes"],
                "wraps_previous_day": spec["wraps_previous_day"],
                "day_of_week": spec["day_of_week"],
                "trigger_market_time": spec["trigger_market_time"],
                "next_market_open_iso": (
                    next_open_dt.astimezone(UTC_TZ).isoformat() if next_open_dt else None
                ),
                "next_market_open_localized": (
                    f"{next_open_dt.astimezone(user_tz).strftime('%Y-%m-%d %H:%M')} ({user_tz_name})"
                    if next_open_dt
                    else None
                ),
                "next_run_iso": (
                    next_run.astimezone(UTC_TZ).isoformat() if next_run else None
                ),
                "next_run_localized": (
                    f"{next_run.astimezone(user_tz).strftime('%Y-%m-%d %H:%M')} ({user_tz_name})"
                    if next_run
                    else None
                ),
                "next_run_market_tz": (
                    next_run.astimezone(mkt_tz).strftime("%Y-%m-%d %H:%M %Z")
                    if next_run
                    else None
                ),
            }
        )

    mp_cfg = _resolve_weekly_digest_config(settings)
    mp_tz = ZoneInfo(mp_cfg["timezone"])
    mp_trigger = CronTrigger(
        day_of_week=mp_cfg["day"],
        hour=mp_cfg["hour"],
        minute=mp_cfg["minute"],
        timezone=mp_tz,
    )
    next_mp_dt = mp_trigger.get_next_fire_time(None, datetime.now(mp_tz))
    day_label = WEEKLY_DAY_LABELS.get(mp_cfg["day"], "Sunday")

    primary = market_statuses[0]
    return {
        "enabled": primary["enabled"],
        "minutes_before_open": primary["offset_minutes"],
        "user_timezone": user_tz_name,
        "ny_cron_time": primary["trigger_market_time"],
        "next_run_ny": primary["next_run_market_tz"],
        "next_run_localized": primary["next_run_localized"],
        "next_run_iso": primary["next_run_iso"],
        "market_status": get_us_market_status(),
        "markets": market_statuses,
        "money_plan_digest": {
            "enabled": mp_cfg["enabled"],
            "day_of_week": mp_cfg["day"],
            "day_label": day_label,
            "hour": mp_cfg["hour"],
            "minute": mp_cfg["minute"],
            "timezone": mp_cfg["timezone"],
            "schedule_label": f"{day_label} {mp_cfg['hour']:02d}:{mp_cfg['minute']:02d} ({mp_cfg['timezone']})",
            "next_run_iso": next_mp_dt.astimezone(UTC_TZ).isoformat() if next_mp_dt else None,
            "next_run_localized": (
                f"{next_mp_dt.astimezone(user_tz).strftime('%Y-%m-%d %H:%M')} ({user_tz_name})"
                if next_mp_dt
                else None
            ),
            "next_run_digest_tz": (
                f"{next_mp_dt.astimezone(mp_tz).strftime('%Y-%m-%d %H:%M')} ({mp_cfg['timezone']})"
                if next_mp_dt
                else None
            ),
        },
    }

"""Lightweight stdlib asyncio scheduler (replaces APScheduler: zero extra dep, zero sync-lambda stalls)."""

import asyncio
from datetime import datetime, timedelta, timezone
import logging
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set
from zoneinfo import ZoneInfo

from app.database import (
    clamp_offset_minutes,
    get_settings,
    normalize_market_schedules,
    purge_expired_tokens,
    purge_old_sessions,
    sync_admin_password_from_env,
)
from app.services.ai_cfo import run_money_plan_cfo_review
from app.services.concurrency import BriefingInProgressError, CfoReviewInProgressError
from app.services.market_calendar import get_nyse_holiday_name, get_us_market_status, is_nyse_trading_day
from app.services.pipeline import run_daily_briefing_pipeline

logger = logging.getLogger(__name__)

NY_TZ = ZoneInfo("America/New_York")
UTC_TZ = timezone.utc

VALID_WEEKLY_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_WEEKDAY_IDX = {d: i for i, d in enumerate(VALID_WEEKLY_DAYS)}
WEEKLY_DAY_LABELS: Dict[str, str] = {
    "mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday",
    "fri": "Friday", "sat": "Saturday", "sun": "Sunday",
}
_MON_FRI = {0, 1, 2, 3, 4}
_SUN_THU = {6, 0, 1, 2, 3}

MARKETS: Dict[str, Dict[str, Any]] = {
    "US": {
        "id": "US",
        "name": "US Stock Market (NYSE / NASDAQ)",
        "timezone": "America/New_York",
        "open_hour": 9,
        "open_minute": 30,
        "trading_days": "mon-fri",
        "prev_trading_days": "mon-thu,sun",
    }
}

RETRY_DELAYS_MINUTES = (5, 10, 15, 30, 30, 60)
MAX_RETRY_ATTEMPTS = 12

_RUNNING = False
_MAIN_TASKS: Dict[str, asyncio.Task[Any]] = {}
_RETRY_TASKS: Dict[str, asyncio.Task[Any]] = {}
_RESCHEDULE_EVENT: Optional[asyncio.Event] = None


def _next_fire_dt(
    now_local: datetime, weekdays: Set[int], hour: int, minute: int
) -> datetime:
    """Compute the next local datetime matching `weekdays` at `(hour, minute)` strictly after `now_local`."""
    base = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    for delta_days in range(0, 8):
        cand = base + timedelta(days=delta_days)
        if cand.weekday() in weekdays and cand > now_local:
            return cand
    return base + timedelta(days=7)


def compute_market_cron_spec(market_id: str, offset_minutes: Any) -> Dict[str, Any]:
    mkt = MARKETS[market_id]
    snapped = clamp_offset_minutes(offset_minutes, default=30)
    diff = int(mkt["open_hour"]) * 60 + int(mkt["open_minute"]) - snapped
    if diff >= 0:
        wraps_prev, dow, total_mins, days_label = False, mkt["trading_days"], diff, "Mon–Fri"
    else:
        wraps_prev, dow, total_mins, days_label = True, mkt["prev_trading_days"], diff + 1440, "Sun–Thu (prev day)"
    hour, minute = total_mins // 60, total_mins % 60
    return {
        "market_id": market_id,
        "offset_minutes": snapped,
        "hour": hour,
        "minute": minute,
        "day_of_week": dow,
        "wraps_previous_day": wraps_prev,
        "days_label": days_label,
        "trigger_market_time": f"{hour:02d}:{minute:02d} {mkt['timezone']} ({days_label})",
    }


def _resolve_weekly_digest_config(settings: Dict[str, Any]) -> Dict[str, Any]:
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
        "enabled": bool(settings.get("money_plan_weekly_digest_enabled", True)),
        "day": day,
        "hour": hour,
        "minute": minute,
        "timezone": tz_name,
    }


def _cancel_retry(key: str) -> None:
    task = _RETRY_TASKS.pop(key, None)
    if task is not None and not task.done():
        task.cancel()


def _schedule_retry(key: str, attempt: int, coro_fn: Callable[[], Awaitable[None]]) -> None:
    if attempt > MAX_RETRY_ATTEMPTS:
        logger.error("Scheduler retry %s exhausted %d attempts.", key, MAX_RETRY_ATTEMPTS)
        return
    _cancel_retry(key)
    delay_min = RETRY_DELAYS_MINUTES[min(attempt - 1, len(RETRY_DELAYS_MINUTES) - 1)]
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return

    async def _runner() -> None:
        try:
            await asyncio.sleep(delay_min * 60.0)
            await coro_fn()
        except asyncio.CancelledError:
            pass
        finally:
            if _RETRY_TASKS.get(key) is asyncio.current_task():
                _RETRY_TASKS.pop(key, None)

    _RETRY_TASKS[key] = loop.create_task(_runner())


def cancel_briefing_retry(market_id: str = "US") -> None:
    _cancel_retry(f"briefing_{market_id}")


def schedule_briefing_retry(
    market_id: str = "US",
    trading_date: Optional[str] = None,
    send_notification: bool = True,
    attempt: int = 1,
) -> None:
    async def _do_retry() -> None:
        if trading_date and datetime.now(NY_TZ).strftime("%Y-%m-%d") != trading_date:
            return
        try:
            res = await run_daily_briefing_pipeline(
                send_notification=send_notification,
                skip_if_holiday=False,
                refresh_news=False,
                reset_chat=True,
                source="retry",
            )
            if res.get("ai_failed"):
                schedule_briefing_retry(market_id, trading_date, send_notification, attempt + 1)
        except (BriefingInProgressError, Exception) as exc:
            logger.warning("Briefing retry #%d failed (%s); rescheduling.", attempt, exc)
            schedule_briefing_retry(market_id, trading_date, send_notification, attempt + 1)

    _schedule_retry(f"briefing_{market_id}", attempt, _do_retry)


def cancel_weekly_digest_retry() -> None:
    _cancel_retry("weekly_digest")


def schedule_weekly_digest_retry(attempt: int = 1) -> None:
    async def _do_retry() -> None:
        try:
            res = await run_money_plan_cfo_review(digest_type="weekly", send_line=True)
            if res.get("ai_failed"):
                schedule_weekly_digest_retry(attempt + 1)
        except (CfoReviewInProgressError, Exception) as exc:
            logger.warning("Weekly digest retry #%d failed (%s); rescheduling.", attempt, exc)
            schedule_weekly_digest_retry(attempt + 1)

    _schedule_retry("weekly_digest", attempt, _do_retry)


async def _scheduled_briefing_task(market_id: str = "US") -> None:
    settings = get_settings()
    mkt_cfg = normalize_market_schedules(settings.get("market_schedules")).get(market_id) or {
        "enabled": True, "offset_minutes": 30
    }
    if not mkt_cfg.get("enabled", True):
        return
    if market_id == "US":
        spec = compute_market_cron_spec(market_id, mkt_cfg["offset_minutes"])
        ny_now = datetime.now(NY_TZ)
        target_td = (ny_now + timedelta(days=1)).date() if spec["wraps_previous_day"] else ny_now.date()
        if get_nyse_holiday_name(target_td):
            return
    try:
        res = await run_daily_briefing_pipeline(
            send_notification=True, skip_if_holiday=False, refresh_news=True, reset_chat=True, source="cron"
        )
        if res.get("ai_failed"):
            schedule_briefing_retry(market_id, res.get("current_trading_date"), True, attempt=1)
    except (BriefingInProgressError, Exception) as exc:
        logger.warning("Scheduled briefing for %s deferred/failed (%s).", market_id, exc)
        schedule_briefing_retry(market_id, send_notification=True, attempt=1)


async def _scheduled_weekly_digest_task() -> None:
    cfg = _resolve_weekly_digest_config(get_settings())
    if not cfg["enabled"]:
        return
    try:
        res = await run_money_plan_cfo_review(digest_type="weekly", send_line=True)
        if res.get("ai_failed"):
            schedule_weekly_digest_retry(attempt=1)
    except (CfoReviewInProgressError, Exception) as exc:
        logger.warning("Scheduled weekly digest failed (%s).", exc)
        schedule_weekly_digest_retry(attempt=1)


async def _sleep_or_reschedule(seconds: float) -> bool:
    """Sleep for `seconds`, returning True immediately if a reschedule signal arrives."""
    ev = _RESCHEDULE_EVENT
    if ev is None:
        await asyncio.sleep(max(1.0, seconds))
        return False
    try:
        await asyncio.wait_for(ev.wait(), timeout=max(1.0, seconds))
        return True
    except asyncio.TimeoutError:
        return False


async def _briefing_loop() -> None:
    while _RUNNING:
        settings = get_settings()
        cfg = normalize_market_schedules(settings.get("market_schedules")).get("US") or {"enabled": True, "offset_minutes": 30}
        spec = compute_market_cron_spec("US", cfg["offset_minutes"])
        now_ny = datetime.now(NY_TZ)
        days = _SUN_THU if spec["wraps_previous_day"] else _MON_FRI
        nxt = _next_fire_dt(now_ny, days, spec["hour"], spec["minute"])
        wait_sec = (nxt - now_ny).total_seconds()
        if await _sleep_or_reschedule(wait_sec):
            continue
        await _scheduled_briefing_task("US")


async def _weekly_digest_loop() -> None:
    while _RUNNING:
        cfg = _resolve_weekly_digest_config(get_settings())
        tz = ZoneInfo(cfg["timezone"])
        now_loc = datetime.now(tz)
        nxt = _next_fire_dt(now_loc, {_WEEKDAY_IDX[cfg["day"]]}, cfg["hour"], cfg["minute"])
        if await _sleep_or_reschedule((nxt - now_loc).total_seconds()):
            continue
        await _scheduled_weekly_digest_task()


async def _maintenance_loop() -> None:
    last_purge_day = ""
    while _RUNNING:
        await asyncio.sleep(300.0)  # Every 5 minutes (off-loop via to_thread)
        await asyncio.to_thread(sync_admin_password_from_env)
        await asyncio.to_thread(purge_expired_tokens)
        ny_day = datetime.now(NY_TZ).strftime("%Y-%m-%d")
        if ny_day != last_purge_day:
            await asyncio.to_thread(purge_old_sessions, 7)
            last_purge_day = ny_day


def reschedule_briefing_job() -> Dict[str, Any]:
    if _RESCHEDULE_EVENT is not None:
        _RESCHEDULE_EVENT.set()
        _RESCHEDULE_EVENT.clear()
    return get_scheduler_status()


def start_scheduler() -> None:
    global _RUNNING, _RESCHEDULE_EVENT
    if _RUNNING:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    _RUNNING = True
    _RESCHEDULE_EVENT = asyncio.Event()
    _MAIN_TASKS["briefing"] = loop.create_task(_briefing_loop())
    _MAIN_TASKS["weekly"] = loop.create_task(_weekly_digest_loop())
    _MAIN_TASKS["maintenance"] = loop.create_task(_maintenance_loop())


def stop_scheduler() -> None:
    global _RUNNING, _RESCHEDULE_EVENT
    _RUNNING = False
    for d in (_MAIN_TASKS, _RETRY_TASKS):
        for t in list(d.values()):
            if not t.done():
                t.cancel()
        d.clear()
    _RESCHEDULE_EVENT = None


def get_scheduler_status() -> Dict[str, Any]:
    settings = get_settings()
    schedules = normalize_market_schedules(settings.get("market_schedules"))
    user_tz_name = (settings.get("user_timezone") or "UTC").strip() or "UTC"
    try:
        user_tz = ZoneInfo(user_tz_name)
    except Exception:
        user_tz_name, user_tz = "UTC", UTC_TZ

    market_statuses: List[Dict[str, Any]] = []
    for market_id, mkt in MARKETS.items():
        cfg = schedules.get(market_id) or {"enabled": True, "offset_minutes": 30}
        spec = compute_market_cron_spec(market_id, cfg["offset_minutes"])
        mkt_tz = ZoneInfo(mkt["timezone"])
        now_mkt = datetime.now(mkt_tz)

        next_open = _next_fire_dt(now_mkt, _MON_FRI, mkt["open_hour"], mkt["open_minute"])
        if market_id == "US":
            for _ in range(15):
                if is_nyse_trading_day(next_open.date()):
                    break
                next_open = _next_fire_dt(next_open, _MON_FRI, mkt["open_hour"], mkt["open_minute"])

        run_days = _SUN_THU if spec["wraps_previous_day"] else _MON_FRI
        next_run = _next_fire_dt(now_mkt, run_days, spec["hour"], spec["minute"])
        if market_id == "US":
            for _ in range(15):
                target_td = (next_run + timedelta(days=1)).date() if spec["wraps_previous_day"] else next_run.date()
                if is_nyse_trading_day(target_td):
                    break
                next_run = _next_fire_dt(next_run, run_days, spec["hour"], spec["minute"])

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
                "next_market_open_iso": next_open.astimezone(UTC_TZ).isoformat(),
                "next_market_open_localized": f"{next_open.astimezone(user_tz).strftime('%Y-%m-%d %H:%M')} ({user_tz_name})",
                "next_run_iso": next_run.astimezone(UTC_TZ).isoformat(),
                "next_run_localized": f"{next_run.astimezone(user_tz).strftime('%Y-%m-%d %H:%M')} ({user_tz_name})",
                "next_run_market_tz": next_run.astimezone(mkt_tz).strftime("%Y-%m-%d %H:%M %Z"),
            }
        )

    mp_cfg = _resolve_weekly_digest_config(settings)
    mp_tz = ZoneInfo(mp_cfg["timezone"])
    next_mp_dt = _next_fire_dt(datetime.now(mp_tz), {_WEEKDAY_IDX[mp_cfg["day"]]}, mp_cfg["hour"], mp_cfg["minute"])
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
            "next_run_iso": next_mp_dt.astimezone(UTC_TZ).isoformat(),
            "next_run_localized": f"{next_mp_dt.astimezone(user_tz).strftime('%Y-%m-%d %H:%M')} ({user_tz_name})",
            "next_run_digest_tz": f"{next_mp_dt.astimezone(mp_tz).strftime('%Y-%m-%d %H:%M')} ({mp_cfg['timezone']})",
        },
    }

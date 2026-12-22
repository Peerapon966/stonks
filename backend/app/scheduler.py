"""Lightweight stdlib asyncio scheduler."""

import asyncio
from datetime import datetime, timedelta, timezone
import logging
from typing import Any, Awaitable, Callable, Dict, Optional, Set
from zoneinfo import ZoneInfo

from app.database import (
    clamp_offset_minutes, get_settings, normalize_market_schedules,
    purge_expired_tokens, purge_old_sessions, sync_admin_password_from_env,
)
from app.services.ai_cfo import run_money_plan_cfo_review
from app.services.concurrency import BriefingInProgressError, CfoReviewInProgressError
from app.services.market_calendar import get_nyse_holiday_name, get_us_market_status, is_nyse_trading_day
from app.services.pipeline import run_daily_briefing_pipeline

logger = logging.getLogger(__name__)
NY_TZ, UTC_TZ = ZoneInfo("America/New_York"), timezone.utc
VALID_WEEKLY_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_WEEKDAY_IDX = {d: i for i, d in enumerate(VALID_WEEKLY_DAYS)}
WEEKLY_DAY_LABELS = {"mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday", "fri": "Friday", "sat": "Saturday", "sun": "Sunday"}
_MON_FRI, _SUN_THU = {0, 1, 2, 3, 4}, {6, 0, 1, 2, 3}
MARKETS = {"US": {"id": "US", "name": "US Stock Market (NYSE / NASDAQ)", "timezone": "America/New_York", "open_hour": 9, "open_minute": 30, "trading_days": "mon-fri", "prev_trading_days": "mon-thu,sun"}}
RETRY_DELAYS_MINUTES, MAX_RETRY_ATTEMPTS = (5, 10, 15, 30, 30, 60), 12

_RUNNING = False
_MAIN_TASKS: Dict[str, asyncio.Task[Any]] = {}
_RETRY_TASKS: Dict[str, asyncio.Task[Any]] = {}
_RESCHEDULE_EVENT: Optional[asyncio.Event] = None


def _next_fire_dt(now_local: datetime, weekdays: Set[int], hour: int, minute: int) -> datetime:
    base = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    for d in range(8):
        cand = base + timedelta(days=d)
        if cand.weekday() in weekdays and cand > now_local:
            return cand
    return base + timedelta(days=7)


def compute_market_cron_spec(market_id: str, offset_minutes: Any) -> Dict[str, Any]:
    mkt = MARKETS[market_id]
    snapped = clamp_offset_minutes(offset_minutes, default=30)
    diff = int(mkt["open_hour"]) * 60 + int(mkt["open_minute"]) - snapped
    wraps_prev = diff < 0
    total_mins = diff + 1440 if wraps_prev else diff
    dow, days_label = (mkt["prev_trading_days"], "Sun–Thu (prev day)") if wraps_prev else (mkt["trading_days"], "Mon–Fri")
    hour, minute = divmod(total_mins, 60)
    return {
        "market_id": market_id, "offset_minutes": snapped, "hour": hour, "minute": minute,
        "day_of_week": dow, "wraps_previous_day": wraps_prev, "days_label": days_label,
        "trigger_market_time": f"{hour:02d}:{minute:02d} {mkt['timezone']} ({days_label})",
    }


def _resolve_weekly_digest_config(settings: Dict[str, Any]) -> Dict[str, Any]:
    raw_day = str(settings.get("money_plan_weekly_day") or "sun").strip().lower()
    tz_name = str(settings.get("money_plan_timezone") or "Asia/Bangkok").strip() or "Asia/Bangkok"
    try: ZoneInfo(tz_name)
    except Exception: tz_name = "Asia/Bangkok"
    def _clamp(k: str, hi: int, default: int) -> int:
        try: return max(0, min(hi, int(settings.get(k, default))))
        except Exception: return default
    return {
        "enabled": bool(settings.get("money_plan_weekly_digest_enabled", True)),
        "day": raw_day if raw_day in VALID_WEEKLY_DAYS else "sun",
        "hour": _clamp("money_plan_weekly_hour", 23, 19),
        "minute": _clamp("money_plan_weekly_minute", 59, 0),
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
    try: loop = asyncio.get_running_loop()
    except RuntimeError: return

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


async def _run_with_retry(coro_fn: Callable[[], Awaitable[Dict[str, Any]]], on_retry: Callable[[Optional[Dict[str, Any]]], None], label: str) -> None:
    try:
        res = await coro_fn()
        if res.get("ai_failed"): on_retry(res)
    except (BriefingInProgressError, CfoReviewInProgressError, Exception) as exc:
        logger.warning("%s failed (%s); scheduling retry.", label, exc)
        on_retry(None)


def cancel_briefing_retry(market_id: str = "US") -> None:
    _cancel_retry(f"briefing_{market_id}")


def schedule_briefing_retry(market_id: str = "US", trading_date: Optional[str] = None, send_notification: bool = True, attempt: int = 1) -> None:
    async def _do() -> None:
        if trading_date and datetime.now(NY_TZ).strftime("%Y-%m-%d") != trading_date:
            return
        await _run_with_retry(
            lambda: run_daily_briefing_pipeline(send_notification=send_notification, skip_if_holiday=False, refresh_news=False, reset_chat=True, source="retry"),
            lambda _: schedule_briefing_retry(market_id, trading_date, send_notification, attempt + 1),
            f"Briefing retry #{attempt}",
        )
    _schedule_retry(f"briefing_{market_id}", attempt, _do)


def cancel_weekly_digest_retry() -> None:
    _cancel_retry("weekly_digest")


def schedule_weekly_digest_retry(attempt: int = 1) -> None:
    _schedule_retry(
        "weekly_digest", attempt,
        lambda: _run_with_retry(
            lambda: run_money_plan_cfo_review(digest_type="weekly", send_line=True),
            lambda _: schedule_weekly_digest_retry(attempt + 1),
            f"Weekly digest retry #{attempt}",
        ),
    )


async def _scheduled_briefing_task(market_id: str = "US") -> None:
    cfg = normalize_market_schedules(get_settings().get("market_schedules")).get(market_id) or {"enabled": True, "offset_minutes": 30}
    if not cfg.get("enabled", True):
        return
    if market_id == "US":
        spec = compute_market_cron_spec(market_id, cfg["offset_minutes"])
        ny_now = datetime.now(NY_TZ)
        if get_nyse_holiday_name((ny_now + timedelta(days=1)).date() if spec["wraps_previous_day"] else ny_now.date()):
            return
    await _run_with_retry(
        lambda: run_daily_briefing_pipeline(send_notification=True, skip_if_holiday=False, refresh_news=True, reset_chat=True, source="cron"),
        lambda res: schedule_briefing_retry(market_id, (res or {}).get("current_trading_date"), True, attempt=1),
        f"Scheduled briefing ({market_id})",
    )


async def _scheduled_weekly_digest_task() -> None:
    if not _resolve_weekly_digest_config(get_settings())["enabled"]:
        return
    await _run_with_retry(
        lambda: run_money_plan_cfo_review(digest_type="weekly", send_line=True),
        lambda _: schedule_weekly_digest_retry(attempt=1),
        "Scheduled weekly digest",
    )


async def _sleep_or_reschedule(seconds: float) -> bool:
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
        cfg = normalize_market_schedules(get_settings().get("market_schedules")).get("US") or {"enabled": True, "offset_minutes": 30}
        spec = compute_market_cron_spec("US", cfg["offset_minutes"])
        now_ny = datetime.now(NY_TZ)
        nxt = _next_fire_dt(now_ny, _SUN_THU if spec["wraps_previous_day"] else _MON_FRI, spec["hour"], spec["minute"])
        if not await _sleep_or_reschedule((nxt - now_ny).total_seconds()):
            await _scheduled_briefing_task("US")


async def _weekly_digest_loop() -> None:
    while _RUNNING:
        cfg = _resolve_weekly_digest_config(get_settings())
        now_loc = datetime.now(ZoneInfo(cfg["timezone"]))
        nxt = _next_fire_dt(now_loc, {_WEEKDAY_IDX[cfg["day"]]}, cfg["hour"], cfg["minute"])
        if not await _sleep_or_reschedule((nxt - now_loc).total_seconds()):
            await _scheduled_weekly_digest_task()


async def _maintenance_loop() -> None:
    last_purge_day = ""
    while _RUNNING:
        await asyncio.sleep(300.0)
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
    if _RUNNING: return
    try: loop = asyncio.get_running_loop()
    except RuntimeError: return
    _RUNNING, _RESCHEDULE_EVENT = True, asyncio.Event()
    _MAIN_TASKS.update(briefing=loop.create_task(_briefing_loop()), weekly=loop.create_task(_weekly_digest_loop()), maintenance=loop.create_task(_maintenance_loop()))


def stop_scheduler() -> None:
    global _RUNNING, _RESCHEDULE_EVENT
    _RUNNING, _RESCHEDULE_EVENT = False, None
    for d in (_MAIN_TASKS, _RETRY_TASKS):
        for t in list(d.values()):
            if not t.done(): t.cancel()
        d.clear()


def _next_us_trading_dt(now_mkt: datetime, days: Set[int], hour: int, minute: int, *, wraps_prev: bool = False) -> datetime:
    dt = _next_fire_dt(now_mkt, days, hour, minute)
    for _ in range(15):
        if is_nyse_trading_day((dt + timedelta(days=1)).date() if wraps_prev else dt.date()):
            return dt
        dt = _next_fire_dt(dt, days, hour, minute)
    return dt


def get_scheduler_status() -> Dict[str, Any]:
    settings = get_settings()
    schedules = normalize_market_schedules(settings.get("market_schedules"))
    user_tz_name = (settings.get("user_timezone") or "UTC").strip() or "UTC"
    try: user_tz: Any = ZoneInfo(user_tz_name)
    except Exception: user_tz_name, user_tz = "UTC", UTC_TZ

    def _loc(dt: datetime, tz: Any = user_tz, label: str = user_tz_name) -> str:
        return f"{dt.astimezone(tz).strftime('%Y-%m-%d %H:%M')} ({label})"

    mkt = MARKETS["US"]
    cfg = schedules.get("US") or {"enabled": True, "offset_minutes": 30}
    spec = compute_market_cron_spec("US", cfg["offset_minutes"])
    now_ny = datetime.now(NY_TZ)
    next_open = _next_us_trading_dt(now_ny, _MON_FRI, mkt["open_hour"], mkt["open_minute"])
    next_run = _next_us_trading_dt(now_ny, _SUN_THU if spec["wraps_previous_day"] else _MON_FRI, spec["hour"], spec["minute"], wraps_prev=spec["wraps_previous_day"])
    primary = {
        "id": "US", "name": mkt["name"], "market_timezone": mkt["timezone"],
        "open_time_local": f"{mkt['open_hour']:02d}:{mkt['open_minute']:02d}",
        "enabled": bool(cfg["enabled"]), "offset_minutes": spec["offset_minutes"],
        "wraps_previous_day": spec["wraps_previous_day"], "day_of_week": spec["day_of_week"],
        "trigger_market_time": spec["trigger_market_time"],
        "next_market_open_iso": next_open.astimezone(UTC_TZ).isoformat(), "next_market_open_localized": _loc(next_open),
        "next_run_iso": next_run.astimezone(UTC_TZ).isoformat(), "next_run_localized": _loc(next_run),
        "next_run_market_tz": next_run.astimezone(NY_TZ).strftime("%Y-%m-%d %H:%M %Z"),
    }

    mp = _resolve_weekly_digest_config(settings)
    mp_tz = ZoneInfo(mp["timezone"])
    next_mp = _next_fire_dt(datetime.now(mp_tz), {_WEEKDAY_IDX[mp["day"]]}, mp["hour"], mp["minute"])
    day_label = WEEKLY_DAY_LABELS.get(mp["day"], "Sunday")

    return {
        "enabled": primary["enabled"], "minutes_before_open": primary["offset_minutes"],
        "user_timezone": user_tz_name, "ny_cron_time": primary["trigger_market_time"],
        "next_run_ny": primary["next_run_market_tz"], "next_run_localized": primary["next_run_localized"],
        "next_run_iso": primary["next_run_iso"], "market_status": get_us_market_status(),
        "markets": [primary],
        "money_plan_digest": {
            "enabled": mp["enabled"], "day_of_week": mp["day"], "day_label": day_label,
            "hour": mp["hour"], "minute": mp["minute"], "timezone": mp["timezone"],
            "schedule_label": f"{day_label} {mp['hour']:02d}:{mp['minute']:02d} ({mp['timezone']})",
            "next_run_iso": next_mp.astimezone(UTC_TZ).isoformat(),
            "next_run_localized": _loc(next_mp), "next_run_digest_tz": _loc(next_mp, mp_tz, mp["timezone"]),
        },
    }

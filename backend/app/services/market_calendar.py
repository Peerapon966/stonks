from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

NY_TZ = ZoneInfo("America/New_York")
UTC_TZ = timezone.utc


def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> date:
    """Return the n-th occurrence (1-indexed) of weekday (Mon=0..Sun=6) in year/month."""
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + (n - 1) * 7)


def _last_weekday_of_month(year: int, month: int, weekday: int) -> date:
    """Return the last occurrence of weekday (Mon=0..Sun=6) in year/month."""
    if month == 12:
        last = date(year, 12, 31)
    else:
        last = date(year, month + 1, 1) - timedelta(days=1)
    offset = (last.weekday() - weekday) % 7
    return last - timedelta(days=offset)


def _easter_sunday(year: int) -> date:
    """Anonymous Gregorian (Meeus/Jones/Butcher) algorithm for Easter Sunday."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _observed_nyse_fixed_date(d: date, observe_saturday_on_friday: bool = True) -> Optional[date]:
    """NYSE observance rule: Sunday -> Monday; Saturday -> Friday (except Jan 1 per NYSE Rule 7.2)."""
    wd = d.weekday()
    if wd == 6:  # Sunday -> Monday
        return d + timedelta(days=1)
    if wd == 5:  # Saturday -> Friday (unless suppressed for Jan 1)
        return d - timedelta(days=1) if observe_saturday_on_friday else None
    return d


@lru_cache(maxsize=32)
def get_nyse_holidays_for_year(year: int) -> Dict[date, str]:
    """Return a dict mapping observed NYSE full-day holiday dates -> holiday name for `year`."""
    holidays: Dict[date, str] = {}

    # 1. New Year's Day (Jan 1; per NYSE Rule 7.2, if Jan 1 is Sat, prior Dec 31 is NOT closed)
    nyd = _observed_nyse_fixed_date(date(year, 1, 1), observe_saturday_on_friday=False)
    if nyd:
        holidays[nyd] = "New Year's Day"

    # 2. Martin Luther King Jr. Day (3rd Monday in January)
    holidays[_nth_weekday_of_month(year, 1, 0, 3)] = "Martin Luther King Jr. Day"

    # 3. Washington's Birthday / Presidents' Day (3rd Monday in February)
    holidays[_nth_weekday_of_month(year, 2, 0, 3)] = "Presidents' Day"

    # 4. Good Friday (Friday before Easter Sunday)
    good_friday = _easter_sunday(year) - timedelta(days=2)
    holidays[good_friday] = "Good Friday"

    # 5. Memorial Day (Last Monday in May)
    holidays[_last_weekday_of_month(year, 5, 0)] = "Memorial Day"

    # 6. Juneteenth National Independence Day (June 19)
    juneteenth = _observed_nyse_fixed_date(date(year, 6, 19))
    if juneteenth:
        holidays[juneteenth] = "Juneteenth National Independence Day"

    # 7. Independence Day (July 4)
    july4 = _observed_nyse_fixed_date(date(year, 7, 4))
    if july4:
        holidays[july4] = "Independence Day"

    # 8. Labor Day (1st Monday in September)
    holidays[_nth_weekday_of_month(year, 9, 0, 1)] = "Labor Day"

    # 9. Thanksgiving Day (4th Thursday in November)
    holidays[_nth_weekday_of_month(year, 11, 3, 4)] = "Thanksgiving Day"

    # 10. Christmas Day (December 25)
    xmas = _observed_nyse_fixed_date(date(year, 12, 25))
    if xmas:
        holidays[xmas] = "Christmas Day"

    return holidays


def get_nyse_holiday_name(target_date: date) -> Optional[str]:
    """Return the official NYSE holiday name if `target_date` is a US market holiday, else None."""
    # Check target_date's year (and adjacent year in case of Dec 31 observance)
    for yr in (target_date.year, target_date.year + 1):
        hols = get_nyse_holidays_for_year(yr)
        if target_date in hols:
            return hols[target_date]
    return None


def is_nyse_trading_day(target_date: date) -> bool:
    """Return True if NYSE/NASDAQ is open on `target_date` (weekday and not an official holiday)."""
    if target_date.weekday() >= 5:  # Saturday or Sunday
        return False
    return get_nyse_holiday_name(target_date) is None


def _next_nyse_open_dt(now_ny: datetime) -> datetime:
    """Return the next NYSE regular-session open (09:30 America/New_York) strictly after `now_ny`."""
    candidate_date = now_ny.date()
    today_open = datetime.combine(candidate_date, time(9, 30), tzinfo=NY_TZ)
    if is_nyse_trading_day(candidate_date) and now_ny < today_open:
        return today_open
    for offset in range(1, 15):
        d = candidate_date + timedelta(days=offset)
        if is_nyse_trading_day(d):
            return datetime.combine(d, time(9, 30), tzinfo=NY_TZ)
    return datetime.combine(candidate_date + timedelta(days=1), time(9, 30), tzinfo=NY_TZ)


def get_us_market_status(now_utc: Optional[datetime] = None) -> Dict[str, Any]:
    """Return real-time NYSE/NASDAQ market session state (open/pre_market/after_hours/closed)."""
    ref_utc = (now_utc or datetime.now(UTC_TZ)).astimezone(UTC_TZ)
    now_ny = ref_utc.astimezone(NY_TZ)
    today_ny = now_ny.date()
    holiday_name = get_nyse_holiday_name(today_ny)
    is_weekend = today_ny.weekday() >= 5
    minutes = now_ny.hour * 60 + now_ny.minute

    closes_at_iso: Optional[str] = None
    if is_weekend:
        state = "closed"
        label = "Closed"
        reason = "Weekend"
    elif holiday_name:
        state = "closed"
        label = "Closed"
        reason = holiday_name
    elif 9 * 60 + 30 <= minutes < 16 * 60:
        state = "open"
        label = "Open"
        reason = "Regular Session"
        close_dt = datetime.combine(today_ny, time(16, 0), tzinfo=NY_TZ)
        closes_at_iso = close_dt.astimezone(UTC_TZ).isoformat()
    elif 4 * 60 <= minutes < 9 * 60 + 30:
        state = "pre_market"
        label = "Pre-Market"
        reason = "Pre-Market"
    elif 16 * 60 <= minutes < 20 * 60:
        state = "after_hours"
        label = "After-Hours"
        reason = "After-Hours"
    else:
        state = "closed"
        label = "Closed"
        reason = "Overnight"

    next_open_dt = _next_nyse_open_dt(now_ny)

    return {
        "market": "US",
        "state": state,
        "is_open": state == "open",
        "label": label,
        "reason": reason,
        "holiday_name": holiday_name,
        "ny_date": today_ny.isoformat(),
        "ny_time": now_ny.strftime("%H:%M %Z"),
        "closes_at_iso": closes_at_iso,
        "next_open_iso": next_open_dt.astimezone(UTC_TZ).isoformat(),
    }

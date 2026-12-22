"""Timezone and market-session helpers."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Optional


def local_now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone()
    except Exception:
        return None


def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _us_eastern(dt: datetime) -> datetime:
    """Convert a UTC datetime to US Eastern, handling daylight saving without tzdata."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    utc = dt.astimezone(timezone.utc)
    y = utc.year
    dst_start_day = _nth_weekday_of_month(y, 3, 6, 2)   # second Sunday in March
    dst_end_day = _nth_weekday_of_month(y, 11, 6, 1)    # first Sunday in November
    dst_start = datetime(dst_start_day.year, dst_start_day.month, dst_start_day.day, 7, 0, tzinfo=timezone.utc)
    dst_end = datetime(dst_end_day.year, dst_end_day.month, dst_end_day.day, 6, 0, tzinfo=timezone.utc)
    offset = -4 if dst_start <= utc < dst_end else -5
    return utc.astimezone(timezone(timedelta(hours=offset)))


def market_status(now: Optional[datetime] = None) -> dict:
    """Regular US stock-market hours (weekdays, holidays not included)."""
    utc = now or datetime.now(timezone.utc)
    if utc.tzinfo is None:
        utc = utc.replace(tzinfo=timezone.utc)
    et = _us_eastern(utc)
    weekday = et.weekday()
    minutes = et.hour * 60 + et.minute
    open_m, close_m, pre_m, after_m = 9 * 60 + 30, 16 * 60, 4 * 60, 20 * 60
    if weekday < 5 and pre_m <= minutes < open_m:
        label, detail = "pre-market", "US pre-market · regular open 9:30 AM ET"
    elif weekday < 5 and open_m <= minutes < close_m:
        label, detail = "open", "US market open · closes 4:00 PM ET"
    elif weekday < 5 and close_m <= minutes < after_m:
        label, detail = "after-hours", "US after-hours · regular close was 4:00 PM ET"
    else:
        label = "closed"
        if weekday < 5 and minutes < pre_m:
            when = "today"
        else:
            nxt = et.date() + timedelta(days=1)
            while nxt.weekday() >= 5:
                nxt += timedelta(days=1)
            when = nxt.strftime("%A")
        detail = f"US market closed · opens {when} 9:30 AM ET"
    return {"label": label, "short": f"US market {label}", "detail": detail, "et_time": et.strftime("%H:%M ET")}


# ---------------------------------------------------------------------------
# Key reading + TUI engine (Ollama-style menus)
# ---------------------------------------------------------------------------

import calendar
from datetime import datetime, timedelta, timezone

from app_core.time_utils import CLUB_TIMEZONE, DATA_DAY_ROLLOVER_HOUR

WEEK_END_DAYS = {
    "week1": 7,
    "week2": 14,
    "week3": 21,
    "week4": 28,
    "week5": None,
}


def parse_timestamp(value):
    if not value:
        return None
    try:
        parsed = (
            value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
        )
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def parse_month_key(month_key):
    try:
        year_text, month_text = str(month_key).split("-", 1)
        year = int(year_text)
        month = int(month_text)
    except (TypeError, ValueError):
        raise ValueError("Month keys must use YYYY-MM.") from None
    if len(str(month_key)) != 7 or not 1 <= month <= 12:
        raise ValueError("Month keys must use YYYY-MM.")
    return year, month


def monthly_period_completed_at(month_key):
    year, month = parse_month_key(month_key)
    if month == 12:
        next_year, next_month = year + 1, 1
    else:
        next_year, next_month = year, month + 1
    local_completion = datetime(
        next_year,
        next_month,
        1,
        DATA_DAY_ROLLOVER_HOUR,
        tzinfo=CLUB_TIMEZONE,
    )
    return local_completion.astimezone(timezone.utc)


def weekly_period_completed_at(month_key, week_key):
    year, month = parse_month_key(month_key)
    normalized_week = str(week_key).strip().lower()
    if normalized_week not in WEEK_END_DAYS:
        raise ValueError("Week keys must be week1 through week5.")
    end_day = WEEK_END_DAYS[normalized_week]
    if normalized_week == "week5":
        end_day = calendar.monthrange(year, month)[1]
    local_completion = datetime(
        year,
        month,
        end_day,
        DATA_DAY_ROLLOVER_HOUR,
        tzinfo=CLUB_TIMEZONE,
    ) + timedelta(days=1)
    return local_completion.astimezone(timezone.utc)


def period_can_be_rewarded(period_completed_at, launch_timestamp, now=None):
    launch = parse_timestamp(launch_timestamp)
    if launch is None:
        return False
    current_time = (
        parse_timestamp(now) if now is not None else datetime.now(timezone.utc)
    )
    return launch <= period_completed_at <= current_time

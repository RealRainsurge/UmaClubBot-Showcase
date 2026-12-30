from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

CLUB_TIMEZONE = ZoneInfo("Asia/Ho_Chi_Minh")
DATA_DAY_ROLLOVER_HOUR = 22


def club_now():
    """Return the current real time in the club's fixed timezone (UTC+7)."""
    return datetime.now(CLUB_TIMEZONE)


def club_date():
    """Return the current calendar date in the club's fixed timezone."""
    return club_now().date()


def effective_data_datetime():
    """
    Return the current club data-cycle datetime.

    Uma data day N starts at 22:00 on calendar day N in UTC+7.
    Shifting the fixed-zone clock back by 22 hours makes the resulting
    calendar date equal to the active data day.

    Example:
      2026-07-08 21:59 UTC+7 -> effective data day 2026-07-07
      2026-07-08 22:00 UTC+7 -> effective data day 2026-07-08
    """
    return club_now() - timedelta(hours=DATA_DAY_ROLLOVER_HOUR)


def effective_data_date():
    """Return the currently active Uma data date."""
    return effective_data_datetime().date()


def effective_data_day():
    """Return the active Uma data day number for the current month."""
    return effective_data_date().day


def data_day_start(data_date):
    """Return the club-local instant at which a data date begins."""
    return datetime.combine(
        data_date,
        time(hour=DATA_DAY_ROLLOVER_HOUR),
        tzinfo=CLUB_TIMEZONE,
    )


def next_data_day_start():
    """Return the rollover instant that ends the current data day."""
    return data_day_start(effective_data_date() + timedelta(days=1))

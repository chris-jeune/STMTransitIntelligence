"""GTFS time arithmetic.

GTFS stop_times are measured from "noon minus 12 h" of the service day, in the agency's time zone.
That equals local midnight except on DST change days (e.g. Nov 1, 2026 in Montreal), where using
midnight would shift every scheduled time by one hour. Times can exceed 24:00:00 (trips running
past midnight still belong to the service day they started on).
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

MONTREAL = ZoneInfo("America/Montreal")


def parse_gtfs_time(value: str) -> int:
    """'25:10:00' -> 90600 seconds after the service-day reference. Hours may be >= 24."""
    parts = value.strip().split(":")
    if len(parts) != 3:
        raise ValueError(f"not a GTFS time: {value!r}")
    h, m, s = (int(p) for p in parts)
    if h < 0 or not 0 <= m < 60 or not 0 <= s < 60:
        raise ValueError(f"not a GTFS time: {value!r}")
    return h * 3600 + m * 60 + s


def service_day_reference(start_date: str, tz: ZoneInfo = MONTREAL) -> int:
    """Epoch seconds of 'noon minus 12 h' on start_date (YYYYMMDD) in tz."""
    noon = datetime(int(start_date[:4]), int(start_date[4:6]), int(start_date[6:8]), 12, tzinfo=tz)
    return int(noon.timestamp()) - 12 * 3600


def scheduled_epoch(start_date: str, gtfs_seconds: int, tz: ZoneInfo = MONTREAL) -> int:
    return service_day_reference(start_date, tz) + gtfs_seconds


def local_weekday_hour(epoch: int, tz: ZoneInfo = MONTREAL) -> tuple[int, int]:
    """(weekday 0 = Monday, hour 0-23) of an epoch in local time."""
    t = datetime.fromtimestamp(epoch, tz)
    return t.weekday(), t.hour


# Pooling groups for the anomaly fallback (metrics.anomaly_reference): when a weekday x hour cell has
# too few samples, the batch job pools the same hour over the day type, then the day type's period.
# Public holidays count as their weekday (assumption).
PERIODS = (("night", 0, 6), ("am_peak", 6, 9), ("midday", 9, 15), ("pm_peak", 15, 19), ("evening", 19, 24))


def day_type(weekday: int) -> str:
    """0-4 -> weekday, 5 -> saturday, 6 -> sunday."""
    return "weekday" if weekday < 5 else "saturday" if weekday == 5 else "sunday"


def period(hour: int) -> str:
    return next(name for name, lo, hi in PERIODS if lo <= hour % 24 < hi)

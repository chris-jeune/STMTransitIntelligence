"""Turn trip-update snapshots into StopObservations (docs/stm-data-analysis.md D1, D2, D6).

- delay = predicted - scheduled, scheduled = service-day reference + stop_times arrival (D1).
- For each (trip_id, start_date, stop_sequence) keep the LAST prediction seen. A stop drops out of
  the feed once the bus has passed it, so the last prediction is the best estimate of the actual
  arrival (D2). Never average predictions.
- A stop still present in the newest snapshot has not been passed yet: its prediction is not final.
  With final_only=True (the default) those stops are left out; a later run picks them up.
- CANCELED trips carry no stop updates in STM's feed, so they are expanded to one CANCELED row per
  scheduled stop. Cancellations come only from explicit flags, never from trips missing in the
  feed (D6).
- NO_DATA stops carry no information and are dropped.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from .gtfs_rt import StopTimePrediction, TripStatus, TripUpdatesSnapshot
from .gtfs_static import StaticSchedule
from .gtfs_time import MONTREAL, local_weekday_hour, service_day_reference
from .metrics import compute_delay_s
from .schemas import CANCELED, SKIPPED, StopObservation

StopKey = tuple[str, str, int]  # trip_id, start_date, stop_sequence
TripKey = tuple[str, str]  # trip_id, start_date


@dataclass(slots=True)
class JoinStats:
    """Counts of what was kept or dropped, so data quality can be reported (and alarmed on)."""

    predictions: int = 0  # distinct (trip, start_date, stop) keys seen
    observations: int = 0  # rows produced (incl. expanded cancellations)
    pending: int = 0  # not final yet (stop still in the newest snapshot), left out
    no_data: int = 0
    missing_time: int = 0  # SCHEDULED but no predicted time
    unmatched_stops: int = 0  # (trip_id, stop_sequence) not in stop_times
    cancelled_trips: int = 0
    cancelled_rows: int = 0
    unmatched_cancelled_trips: int = 0  # cancelled trip not in the static schedule


def latest_by_key(
    snapshots: Iterable[TripUpdatesSnapshot],
) -> tuple[dict[StopKey, StopTimePrediction], dict[TripKey, TripStatus], int]:
    """Last prediction per stop, last status per trip, and the newest feed timestamp."""
    stops: dict[StopKey, StopTimePrediction] = {}
    trips: dict[TripKey, TripStatus] = {}
    newest = 0
    for snap in sorted(snapshots, key=lambda s: s.feed_timestamp):
        newest = max(newest, snap.feed_timestamp)
        for t in snap.trips:
            k = (t.trip_id, t.start_date)
            if k not in trips or t.observed_at >= trips[k].observed_at:
                trips[k] = t
        for p in snap.predictions:
            k = (p.trip_id, p.start_date, p.stop_sequence)
            if k not in stops or p.observed_at >= stops[k].observed_at:
                stops[k] = p
    return stops, trips, newest


def build_stop_observations(
    snapshots: Iterable[TripUpdatesSnapshot],
    schedule: StaticSchedule,
    final_only: bool = True,
    tz: ZoneInfo = MONTREAL,
) -> tuple[list[StopObservation], JoinStats]:
    snapshots = list(snapshots)
    stops, trips, newest_ts = latest_by_key(snapshots)
    in_newest = {
        (p.trip_id, p.start_date, p.stop_sequence)
        for s in snapshots if s.feed_timestamp == newest_ts
        for p in s.predictions
    }
    cancelled = {k: t for k, t in trips.items() if t.schedule_relationship == CANCELED}

    stats = JoinStats(predictions=len(stops), cancelled_trips=len(cancelled))
    rows: list[StopObservation] = []

    def make_row(trip_id: str, start_date: str, route_id: str, direction_id: int | None,
                 stop_id: str, seq: int, scheduled: int, predicted: int | None,
                 rel: str) -> StopObservation:
        weekday, hour = local_weekday_hour(scheduled, tz)
        delay = compute_delay_s(predicted, scheduled) if predicted is not None else None
        return StopObservation(start_date, trip_id, route_id, direction_id, stop_id, seq, scheduled,
                               predicted, delay, rel, schedule.feed_version, weekday, hour)

    for key, p in stops.items():
        if (p.trip_id, p.start_date) in cancelled:
            continue  # the trip-level cancellation wins; expanded below
        if final_only and key in in_newest:
            stats.pending += 1
            continue
        if p.schedule_relationship == "NO_DATA":
            stats.no_data += 1
            continue
        sched = schedule.stop_times.get(p.trip_id, {}).get(p.stop_sequence)
        if sched is None:
            stats.unmatched_stops += 1
            continue
        scheduled = service_day_reference(p.start_date, tz) + sched.arrival_s
        if p.schedule_relationship == SKIPPED:
            rows.append(make_row(p.trip_id, p.start_date, p.route_id, p.direction_id, p.stop_id,
                                 p.stop_sequence, scheduled, None, SKIPPED))
        elif p.predicted_arrival is None:
            stats.missing_time += 1
        else:
            rows.append(make_row(p.trip_id, p.start_date, p.route_id, p.direction_id, p.stop_id,
                                 p.stop_sequence, scheduled, p.predicted_arrival,
                                 p.schedule_relationship))

    for (trip_id, start_date), t in cancelled.items():
        stop_times = schedule.stop_times.get(trip_id)
        if not stop_times:
            stats.unmatched_cancelled_trips += 1
            continue
        ref = service_day_reference(start_date, tz)
        # a cancelled trip is final once its last scheduled stop is in the past
        if final_only and ref + max(s.arrival_s for s in stop_times.values()) > newest_ts:
            stats.pending += 1
            continue
        static_trip = schedule.trips.get(trip_id)
        direction = t.direction_id
        if direction is None and static_trip is not None:
            direction = static_trip.direction_id
        for seq, s in sorted(stop_times.items()):
            rows.append(make_row(trip_id, start_date, t.route_id, direction, s.stop_id, seq,
                                 ref + s.arrival_s, None, CANCELED))
            stats.cancelled_rows += 1

    rows.sort(key=lambda r: (r.start_date, r.trip_id, r.stop_sequence))
    stats.observations = len(rows)
    return rows, stats

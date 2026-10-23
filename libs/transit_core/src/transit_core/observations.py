"""Turn trip-update snapshots into StopObservations (docs/stm-data-analysis.md D1, D2, D6).

- delay = predicted - scheduled, scheduled = service-day reference + stop_times arrival (D1).
- For each (trip_id, start_date, stop_sequence) keep the LAST prediction seen. A stop drops out of
  the feed once the bus has passed it, so the last prediction is the best estimate of the actual
  arrival (D2). Never average predictions.
- A stop still present in the newest snapshot has not been passed yet: its prediction is not final.
- CANCELED trips carry no stop updates in STM's feed, so they are expanded to one CANCELED row per
  scheduled stop. Cancellations come only from explicit flags, never from trips missing in the
  feed (D6).
- NO_DATA stops carry no information and are dropped.

Two entry points:
- build_stop_observations: everything final as of the newest snapshot (exploration, tests).
- finalized_stop_observations: only what became final inside a time window (the hourly batch job);
  every stop lands in exactly one window, so hourly runs never double count and are re-runnable.
"""

from __future__ import annotations

import bisect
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
    pending: int = 0  # not final yet (or final in another window), left out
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
    stops, trips, _, newest = _latest(snapshots)
    return stops, trips, newest


def _latest(snapshots: Iterable[TripUpdatesSnapshot]):
    stops: dict[StopKey, StopTimePrediction] = {}
    trips: dict[TripKey, TripStatus] = {}
    last_seen: dict[StopKey, int] = {}  # feed timestamp of the last snapshot listing the stop
    newest = 0
    for snap in sorted(snapshots, key=lambda s: s.feed_timestamp):
        newest = max(newest, snap.feed_timestamp)
        for t in snap.trips:
            k = (t.trip_id, t.start_date)
            if k not in trips or t.observed_at >= trips[k].observed_at:
                trips[k] = t
        for p in snap.predictions:
            k = (p.trip_id, p.start_date, p.stop_sequence)
            last_seen[k] = snap.feed_timestamp
            if k not in stops or p.observed_at >= stops[k].observed_at:
                stops[k] = p
    return stops, trips, last_seen, newest


class _Builder:
    def __init__(self, schedule: StaticSchedule, tz: ZoneInfo, stats: JoinStats):
        self.schedule, self.tz, self.stats = schedule, tz, stats
        self.rows: list[StopObservation] = []

    def _row(self, trip_id, start_date, route_id, direction_id, stop_id, seq, scheduled, predicted, rel):
        weekday, hour = local_weekday_hour(scheduled, self.tz)
        delay = compute_delay_s(predicted, scheduled) if predicted is not None else None
        self.rows.append(StopObservation(start_date, trip_id, route_id, direction_id, stop_id, seq, scheduled,
                                         predicted, delay, rel, self.schedule.feed_version, weekday, hour))

    def stop(self, p: StopTimePrediction) -> None:
        if p.schedule_relationship == "NO_DATA":
            self.stats.no_data += 1
            return
        sched = self.schedule.stop_times.get(p.trip_id, {}).get(p.stop_sequence)
        if sched is None:
            self.stats.unmatched_stops += 1
            return
        scheduled = service_day_reference(p.start_date, self.tz) + sched.arrival_s
        if p.schedule_relationship == SKIPPED:
            self._row(p.trip_id, p.start_date, p.route_id, p.direction_id, p.stop_id, p.stop_sequence,
                      scheduled, None, SKIPPED)
        elif p.predicted_arrival is None:
            self.stats.missing_time += 1
        else:
            self._row(p.trip_id, p.start_date, p.route_id, p.direction_id, p.stop_id, p.stop_sequence,
                      scheduled, p.predicted_arrival, p.schedule_relationship)

    def cancelled_end(self, t: TripStatus) -> int | None:
        """When a cancelled trip is final: its last scheduled stop time (None if not in the schedule)."""
        stop_times = self.schedule.stop_times.get(t.trip_id)
        if not stop_times:
            return None
        return service_day_reference(t.start_date, self.tz) + max(s.arrival_s for s in stop_times.values())

    def cancelled(self, t: TripStatus) -> None:
        ref = service_day_reference(t.start_date, self.tz)
        static_trip = self.schedule.trips.get(t.trip_id)
        direction = t.direction_id
        if direction is None and static_trip is not None:
            direction = static_trip.direction_id
        for seq, s in sorted(self.schedule.stop_times[t.trip_id].items()):
            self._row(t.trip_id, t.start_date, t.route_id, direction, s.stop_id, seq, ref + s.arrival_s,
                      None, CANCELED)
            self.stats.cancelled_rows += 1

    def done(self) -> list[StopObservation]:
        self.rows.sort(key=lambda r: (r.start_date, r.trip_id, r.stop_sequence))
        self.stats.observations = len(self.rows)
        return self.rows


def build_stop_observations(
    snapshots: Iterable[TripUpdatesSnapshot],
    schedule: StaticSchedule,
    final_only: bool = True,
    tz: ZoneInfo = MONTREAL,
) -> tuple[list[StopObservation], JoinStats]:
    """Everything final as of the newest snapshot (final_only=False: every latest prediction)."""
    snapshots = list(snapshots)
    stops, trips, last_seen, newest_ts = _latest(snapshots)
    cancelled = {k: t for k, t in trips.items() if t.schedule_relationship == CANCELED}
    stats = JoinStats(predictions=len(stops), cancelled_trips=len(cancelled))
    b = _Builder(schedule, tz, stats)

    for key, p in stops.items():
        if (p.trip_id, p.start_date) in cancelled:
            continue  # the trip-level cancellation wins; expanded below
        if final_only and last_seen[key] == newest_ts:
            stats.pending += 1
            continue
        b.stop(p)

    for t in cancelled.values():
        end = b.cancelled_end(t)
        if end is None:
            stats.unmatched_cancelled_trips += 1
        elif final_only and end > newest_ts:
            stats.pending += 1
        else:
            b.cancelled(t)
    return b.done(), stats


def finalized_stop_observations(
    snapshots: Iterable[TripUpdatesSnapshot],
    schedule: StaticSchedule,
    window: tuple[int, int],
    feed_times: Iterable[int] | None = None,
    tz: ZoneInfo = MONTREAL,
) -> tuple[list[StopObservation], JoinStats]:
    """Observations that became final during window = [start, end) (epoch seconds).

    A stop is final once it is missing from the first snapshot after its last appearance, and it
    belongs to the window that contains that snapshot's feed timestamp. A cancelled trip belongs to
    the window that contains its last scheduled stop time. So each stop lands in exactly one window.

    feed_times: every trip-update feed timestamp that was read (default: those of `snapshots`).
    Pass it when `snapshots` only hold some trips (the Spark job groups rows by trip): a trip that is
    absent from a snapshot is exactly how we learn its stops were passed. Read from at least
    ~10 min before `start`, so the last appearance of stops that disappear early in the window is seen.
    """
    start, end = window
    snapshots = list(snapshots)
    stops, trips, last_seen, _ = _latest(snapshots)
    times = sorted(set(feed_times) if feed_times is not None else {s.feed_timestamp for s in snapshots})
    cancelled = {k: t for k, t in trips.items() if t.schedule_relationship == CANCELED}
    stats = JoinStats(predictions=len(stops), cancelled_trips=len(cancelled))
    b = _Builder(schedule, tz, stats)

    for key, p in stops.items():
        if (p.trip_id, p.start_date) in cancelled:
            continue
        i = bisect.bisect_right(times, last_seen[key])
        gone_at = times[i] if i < len(times) else None  # first snapshot without the stop
        if gone_at is None or not start <= gone_at < end:
            stats.pending += 1
            continue
        b.stop(p)

    for t in cancelled.values():
        final_at = b.cancelled_end(t)
        if final_at is None:
            stats.unmatched_cancelled_trips += 1
        elif not start <= final_at < end:
            stats.pending += 1
        else:
            b.cancelled(t)
    return b.done(), stats

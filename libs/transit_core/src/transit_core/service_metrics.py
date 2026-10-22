"""Service metrics beyond punctuality.

- Delay propagation: delay change between consecutive stops of a trip, i.e. where delay is created.
- Headway regularity: gaps between consecutive buses at a stop vs their scheduled gaps, bus bunching,
  and excess wait time (the standard reliability measure for frequent routes).
- Crowding: share of vehicle observations at standing room or worse.
- STM prediction accuracy: how far each prediction was from the stop's final prediction, by how far
  ahead it was made. The final prediction is the proxy for the actual arrival (analysis D2).

Each summary takes the records of ONE group (the caller groups them, e.g. by route, stop, weekday,
hour) and returns a plain summary.
"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from .gtfs_rt import TripUpdatesSnapshot, VehiclePosition, VehiclePositionsSnapshot
from .metrics import percentile
from .observations import latest_by_key
from .schemas import SCHEDULED, StopObservation

# --- delay propagation ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SegmentDelta:
    route_id: str
    direction_id: int | None
    from_stop_id: str
    to_stop_id: str
    weekday: int  # of the from-stop's scheduled arrival
    hour: int
    delay_change_s: int  # delay at to-stop minus delay at from-stop: positive = delay gained


def segment_deltas(observations: Iterable[StopObservation]) -> list[SegmentDelta]:
    """Delay change between adjacent stops (stop_sequence n -> n + 1) of the same trip.

    Only SCHEDULED rows with a delay are used. A skipped or missing stop breaks the chain, so a
    segment always means two adjacent stops.
    """
    trips: dict[tuple[str, str], dict[int, StopObservation]] = defaultdict(dict)
    for o in observations:
        if o.schedule_relationship == SCHEDULED and o.delay_s is not None:
            trips[(o.trip_id, o.start_date)][o.stop_sequence] = o
    out: list[SegmentDelta] = []
    for stops in trips.values():
        for seq, a in sorted(stops.items()):
            b = stops.get(seq + 1)
            if b is not None:
                out.append(SegmentDelta(a.route_id, a.direction_id, a.stop_id, b.stop_id,
                                        a.weekday, a.hour, b.delay_s - a.delay_s))
    return out


@dataclass(frozen=True, slots=True)
class SegmentSummary:
    sample_count: int
    mean_delay_change_s: float
    p50_delay_change_s: float
    p90_delay_change_s: float


def summarize_segment(deltas: Sequence[SegmentDelta]) -> SegmentSummary | None:
    if not deltas:
        return None
    xs = [d.delay_change_s for d in deltas]
    return SegmentSummary(len(xs), sum(xs) / len(xs), percentile(xs, 50), percentile(xs, 90))


# --- headways, bunching, excess wait time ---------------------------------------------------

BUNCHING_RATIO = 0.25  # a pair is bunched when its gap is under 25% of the scheduled gap


@dataclass(frozen=True, slots=True)
class HeadwaySummary:
    pairs: int  # consecutive pairs of buses that served the stop
    scheduled_headway_s: float | None  # mean
    actual_headway_s: float | None  # mean
    headway_cv: float | None  # std / mean of actual headways; 0 = perfectly regular
    bunching_pct: float | None
    scheduled_wait_s: float | None
    actual_wait_s: float | None
    excess_wait_s: float | None  # actual - scheduled average wait


def average_wait_s(headways: Sequence[float]) -> float | None:
    """Mean wait of passengers arriving at random: sum(h^2) / (2 sum(h)).

    Irregular gaps raise it even when the mean gap is unchanged, which is why bunching hurts.
    """
    total = sum(headways)
    return sum(h * h for h in headways) / (2 * total) if total > 0 else None


def headway_summary(observations: Iterable[StopObservation]) -> HeadwaySummary:
    """Headway metrics at ONE stop for one route and direction, pooled over service days.

    Scheduled headways use every scheduled arrival seen, including cancelled and skipped trips.
    Actual headways use the buses that served the stop, in the order they arrived, so a cancelled
    bus shows up as one long gap, which is what riders experience. Trips absent from the feed are
    missing from both sides (assumed rare; JoinStats counts join gaps). Excess wait time is
    meaningful for frequent service (a bus every ~12 min or better).
    """
    by_day: dict[str, list[StopObservation]] = defaultdict(list)
    for o in observations:
        by_day[o.start_date].append(o)

    sched_h: list[int] = []
    actual_h: list[int] = []
    bunched = 0
    for rows in by_day.values():
        sched = sorted(o.scheduled_arrival for o in rows)
        sched_h += [b - a for a, b in zip(sched, sched[1:])]
        served = sorted(
            (o for o in rows if o.schedule_relationship == SCHEDULED and o.final_predicted_arrival is not None),
            key=lambda o: o.final_predicted_arrival,
        )
        for a, b in zip(served, served[1:]):
            gap = b.final_predicted_arrival - a.final_predicted_arrival
            actual_h.append(gap)
            planned = abs(b.scheduled_arrival - a.scheduled_arrival)
            if planned > 0 and gap < BUNCHING_RATIO * planned:
                bunched += 1

    swt = average_wait_s(sched_h) if sched_h else None
    awt = average_wait_s(actual_h) if actual_h else None
    mean_actual = statistics.fmean(actual_h) if actual_h else None
    return HeadwaySummary(
        pairs=len(actual_h),
        scheduled_headway_s=statistics.fmean(sched_h) if sched_h else None,
        actual_headway_s=mean_actual,
        headway_cv=statistics.pstdev(actual_h) / mean_actual if len(actual_h) >= 2 and mean_actual else None,
        bunching_pct=100 * bunched / len(actual_h) if actual_h else None,
        scheduled_wait_s=swt,
        actual_wait_s=awt,
        excess_wait_s=awt - swt if awt is not None and swt is not None else None,
    )


# --- crowding --------------------------------------------------------------------------------

MAX_POSITION_AGE_S = 120  # analysis D10: older positions are stale
CROWDED = frozenset({"STANDING_ROOM_ONLY", "CRUSHED_STANDING_ROOM_ONLY", "FULL", "NOT_ACCEPTING_PASSENGERS"})


def fresh_positions(snapshots: Iterable[VehiclePositionsSnapshot],
                    max_age_s: int = MAX_POSITION_AGE_S) -> list[VehiclePosition]:
    """Positions at most max_age_s old when their feed was published, once per (vehicle, timestamp)."""
    seen: set[tuple[str, int]] = set()
    out: list[VehiclePosition] = []
    for snap in snapshots:
        for v in snap.vehicles:
            key = (v.vehicle_id, v.timestamp)
            if snap.feed_timestamp - v.timestamp > max_age_s or key in seen:
                continue
            seen.add(key)
            out.append(v)
    return out


@dataclass(frozen=True, slots=True)
class CrowdingSummary:
    sample_count: int  # vehicle observations with an occupancy status
    crowded_pct: float | None
    occupancy_pct: dict[str, float] = field(default_factory=dict)


def crowding_summary(positions: Iterable[VehiclePosition]) -> CrowdingSummary:
    counts = Counter(v.occupancy_status for v in positions if v.occupancy_status)
    n = sum(counts.values())
    if not n:
        return CrowdingSummary(0, None, {})
    return CrowdingSummary(n, 100 * sum(counts[s] for s in CROWDED) / n,
                           {k: 100 * c / n for k, c in sorted(counts.items())})


# --- STM prediction accuracy -----------------------------------------------------------------

HORIZON_EDGES_MIN = (0, 5, 10, 20, 30, 60)


def horizon_bucket(seconds_ahead: float) -> str | None:
    """'05-10' for a prediction made 5 to 10 min before the arrival; None outside 0-60 min."""
    minutes = seconds_ahead / 60
    for lo, hi in zip(HORIZON_EDGES_MIN, HORIZON_EDGES_MIN[1:]):
        if lo <= minutes < hi:
            return f"{lo:02d}-{hi:02d}"
    return None


@dataclass(frozen=True, slots=True)
class PredictionError:
    route_id: str
    horizon: str
    error_s: int  # predicted - final: negative = STM predicted the bus too early


def prediction_errors(snapshots: Iterable[TripUpdatesSnapshot],
                      keys: Iterable[tuple[str, str, int]] | None = None) -> list[PredictionError]:
    """Error of every earlier prediction against the stop's final prediction.

    Scores only stops known to be final: by default those that have dropped out of the newest
    snapshot; with `keys` ((trip_id, start_date, stop_sequence)), exactly those stops (the batch job
    passes the stops its hourly window finalized). A prediction repeated with the same observed_at
    in several snapshots is counted once.
    """
    snapshots = list(snapshots)
    final, _, newest_ts = latest_by_key(snapshots)
    if keys is not None:
        wanted = set(keys)
        final = {k: v for k, v in final.items() if k in wanted}
        pending: set = set()
    else:
        pending = {(p.trip_id, p.start_date, p.stop_sequence)
                   for s in snapshots if s.feed_timestamp == newest_ts for p in s.predictions}
    seen: set[tuple[str, str, int, int]] = set()
    out: list[PredictionError] = []
    for snap in snapshots:
        for p in snap.predictions:
            key = (p.trip_id, p.start_date, p.stop_sequence)
            f = final.get(key)
            if (key in pending or f is None or f.predicted_arrival is None or p.predicted_arrival is None
                    or p.schedule_relationship != SCHEDULED or f.schedule_relationship != SCHEDULED
                    or p.observed_at >= f.observed_at or (*key, p.observed_at) in seen):
                continue
            seen.add((*key, p.observed_at))
            bucket = horizon_bucket(f.predicted_arrival - p.observed_at)
            if bucket is not None:
                out.append(PredictionError(p.route_id, bucket, p.predicted_arrival - f.predicted_arrival))
    return out


@dataclass(frozen=True, slots=True)
class AccuracySummary:
    sample_count: int
    mean_abs_error_s: float
    p90_abs_error_s: float
    bias_s: float


def accuracy_summary(errors: Sequence[PredictionError]) -> AccuracySummary | None:
    if not errors:
        return None
    xs = [e.error_s for e in errors]
    abs_xs = [abs(x) for x in xs]
    return AccuracySummary(len(xs), statistics.fmean(abs_xs), percentile(abs_xs, 90), statistics.fmean(xs))

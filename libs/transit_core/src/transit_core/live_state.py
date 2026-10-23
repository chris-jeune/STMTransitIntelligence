"""LiveState: where each bus is now and how late it is.

One row per vehicle with a fresh position (<= 2 min old, analysis D10). The delay comes from the
vehicle's trip update: the first predicted stop at or after the vehicle's current_stop_sequence.
Trip updates and positions are fetched seconds apart and passed stops drop out of trip updates, so
the bus is often 1-2 stops behind its trip update; requiring an exact stop match would lose most
delays.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .gtfs_rt import StopTimePrediction, TripUpdatesSnapshot, VehiclePositionsSnapshot
from .gtfs_static import StaticSchedule
from .gtfs_time import MONTREAL, service_day_reference
from .metrics import compute_delay_s
from .schemas import SCHEDULED, LiveState
from .service_metrics import MAX_POSITION_AGE_S, fresh_positions

LIVE_TTL_S = 600  # a bus that stops reporting disappears after 10 min

_STATUS = {"IN_TRANSIT_TO": "IN_TRANSIT", "INCOMING_AT": "IN_TRANSIT", "STOPPED_AT": "STOPPED"}


@dataclass(slots=True)
class LiveStats:
    vehicles: int = 0  # in the positions snapshot
    stale: int = 0  # older than max_age_s, left out
    rows: int = 0
    with_delay: int = 0
    no_trip_update: int = 0  # e.g. buses between trips
    no_prediction_ahead: int = 0  # trip update has no timed stop at or after the bus
    unmatched_schedule: int = 0  # predicted stop not in stop_times


def _iso(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_live_state(
    positions: VehiclePositionsSnapshot,
    trip_updates: TripUpdatesSnapshot,
    schedule: StaticSchedule,
    max_age_s: int = MAX_POSITION_AGE_S,
    ttl_s: int = LIVE_TTL_S,
    tz: ZoneInfo = MONTREAL,
) -> tuple[list[LiveState], LiveStats]:
    predictions: dict[tuple[str, str], list[StopTimePrediction]] = {}
    for p in trip_updates.predictions:
        if p.schedule_relationship == SCHEDULED and p.predicted_arrival is not None:
            predictions.setdefault((p.trip_id, p.start_date), []).append(p)
    for preds in predictions.values():
        preds.sort(key=lambda p: p.stop_sequence)
    trips_in_feed = {(t.trip_id, t.start_date) for t in trip_updates.trips}

    fresh = fresh_positions([positions], max_age_s)
    stats = LiveStats(vehicles=len(positions.vehicles), stale=len(positions.vehicles) - len(fresh))
    rows: list[LiveState] = []
    for v in fresh:
        key = (v.trip_id, v.start_date)
        delay = None
        if key not in trips_in_feed:
            stats.no_trip_update += 1
        else:
            current = v.current_stop_sequence or 0
            ahead = next((p for p in predictions.get(key, []) if p.stop_sequence >= current), None)
            if ahead is None:
                stats.no_prediction_ahead += 1
            else:
                sched = schedule.stop_times.get(v.trip_id, {}).get(ahead.stop_sequence)
                if sched is None:
                    stats.unmatched_schedule += 1
                else:
                    scheduled = service_day_reference(v.start_date, tz) + sched.arrival_s
                    delay = compute_delay_s(ahead.predicted_arrival, scheduled)
                    stats.with_delay += 1
        rows.append(LiveState(
            route_id=v.route_id, vehicle_id=v.vehicle_id, trip_id=v.trip_id,
            current_stop_id=v.stop_id, delay_s=delay,
            status=_STATUS.get(v.current_status or "", "IN_TRANSIT"),
            occupancy_status=v.occupancy_status, latitude=v.latitude, longitude=v.longitude,
            bearing=v.bearing, updated_at=_iso(v.timestamp), ttl=v.timestamp + ttl_s,
        ))
    stats.rows = len(rows)
    return rows, stats

from collections import Counter
from pathlib import Path

import pytest

from transit_core.gtfs_rt import (StopTimePrediction, TripStatus, TripUpdatesSnapshot, VehiclePosition,
                                  VehiclePositionsSnapshot, parse_vehicle_positions)
from transit_core.schemas import CANCELED, SCHEDULED, SKIPPED, StopObservation
from transit_core.service_metrics import (CROWDED, accuracy_summary, crowding_summary, fresh_positions,
                                          headway_summary, horizon_bucket, prediction_errors,
                                          segment_deltas, summarize_segment)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def obs(trip, seq, scheduled, delay, rel=SCHEDULED, stop=None, day="20261014"):
    predicted = None if delay is None else scheduled + delay
    return StopObservation(day, trip, "13", 0, stop or f"s{seq}", seq, scheduled, predicted,
                           delay, rel, "v", 2, 8)


# --- delay propagation ----------------------------------------------------------------------

def test_segment_deltas_use_adjacent_stops_only():
    rows = [obs("A", 1, 0, 0), obs("A", 2, 100, 60), obs("A", 3, 200, 180),
            obs("A", 5, 400, 200),  # stop 4 missing: no 3 -> 5 segment
            obs("A", 6, 500, None, SKIPPED)]  # skipped: no 5 -> 6 segment
    deltas = segment_deltas(rows)
    assert [(d.from_stop_id, d.to_stop_id, d.delay_change_s) for d in deltas] == [("s1", "s2", 60), ("s2", "s3", 120)]
    s = summarize_segment(deltas)
    assert (s.sample_count, s.mean_delay_change_s, s.p50_delay_change_s) == (2, 90, 90)
    assert s.p90_delay_change_s == pytest.approx(114)
    assert summarize_segment([]) is None


# --- headways -------------------------------------------------------------------------------

def test_headways_bunching_and_excess_wait():
    # buses scheduled every 10 min; the 2nd runs 500 s late and arrives right before the 3rd
    rows = [obs("T0", 1, 0, 0, stop="s"), obs("T1", 1, 600, 500, stop="s"),
            obs("T2", 1, 1200, 0, stop="s"), obs("T3", 1, 1800, 0, stop="s")]
    h = headway_summary(rows)
    assert h.pairs == 3  # actual gaps 1100, 100, 600
    assert (h.scheduled_headway_s, h.actual_headway_s) == (600, 600)
    assert h.bunching_pct == pytest.approx(100 / 3)  # 100 s < 25% of 600 s
    assert h.scheduled_wait_s == 300
    assert h.actual_wait_s == pytest.approx((1100**2 + 100**2 + 600**2) / (2 * 1800))
    assert h.excess_wait_s == pytest.approx(h.actual_wait_s - 300)
    assert h.headway_cv == pytest.approx((500**2 * 2 / 3) ** 0.5 / 600)


def test_cancelled_bus_is_one_long_gap():
    rows = [obs("T0", 1, 0, 0, stop="s"), obs("T1", 1, 600, None, CANCELED, stop="s"),
            obs("T2", 1, 1200, 0, stop="s")]
    h = headway_summary(rows)
    assert (h.pairs, h.actual_headway_s, h.scheduled_wait_s, h.excess_wait_s) == (1, 1200, 300, 300)


def test_headways_do_not_cross_service_days():
    rows = [obs("A", 1, 0, 0, stop="s"), obs("B", 1, 86400, 0, stop="s", day="20261015")]
    assert headway_summary(rows).pairs == 0


# --- crowding -------------------------------------------------------------------------------

def vp(vehicle, ts, occupancy):
    return VehiclePosition(vehicle, "t", "20261014", "13", 0, "s", 1, "IN_TRANSIT_TO", occupancy,
                           45.5, -73.6, None, None, ts)


def test_crowding_drops_stale_and_duplicate_positions():
    s1 = VehiclePositionsSnapshot(1000, [vp("a", 990, "FULL"), vp("b", 800, "FULL"),  # b: 200 s old
                                         vp("c", 995, "MANY_SEATS_AVAILABLE")])
    s2 = VehiclePositionsSnapshot(1030, [vp("a", 990, "FULL"),  # same reading again
                                         vp("c", 1025, "STANDING_ROOM_ONLY")])
    positions = fresh_positions([s1, s2])
    assert [(v.vehicle_id, v.timestamp) for v in positions] == [("a", 990), ("c", 995), ("c", 1025)]
    c = crowding_summary(positions)
    assert c.sample_count == 3
    assert c.crowded_pct == pytest.approx(200 / 3)
    assert c.occupancy_pct["MANY_SEATS_AVAILABLE"] == pytest.approx(100 / 3)
    assert crowding_summary([]).crowded_pct is None


def test_crowding_on_fixture():
    snap = parse_vehicle_positions((FIXTURES / "sample_vehicle_positions.pb").read_bytes())
    assert len(snap.vehicles) == 438  # inspect_pb.py: 307 / 92 / 35 / 4 by occupancy
    assert Counter(v.occupancy_status for v in snap.vehicles)["STANDING_ROOM_ONLY"] == 35
    fresh = fresh_positions([snap])
    expected = [v for v in snap.vehicles if snap.feed_timestamp - v.timestamp <= 120]
    assert len(fresh) == len(expected) < 438
    c = crowding_summary(fresh)
    assert c.crowded_pct == pytest.approx(100 * sum(v.occupancy_status in CROWDED for v in expected) / len(expected))


# --- STM prediction accuracy ----------------------------------------------------------------

@pytest.mark.parametrize("seconds, bucket", [
    (0, "00-05"), (299, "00-05"), (300, "05-10"), (1199, "10-20"), (3599, "30-60"), (3600, None), (-1, None),
])
def test_horizon_bucket(seconds, bucket):
    assert horizon_bucket(seconds) == bucket


def p(seq, predicted, ts):
    return StopTimePrediction("A", "20261014", "13", 0, f"s{seq}", seq, predicted, SCHEDULED, ts)


def snapshot(ts, predictions):
    return TripUpdatesSnapshot(ts, [TripStatus("A", "20261014", "13", 0, SCHEDULED, ts)], predictions)


def test_prediction_errors_against_final_prediction():
    arrival = 10_000
    snaps = [
        snapshot(arrival - 900, [p(1, arrival + 120, arrival - 900), p(2, arrival + 999, arrival - 900)]),
        snapshot(arrival - 870, [p(1, arrival + 120, arrival - 900)]),  # same prediction re-sent
        snapshot(arrival - 200, [p(1, arrival - 30, arrival - 200)]),
        snapshot(arrival - 60, [p(1, arrival, arrival - 60)]),  # final prediction for stop 1
        snapshot(arrival + 30, [p(2, arrival + 300, arrival + 30)]),  # stop 1 passed; stop 2 pending
    ]
    errors = prediction_errors(snaps)
    assert sorted((e.horizon, e.error_s) for e in errors) == [("00-05", -30), ("10-20", 120)]
    a = accuracy_summary(errors)
    assert (a.sample_count, a.mean_abs_error_s, a.bias_s) == (2, 75, 45)
    assert accuracy_summary([]) is None
    # with explicit keys, exactly those stops are scored (stop 2 included although still pending)
    keyed = prediction_errors(snaps, keys=[("A", "20261014", 2)])
    assert [(e.horizon, e.error_s) for e in keyed] == [("20-30", 699)]  # made 20 min ahead, 699 s off
    assert sorted(e.error_s for e in prediction_errors(snaps, keys=[("A", "20261014", 1)])) == [-30, 120]


# --- live state -------------------------------------------------------------------------------

from transit_core.gtfs_rt import parse_trip_updates  # noqa: E402
from transit_core.gtfs_static import ScheduledStop, StaticSchedule, Trip, load_schedule  # noqa: E402
from transit_core.gtfs_time import service_day_reference  # noqa: E402
from transit_core.live_state import build_live_state  # noqa: E402


def test_live_state_joins_vehicle_to_next_predicted_stop():
    ref = service_day_reference("20261014")
    sched = StaticSchedule("test", {"A": Trip("13", 0, "svc")},
                           {"A": {1: ScheduledStop("s1", 8 * 3600), 2: ScheduledStop("s2", 8 * 3600 + 300)}})
    now = ref + 8 * 3600 + 60
    tu = TripUpdatesSnapshot(now, [TripStatus("A", "20261014", "13", 0, SCHEDULED, now)],
                             [StopTimePrediction("A", "20261014", "13", 0, "s2", 2, ref + 8 * 3600 + 420, SCHEDULED, now)])
    bus = VehiclePosition("bus1", "A", "20261014", "13", 0, "s1", 1, "STOPPED_AT", "FULL", 45.5, -73.6, 90.0, 0.0, now - 30)
    idle = VehiclePosition("bus2", "", "", "13", None, "", None, "IN_TRANSIT_TO", None, 45.5, -73.6, None, None, now - 10)
    stale = VehiclePosition("bus3", "A", "20261014", "13", 0, "s1", 1, "IN_TRANSIT_TO", None, 45.5, -73.6, None, None, now - 600)
    rows, stats = build_live_state(VehiclePositionsSnapshot(now, [bus, idle, stale]), tu, sched)
    by_id = {r.vehicle_id: r for r in rows}
    assert set(by_id) == {"bus1", "bus2"} and stats.stale == 1
    # bus1 is at stop 1, its trip update already starts at stop 2: delay at stop 2 = 420 - 300
    b = by_id["bus1"]
    assert (b.delay_s, b.status, b.current_stop_id, b.occupancy_status) == (120, "STOPPED", "s1", "FULL")
    assert b.ttl == now - 30 + 600 and b.updated_at.endswith("Z")
    assert by_id["bus2"].delay_s is None and stats.no_trip_update == 1


def test_live_state_on_fixture():
    tu = parse_trip_updates((FIXTURES / "sample_trip_updates.pb").read_bytes())
    vps = parse_vehicle_positions((FIXTURES / "sample_vehicle_positions.pb").read_bytes())
    rows, stats = build_live_state(vps, tu, load_schedule(FIXTURES / "gtfs_subset"))
    assert stats.rows == len(fresh_positions([vps])) == len(rows)
    assert stats.rows == stats.with_delay + stats.no_trip_update + stats.no_prediction_ahead + stats.unmatched_schedule
    assert stats.no_trip_update == 50  # buses without a trip update in the fixture
    assert {r.route_id for r in rows if r.delay_s is not None} <= {"13", "202", "470"}  # subset schedule only

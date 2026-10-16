import csv
from collections import Counter
from pathlib import Path

import pytest

from transit_core.gtfs_rt import StopTimePrediction, TripStatus, TripUpdatesSnapshot, parse_trip_updates
from transit_core.gtfs_static import ScheduledStop, StaticSchedule, Trip, load_schedule
from transit_core.gtfs_time import parse_gtfs_time, service_day_reference
from transit_core.observations import build_stop_observations
from transit_core.schemas import CANCELED, SCHEDULED, SKIPPED

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
DAY = "20261014"
REF = service_day_reference(DAY)


# --- real fixtures ------------------------------------------------------------------------

@pytest.fixture(scope="module")
def snapshot():
    return parse_trip_updates((FIXTURES / "sample_trip_updates.pb").read_bytes())


@pytest.fixture(scope="module")
def subset():
    return load_schedule(FIXTURES / "gtfs_subset")


def test_parse_trip_updates_fixture(snapshot):
    # counts measured independently with scripts/inspect_pb.py
    assert len(snapshot.trips) == 1105
    assert Counter(t.schedule_relationship for t in snapshot.trips)["CANCELED"] == 85
    rels = Counter(p.schedule_relationship for p in snapshot.predictions)
    assert (sum(rels.values()), rels["SKIPPED"], rels["NO_DATA"]) == (32111, 914, 22)
    assert all(p.predicted_arrival is None for p in snapshot.predictions if p.schedule_relationship != SCHEDULED)
    assert all(t.direction_id in (0, 1) for t in snapshot.trips)


def test_load_schedule_subset(subset):
    assert subset.feed_version == "20261007130000_26N"
    assert len(subset.trips) == 25
    assert {t.route_id for t in subset.trips.values()} == {"13", "202", "470"}
    with (FIXTURES / "gtfs_subset" / "stop_times.txt").open(encoding="utf-8") as f:
        first = next(csv.DictReader(f))
    stop = subset.stop_times[first["trip_id"]][int(first["stop_sequence"])]
    assert stop == ScheduledStop(first["stop_id"], parse_gtfs_time(first["arrival_time"]))


def test_observations_on_real_fixture(snapshot, subset):
    rows, stats = build_stop_observations([snapshot], subset, final_only=False)
    assert {r.route_id for r in rows} <= {"13", "202", "470"}
    assert all(r.gtfs_version == "20261007130000_26N" for r in rows)
    for r in rows:
        if r.schedule_relationship == SCHEDULED:
            assert r.delay_s == r.final_predicted_arrival - r.scheduled_arrival
        else:
            assert r.delay_s is None and r.final_predicted_arrival is None
    # route 13's cancelled trips are expanded to all their scheduled stops
    cancelled = {t.trip_id for t in snapshot.trips if t.route_id == "13" and t.schedule_relationship == CANCELED}
    assert len(cancelled) == 3
    assert stats.cancelled_rows == sum(len(subset.stop_times[t]) for t in cancelled)
    # regression: route 202 trip running 66 min late from its first stop (checked on the full zip)
    late = next(r for r in rows if r.trip_id == "301646962" and r.stop_sequence == 1)
    assert late.delay_s == 3978


# --- synthetic snapshots -------------------------------------------------------------------

def schedule():
    s = StaticSchedule(feed_version="test")
    s.trips = {"A": Trip("13", 0, "svc"), "C": Trip("13", 1, "svc")}
    eight = 8 * 3600
    s.stop_times = {
        "A": {1: ScheduledStop("s1", eight), 2: ScheduledStop("s2", eight + 300), 3: ScheduledStop("s3", eight + 600)},
        "C": {1: ScheduledStop("s1", eight), 2: ScheduledStop("s2", eight + 300)},
    }
    return s


def pred(seq, delay, ts, rel=SCHEDULED, trip="A"):
    sched = REF + schedule().stop_times[trip].get(seq, ScheduledStop("x", 0)).arrival_s
    return StopTimePrediction(trip, DAY, "13", 0, f"s{seq}", seq,
                              None if delay is None else sched + delay, rel, ts)


def snap(ts, predictions, trips=()):
    return TripUpdatesSnapshot(ts, [TripStatus("A", DAY, "13", 0, SCHEDULED, ts), *trips], predictions)


T1 = REF + 8 * 3600 - 120  # 07:58
T2 = REF + 8 * 3600 + 60  # 08:01, stop 1 passed


def test_last_prediction_wins_and_unpassed_stops_wait():
    s1 = snap(T1, [pred(1, 60, T1), pred(2, 60, T1), pred(3, 60, T1)])
    s2 = snap(T2, [pred(2, 120, T2), pred(3, 120, T2)])  # stop 1 dropped out: passed
    rows, stats = build_stop_observations([s2, s1], schedule())  # order of input doesn't matter
    assert [(r.stop_sequence, r.delay_s) for r in rows] == [(1, 60)]
    assert stats.pending == 2
    rows, _ = build_stop_observations([s1, s2], schedule(), final_only=False)
    assert [(r.stop_sequence, r.delay_s) for r in rows] == [(1, 60), (2, 120), (3, 120)]
    assert (rows[0].weekday, rows[0].hour, rows[0].direction_id) == (2, 8, 0)  # Wed 08:00


def test_skipped_no_data_and_unmatched():
    s1 = snap(T1, [pred(1, None, T1, SKIPPED), pred(2, None, T1, "NO_DATA"), pred(9, 30, T1)])
    s2 = snap(T2, [])
    rows, stats = build_stop_observations([s1, s2], schedule())
    assert [(r.stop_sequence, r.schedule_relationship, r.delay_s) for r in rows] == [(1, SKIPPED, None)]
    assert (stats.no_data, stats.unmatched_stops) == (1, 1)


def test_cancelled_trip_expanded_once_final():
    cancel = TripStatus("C", DAY, "13", None, CANCELED, T2)
    stale = pred(1, 0, T1, trip="C")  # an earlier prediction for the trip is overridden
    after_end = REF + 9 * 3600
    rows, stats = build_stop_observations(
        [snap(T1, [stale]), snap(after_end, [], trips=[cancel])], schedule())
    assert [(r.trip_id, r.stop_sequence, r.schedule_relationship) for r in rows] == [
        ("C", 1, CANCELED), ("C", 2, CANCELED)]
    assert rows[0].direction_id == 1  # taken from trips.txt when GTFS-RT omits it
    assert stats.cancelled_rows == 2
    # before its last scheduled stop, a cancelled trip is not final yet
    rows, stats = build_stop_observations([snap(T2, [], trips=[cancel])], schedule())
    assert rows == [] and stats.pending == 1

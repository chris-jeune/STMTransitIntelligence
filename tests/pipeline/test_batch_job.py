import io
import shutil
import zipfile
from collections import Counter
from pathlib import Path

import boto3
import pandas as pd
import pytest
from google.transit import gtfs_realtime_pb2
from moto import mock_aws

pytest.importorskip("pyspark")
if shutil.which("java") is None:
    pytest.skip("Spark needs Java", allow_module_level=True)

import batch_job as bj  # noqa: E402
import static_loader as sl  # noqa: E402
from stm_poller.poller import LocalSink  # noqa: E402
from transit_core.dynamo import Dynamo  # noqa: E402
from transit_core.gtfs_rt import parse_trip_updates  # noqa: E402
from transit_core.gtfs_static import load_schedule  # noqa: E402
from transit_core.gtfs_time import service_day_reference  # noqa: E402
from transit_core.metrics import summarize  # noqa: E402
from transit_core.observations import finalized_stop_observations  # noqa: E402
from transit_core.s3 import RawSnapshot  # noqa: E402
from transit_core.service_metrics import prediction_errors  # noqa: E402

SUBSET = Path(__file__).resolve().parents[1] / "fixtures" / "gtfs_subset"
DAY = "20261014"
REF = service_day_reference(DAY)
DELAYS = {0: 60, 1: 400, 2: -90}  # per trip: on time, late, early


@pytest.fixture(scope="module")
def spark():
    s = bj.get_spark("test", master="local[2]")
    s.sparkContext.setLogLevel("ERROR")
    yield s
    s.stop()


def trip_plan():
    """Three real trips of the subset and one cancelled one, with their scheduled stop times."""
    sched = load_schedule(SUBSET)
    trips = sorted(t for t, st in sched.stop_times.items() if len(st) >= 8)[:4]
    return sched, trips[:3], trips[3]


def tu_feed(ts, sched, running, cancelled):
    """Trip updates at ts: each running trip lists the stops its bus hasn't passed yet."""
    msg = gtfs_realtime_pb2.FeedMessage()
    msg.header.gtfs_realtime_version, msg.header.timestamp = "2.0", ts
    for i, trip in enumerate(running):
        stops = sorted(sched.stop_times[trip].items())
        # predictions converge: far-ahead ones are off by up to +120 s, the last one is exact
        upcoming = [(seq, s) for seq, s in stops if REF + s.arrival_s + DELAYS[i] > ts]
        if not upcoming:
            continue
        e = msg.entity.add(id=trip)
        e.trip_update.trip.trip_id, e.trip_update.trip.start_date = trip, DAY
        e.trip_update.trip.route_id, e.trip_update.trip.direction_id = sched.trips[trip].route_id, 0
        e.trip_update.timestamp = ts
        for seq, s in upcoming:
            actual = REF + s.arrival_s + DELAYS[i]
            stu = e.trip_update.stop_time_update.add(stop_sequence=seq, stop_id=s.stop_id)
            stu.arrival.time = actual + min(120, max(0, (actual - ts) // 10))
    e = msg.entity.add(id=cancelled)
    e.trip_update.trip.trip_id, e.trip_update.trip.start_date = cancelled, DAY
    e.trip_update.trip.route_id = sched.trips[cancelled].route_id
    e.trip_update.trip.schedule_relationship = gtfs_realtime_pb2.TripDescriptor.CANCELED
    e.trip_update.timestamp = ts
    return msg.SerializeToString()


def vp_feed(ts, readings):
    msg = gtfs_realtime_pb2.FeedMessage()
    msg.header.gtfs_realtime_version, msg.header.timestamp = "2.0", ts
    for vid, route, age, occ in readings:
        e = msg.entity.add(id=vid)
        e.vehicle.vehicle.id, e.vehicle.trip.route_id, e.vehicle.trip.direction_id = vid, route, 0
        e.vehicle.timestamp, e.vehicle.occupancy_status = ts - age, occ
        e.vehicle.position.latitude, e.vehicle.position.longitude = 45.5, -73.6
    return msg.SerializeToString()


@pytest.fixture(scope="module")
def lake(tmp_path_factory):
    root = tmp_path_factory.mktemp("lake")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for f in SUBSET.glob("*.txt"):
            z.write(f, f.name)
    sl.run(sl.LocalStore(root), buf.getvalue())

    sched, running, cancelled = trip_plan()
    first_stop = min(REF + sched.stop_times[running[0]][min(sched.stop_times[running[0]])].arrival_s,
                     REF + min(s.arrival_s for s in sched.stop_times[cancelled].values()))
    hour = first_stop - first_stop % 3600 + 3600  # the window to curate
    times = list(range(hour - 80 * 60, hour + 3 * 3600, 60))
    sink = LocalSink(str(root))
    tu = [RawSnapshot("trip_updates", t, tu_feed(t, sched, running, cancelled)) for t in times]
    for i in range(0, len(tu), 10):  # 10-minute batches
        sink.write(tu[i:i + 10])
    O = gtfs_realtime_pb2.VehiclePosition.OccupancyStatus
    vp = [RawSnapshot("vehicle_positions", t, vp_feed(t, [("b1", "13", 10, O.Value("FULL")),
                                                           ("b2", "13", 20, O.Value("MANY_SEATS_AVAILABLE")),
                                                           ("b3", "202", 600, O.Value("FULL"))]))  # b3 stale
          for t in (hour + 60, hour + 120)]
    sink.write(vp)
    return {"root": str(root), "hour": hour, "tu": tu, "sched": sched}


def python_reference(lake):
    """What pure transit_core says for the same hour."""
    start, end = lake["hour"], lake["hour"] + 3600
    snaps = [parse_trip_updates(s.payload) for s in lake["tu"] if start - bj.TU_LOOKBACK_S <= s.fetched_at < end]
    sched = lake["sched"]
    sched.feed_version = "20261007130000_26N"
    rows, _ = finalized_stop_observations(snaps, sched, (start, end))
    keys = {(o.trip_id, o.start_date, o.stop_sequence) for o in rows if o.delay_s is not None}
    errors = prediction_errors(snaps, keys=keys)
    return rows, errors


def key(r):
    return (r["trip_id"], r["stop_sequence"])


def test_curate_matches_transit_core(spark, lake):
    dfs = bj.curate(spark, lake["root"], lake["hour"])
    got = sorted((r.asDict() for r in dfs["stop_observations"].collect()), key=key)
    expected_rows, expected_errors = python_reference(lake)
    expected = sorted(({f: getattr(o, f) for f in bj.OBS_FIELDS} for o in expected_rows), key=key)
    assert got and got == expected  # Spark == pure transit_core
    assert {r["schedule_relationship"] for r in got} == {"SCHEDULED", "CANCELED"}
    errs = Counter((r.route_id, r.horizon, r.error_s) for r in dfs["prediction_errors"].collect())
    assert errs and errs == Counter((e.route_id, e.horizon, e.error_s) for e in expected_errors)
    occ = dfs["vehicle_occupancy"].collect()
    assert {r.vehicle_id for r in occ} == {"b1", "b2"}  # b3's 10-min-old position is dropped
    assert len(occ) == 4  # 2 fresh vehicles x 2 snapshots


def test_rerun_is_identical_and_written_partition_is_overwritten(spark, lake):
    counts1 = bj.write_curated(bj.curate(spark, lake["root"], lake["hour"]), lake["root"], lake["hour"], "pyarrow")
    counts2 = bj.write_curated(bj.curate(spark, lake["root"], lake["hour"]), lake["root"], lake["hour"], "pyarrow")
    assert counts1 == counts2 and counts1["stop_observations"] > 0
    path = Path(bj.curated_path(lake["root"], "stop_observations", lake["hour"]))
    assert [p.name for p in path.iterdir()] == ["part-0.parquet"]


def test_aggregate_and_write_dynamo(spark, lake, monkeypatch):
    # curate the window and the next two hours, so every trip's stops are final
    for h in range(lake["hour"], lake["hour"] + 3 * 3600, 3600):
        bj.write_curated(bj.curate(spark, lake["root"], h), lake["root"], h, "pyarrow")
    now = lake["hour"] + 4 * 3600
    tables = bj.aggregate(spark, lake["root"], now)
    obs = bj.read_curated(spark, lake["root"], "stop_observations", bj.OBS_SCHEMA).collect()
    assert len({(r.trip_id, r.stop_sequence) for r in obs}) == len(obs)  # no stop counted twice

    baselines = {(b.route_id, b.stop_id, b.weekday, b.hour): b for b in tables["Baselines"][0].collect()}
    cell = next(iter(baselines))
    rows = bj._obs_from_frame(pd.DataFrame([r.asDict() for r in obs if (r.route_id, r.stop_id, r.weekday, r.hour) == cell]))
    assert baselines[cell].sample_count == summarize(rows).sample_count
    assert tables["RouteSummary"][0].count() >= 1 and tables["SegmentDelays"][0].count() >= 1
    crowd = tables["Crowding"][0].collect()
    assert crowd and crowd[0].crowded_pct == 50.0  # b1 FULL, b2 MANY_SEATS
    assert tables["PredictionAccuracy"][0].count() >= 1

    for k, v in {"AWS_ACCESS_KEY_ID": "t", "AWS_SECRET_ACCESS_KEY": "t", "AWS_DEFAULT_REGION": "ca-central-1"}.items():
        monkeypatch.setenv(k, v)
    with mock_aws():
        db = Dynamo(boto3.resource("dynamodb"), prefix="")
        db.create_tables()
        for table, (df, cls, json_fields) in tables.items():
            assert bj.write_dynamo(df, table, cls, json_fields, dynamo=db) == df.count()
        r0 = tables["Baselines"][0].first()
        assert db.get("Baselines", r0.route_id, f"{r0.stop_id}#{r0.weekday}#{r0.hour}").sample_count == r0.sample_count
        c = db.get("Crowding", crowd[0].route_id, f"{crowd[0].direction_id}#{crowd[0].weekday}#{crowd[0].hour}")
        assert c.occupancy_pct == {"FULL": 50.0, "MANY_SEATS_AVAILABLE": 50.0}


def test_hours_without_data_are_empty(spark, tmp_path):
    dfs = bj.curate(spark, str(tmp_path), 1_800_000_000, store=sl.LocalStore(tmp_path))
    assert all(df.count() == 0 for df in dfs.values())
    assert bj.previous_hour(1_800_003_700) == 1_800_000_000


def test_anomaly_fallback_levels(spark, tmp_path):
    """One curated lake where cells hit each fallback level; values must equal pure transit_core."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    from transit_core.metrics import median_absolute_deviation, percentile
    from transit_core.schemas import StopObservation

    rows, t = [], 1_800_000_000
    def add(stop, weekday, hour, n, delay0):
        for i in range(n):
            d = delay0 + 7 * i
            rows.append(StopObservation("20261014", f"{stop}-{weekday}-{hour}-{i}", "13", 0, stop, 1, t, t + d, d,
                                        "SCHEDULED", "v", weekday, hour))
    add("own", 2, 17, 35, 0)  # 35 samples in the cell itself
    for wd in range(5):
        add("pool_hour", wd, 17, 8, 30 * wd)  # 8 per weekday cell, 40 over weekdays at 17:00
    for h in (19, 20, 21, 22, 23):
        add("pool_period", 2, h, 7, 10 * h)  # 7 per cell and per weekday-hour pool, 35 over weekday evening
    add("thin", 6, 3, 3, 0)  # 3 samples at every level
    path = tmp_path / "curated" / "stop_observations" / "date=2026-10-14" / "hour=00"
    path.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist([{f: getattr(o, f) for f in bj.OBS_FIELDS}
                                         for o in rows], schema=pa.schema(
        [(f.name, bj._ARROW[type(f.dataType)]) for f in bj.OBS_SCHEMA])), path / "part-0.parquet")

    got = {(b.stop_id, b.weekday, b.hour): b for b in bj.aggregate(spark, str(tmp_path), t + 1)["Baselines"][0].collect()}
    own = got[("own", 2, 17)]
    assert (own.anomaly_scope, own.anomaly_sample_count, own.anomaly_p50_s) == ("cell", 35, own.p50_delay_s)

    hour_cell = got[("pool_hour", 2, 17)]
    pooled = [o.delay_s for o in rows if o.stop_id == "pool_hour"]
    assert (hour_cell.sample_count, hour_cell.anomaly_scope, hour_cell.anomaly_sample_count) == (8, "day_type_hour", 40)
    assert hour_cell.anomaly_p50_s == pytest.approx(percentile(pooled, 50))
    assert hour_cell.anomaly_mad_s == pytest.approx(median_absolute_deviation(pooled))

    period_cell = got[("pool_period", 2, 21)]
    evening = [o.delay_s for o in rows if o.stop_id == "pool_period"]
    assert (period_cell.anomaly_scope, period_cell.anomaly_sample_count) == ("day_type_period", 35)
    assert period_cell.anomaly_p50_s == pytest.approx(percentile(evening, 50))

    thin = got[("thin", 6, 3)]
    assert thin.anomaly_scope is None and thin.anomaly_p50_s is None


def test_per_route_grouping_gives_the_same_rows_as_grouping_by_cell(spark):
    """per_route only changes how Spark calls Python (once per route, not once per cell)."""
    from pyspark.sql import types as T
    rows = [("51", "a", 1, 10), ("51", "a", 1, 20), ("51", "b", 2, 5), ("18", "a", 1, 7), ("18", "c", None, 3)]
    df = spark.createDataFrame(rows, "route_id string, stop_id string, hour int, delay long")
    schema = T.StructType([T.StructField("route_id", T.StringType()), T.StructField("stop_id", T.StringType()),
                           T.StructField("hour", T.IntegerType()), T.StructField("total", T.LongType()),
                           T.StructField("n", T.LongType())])

    def cell(pdf):
        r0 = pdf.iloc[0]
        return pd.DataFrame([{"route_id": r0.route_id, "stop_id": r0.stop_id,
                              "hour": None if pd.isna(r0.hour) else int(r0.hour),
                              "total": int(pdf["delay"].sum()), "n": len(pdf)}])
    by_cell = df.groupBy("route_id", "stop_id", "hour").applyInPandas(cell, schema)
    by_route = bj.per_route(df, ["stop_id", "hour"], cell, schema)
    key = lambda r: (r.route_id, r.stop_id, r.hour if r.hour is not None else -1)  # noqa: E731
    assert sorted(by_route.collect(), key=key) == sorted(by_cell.collect(), key=key)
    assert by_route.count() == 4


def test_small_tables_are_written_first(spark, tmp_path):
    tables = bj.aggregate(spark, str(tmp_path), 1_800_000_000)
    assert list(tables) == ["RouteSummary", "PredictionAccuracy", "Crowding", "SegmentDelays", "Baselines"]

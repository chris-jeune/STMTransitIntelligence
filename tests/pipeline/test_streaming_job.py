import io
import json
import zipfile
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

import static_loader as sl
import streaming_job as sj
from stm_poller.poller import LocalSink
from transit_core.dynamo import Dynamo
from transit_core.gtfs_rt import parse_trip_updates, parse_vehicle_positions
from transit_core.gtfs_time import local_weekday_hour
from transit_core.live_state import build_live_state
from transit_core.s3 import RawSnapshot
from transit_core.schemas import Baseline

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
TU = (FIXTURES / "sample_trip_updates.pb").read_bytes()
VP = (FIXTURES / "sample_vehicle_positions.pb").read_bytes()
I3 = json.loads((FIXTURES / "sample_service_status.json").read_text(encoding="utf-8"))
NOW = parse_trip_updates(TU).feed_timestamp + 30


@pytest.fixture
def store(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for f in (FIXTURES / "gtfs_subset").glob("*.txt"):
            z.write(f, f.name)
    s = sl.LocalStore(tmp_path / "lake")
    sl.run(s, buf.getvalue())
    return s


@pytest.fixture
def db(monkeypatch):
    for k, v in {"AWS_ACCESS_KEY_ID": "t", "AWS_SECRET_ACCESS_KEY": "t", "AWS_DEFAULT_REGION": "ca-central-1"}.items():
        monkeypatch.setenv(k, v)
    with mock_aws():
        d = Dynamo(boto3.resource("dynamodb"), prefix="")
        d.create_tables()
        yield d


def snaps(i3_payload=None, t=NOW - 30):
    out = [RawSnapshot("trip_updates", t, TU), RawSnapshot("vehicle_positions", t, VP)]
    if i3_payload is not None:
        out.append(RawSnapshot("i3", t, json.dumps(i3_payload).encode()))
    return out


def test_live_state_and_anomalies(store, db):
    layer = sj.SpeedLayer.start(db, store)
    # seed a baseline that makes one late bus anomalous: 600 s above its usual delay, MAD at the 30 s floor
    expected, _ = build_live_state(parse_vehicle_positions(VP), parse_trip_updates(TU),
                                   layer.schedules.schedule("20261014", {v.trip_id for v in parse_vehicle_positions(VP).vehicles}))
    bus = next(r for r in expected if r.delay_s is not None)
    weekday, hour = local_weekday_hour(NOW)
    db.put("Baselines", [Baseline(bus.route_id, bus.current_stop_id, weekday, hour, 90.0, 0.0, bus.delay_s - 600.0,
                                  60.0, 0.0, 0.0, None, None, None, 100, "last 28 days", "2026-10-16T00:00:00Z")])

    counts = layer.process(snaps(), now=NOW)
    assert counts.live == len(expected) == 426  # every fresh bus (12 of 438 positions are stale)
    stored = db.query("LiveState", bus.route_id)
    assert any(r.vehicle_id == bus.vehicle_id and r.delay_s == bus.delay_s for r in stored)
    anomalies = db.query("Anomalies", bus.route_id)
    assert counts.anomalies == 1 and len(anomalies) == 1
    a = anomalies[0]
    assert (a.stop_id, a.observed_delay_s, a.z_score) == (bus.current_stop_id, bus.delay_s, round(0.6745 * 600 / 30, 2))


def test_alerts_written_then_resolved_and_resumed(store, db):
    layer = sj.SpeedLayer.start(db, store)
    first = layer.process(snaps(I3), now=NOW)
    assert first.alerts_written > 800 and first.alerts_resolved == 0  # one record per route of 796 alerts

    fewer = {**I3, "alerts": I3["alerts"][10:]}
    second = layer.process(snaps(fewer, t=NOW + 900), now=NOW + 930)
    assert second.alerts_written == 0  # nothing new, TTL refresh not due yet
    assert second.alerts_resolved >= 10
    resolved = [a for a in db.scan("Alerts") if a.status == "resolved"]
    assert len(resolved) == second.alerts_resolved and all(a.end is not None for a in resolved)

    restarted = sj.SpeedLayer.start(db, store)  # picks up the active set from DynamoDB
    assert len(restarted.active_alerts) == first.alerts_written - second.alerts_resolved


def test_replay_a_local_lake(store, tmp_path):
    sink = LocalSink(str(tmp_path / "lake"))
    for feed, payload in (("trip_updates", TU), ("vehicle_positions", VP), ("i3", json.dumps(I3).encode())):
        sink.write([RawSnapshot(feed, NOW - 30, payload)])
    counts = sj.replay(str(tmp_path / "lake"), sj.SpeedLayer.start(None, store))  # dry run: no DynamoDB
    assert counts.live == 426 and counts.alerts_written > 800 and counts.anomalies == 0


def test_anomaly_judged_against_the_pooled_reference(store, db):
    layer = sj.SpeedLayer.start(db, store)
    expected, _ = build_live_state(parse_vehicle_positions(VP), parse_trip_updates(TU),
                                   layer.schedules.schedule("20261014", {v.trip_id for v in parse_vehicle_positions(VP).vehicles}))
    bus = next(r for r in expected if r.delay_s is not None)
    weekday, hour = local_weekday_hour(NOW)
    # the cell has only 5 samples (and a misleading median), the weekday pool has 80
    db.put("Baselines", [Baseline(bus.route_id, bus.current_stop_id, weekday, hour, 90.0, 0.0, float(bus.delay_s),
                                  60.0, 30.0, 0.0, None, None, None, 5, "last 28 days", "2026-10-16T00:00:00Z",
                                  float(bus.delay_s - 600), 30.0, 80, "day_type_hour")])
    layer.process(snaps(), now=NOW)
    a = db.query("Anomalies", bus.route_id)
    assert len(a) == 1 and a[0].baseline_scope == "day_type_hour" and a[0].baseline_delay_s == bus.delay_s - 600


@pytest.mark.parametrize("raw_dir, checkpoint", [("s3a://lake", "/tmp/cp"), ("/opt/stm/raw-local", "s3a://lake/cp"),
                                                 ("s3://lake", "/tmp/cp")])
def test_stream_refuses_s3_source_or_checkpoint(raw_dir, checkpoint):
    # a file stream on S3 lists its whole tree each trigger: ~4 M requests (~$25) a day at 1 minute
    with pytest.raises(ValueError):
        sj.stream(raw_dir, checkpoint, layer=None)

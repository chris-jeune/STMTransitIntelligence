import gzip
import json

import boto3
import pytest
from moto import mock_aws

from transit_core.dynamo import Dynamo, from_item, table_name, to_item, TABLES
from transit_core.metrics import route_summaries
from transit_core.s3 import (RawSnapshot, decode_batch, encode_batch, list_raw_keys, raw_key, raw_prefix,
                             read_batch, static_key, upload_batch)
from transit_core.schemas import (CANCELED, SCHEDULED, Alert, Anomaly, Baseline, Crowding, LiveState,
                                  RouteSummary, StopObservation)


@pytest.fixture
def aws(monkeypatch):
    for k, v in {"AWS_ACCESS_KEY_ID": "test", "AWS_SECRET_ACCESS_KEY": "test",
                 "AWS_DEFAULT_REGION": "ca-central-1"}.items():
        monkeypatch.setenv(k, v)
    with mock_aws():
        yield


@pytest.fixture
def db(aws):
    d = Dynamo(boto3.resource("dynamodb"), prefix="test-")
    d.create_tables()
    return d


def baseline(stop="54908", hour=17, mad=None):
    return Baseline(route_id="202", stop_id=stop, weekday=2, hour=hour, on_time_pct=91.5, mean_delay_s=80.25,
                    p50_delay_s=60.0, p90_delay_s=300.0, mad_delay_s=mad, cancel_rate=0.02, headway_cv=None,
                    bunching_pct=None, excess_wait_s=None, sample_count=120, window="last 28 days",
                    computed_at="2026-10-16T00:00:00Z")


# --- DynamoDB ---------------------------------------------------------------------------------

def test_item_conversion_round_trip():
    b = baseline()
    item = to_item(b, TABLES["Baselines"])
    assert item["sk"] == "54908#2#17"
    assert "mad_delay_s" not in item and "headway_cv" not in item  # None is left out
    assert str(item["mean_delay_s"]) == "80.25" and item["sample_count"] == 120
    assert from_item(Baseline, item) == b


def test_round_trip_through_dynamodb(db):
    alert_with_stops = Alert("13", "k1", 1, frozenset({"51825", "51860"}), "construction", "Votre arrêt",
                             "Cet arrêt est annulé.", None, 1789728840, None, "active", 1792632619)
    alert_no_stops = Alert("13", "k2", None, frozenset(), None, "Votre ligne", None, None, None, None,
                           "active", 1792632619)
    live = LiveState("13", "bus1", "301171098", "51825", None, "STOPPED", "FULL", 45.5, -73.6, None,
                     "2026-10-14T21:37:00Z", 1792028820)
    crowd = Crowding("13", 0, 2, 8, 12.5, {"FULL": 2.5, "MANY_SEATS_AVAILABLE": 87.5}, 40, "last 28 days",
                     "2026-10-16T00:00:00Z")
    assert db.put("Alerts", [alert_with_stops, alert_no_stops]) == 2
    db.put("LiveState", [live])
    db.put("Crowding", [crowd])
    db.put("Baselines", [baseline(), baseline(hour=18, mad=45.0), baseline(stop="99999")])

    assert db.get("Alerts", "13", "k1") == alert_with_stops
    assert db.get("Alerts", "13", "k2").stop_ids == frozenset()  # empty set survives as empty
    assert db.get("LiveState", "13", "bus1") == live
    assert db.get("Crowding", "13", "0#2#8") == crowd
    assert db.get("Alerts", "13", "missing") is None
    assert {(b.stop_id, b.hour) for b in db.query("Baselines", "202")} == {("54908", 17), ("54908", 18), ("99999", 17)}
    assert {b.hour for b in db.query("Baselines", "202", sk_prefix="54908#")} == {17, 18}


def test_anomalies_at_the_same_minute_do_not_overwrite(db):
    a = Anomaly("202", "2026-10-16T17:05:00Z", "54908", 600, 60.0, 6.07, 1792700000)
    b = Anomaly("202", "2026-10-16T17:05:00Z", "54910", 540, 60.0, 5.4, 1792700000)
    db.put("Anomalies", [a, b])
    assert {x.stop_id for x in db.query("Anomalies", "202", sk_prefix="2026-10-16T17")} == {"54908", "54910"}


def test_route_summary_and_prefix(db, monkeypatch):
    db.put("RouteSummary", [RouteSummary("202", 83.1, 94.3, 0.12, None, "2026-10-16T00:00:00Z")])
    assert db.get("RouteSummary", "202").trend is None
    monkeypatch.setenv("TABLE_PREFIX", "prod-")
    assert table_name("Alerts") == "prod-Alerts" and table_name("Alerts", "") == "Alerts"


# --- S3 ---------------------------------------------------------------------------------------

def test_raw_keys_are_utc_partitioned():
    # 2026-11-01 05:30 UTC is 01:30 local on the DST day; UTC hours never repeat
    assert raw_prefix("trip_updates", 1793511000) == "raw/feed=trip_updates/date=2026-11-01/hour=05/"
    snaps = [RawSnapshot("i3", 1793511000, b"{}"), RawSnapshot("i3", 1793511600, b"{}")]
    assert raw_key("i3", snaps) == "raw/feed=i3/date=2026-11-01/hour=05/1793511000-1793511600.jsonl.gz"
    assert static_key("20261007130000_26N") == "static/gtfs_version=20261007130000_26N/gtfs_stm.zip"
    with pytest.raises(ValueError):
        raw_prefix("weather", 0)


def test_batch_encoding_keeps_payload_bytes_and_is_json_lines():
    snaps = [RawSnapshot("trip_updates", 100, bytes(range(256))), RawSnapshot("trip_updates", 130, b"\x00\xff")]
    data = encode_batch(snaps)
    lines = gzip.decompress(data).decode().splitlines()
    assert [json.loads(l)["fetched_at"] for l in lines] == [100, 130]  # readable by spark.read.json
    assert list(decode_batch(data)) == snaps


def test_upload_list_and_read(aws):
    s3 = boto3.client("s3")
    s3.create_bucket(Bucket="lake", CreateBucketConfiguration={"LocationConstraint": "ca-central-1"})
    t = 1792028247
    snaps = [RawSnapshot("trip_updates", t + 30, b"b"), RawSnapshot("trip_updates", t, b"a")]
    key = upload_batch(s3, "lake", snaps)
    assert key.endswith(f"{t}-{t + 30}.jsonl.gz")  # sorted by fetch time
    assert list_raw_keys(s3, "lake", "trip_updates", t) == [key]
    assert [x.payload for x in read_batch(s3, "lake", key)] == [b"a", b"b"]
    with pytest.raises(ValueError):
        upload_batch(s3, "lake", [RawSnapshot("i3", t, b""), RawSnapshot("trip_updates", t, b"")])
    with pytest.raises(ValueError):
        upload_batch(s3, "lake", [])


# --- route summaries --------------------------------------------------------------------------

NOW = 1_800_000_000
DAY = 86400


def visits(route, n, on_time, days_ago):
    """n stop visits `days_ago` days before NOW, the first `on_time` of them on time, the rest cancelled."""
    t = NOW - days_ago * DAY
    return [StopObservation("20261014", f"{route}-{i}", route, 0, "s", 1, t,
                            t if i < on_time else None, 0 if i < on_time else None,
                            SCHEDULED if i < on_time else CANCELED, "v", 2, 8) for i in range(n)]


def test_route_summaries_and_trend():
    rows = (visits("A", 100, 90, 1) + visits("A", 100, 80, 8)  # 90% now vs 80% last week
            + visits("B", 100, 80, 2) + visits("B", 100, 81, 9)  # within 2 points
            + visits("C", 100, 70, 3) + visits("C", 100, 90, 10)  # worse
            + visits("D", 10, 10, 1) + visits("D", 100, 50, 8)  # too few visits this week
            + visits("E", 100, 100, 8)  # nothing this week: no summary
            + visits("F", 5, 5, 20))  # older than 14 days: ignored
    out = {r.route_id: r for r in route_summaries(rows, NOW)}
    assert set(out) == {"A", "B", "C", "D"}
    assert (out["A"].reliability_score, out["A"].trend) == (90, "improving")
    assert out["B"].trend == "stable" and out["C"].trend == "worsening" and out["D"].trend is None
    assert out["A"].cancel_rate_7d == pytest.approx(0.10) and out["A"].on_time_pct_7d == 100
    assert out["A"].computed_at.endswith("Z")

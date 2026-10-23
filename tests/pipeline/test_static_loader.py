import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import boto3
import pyarrow.parquet as pq
import pytest
from moto import mock_aws

import static_loader as sl
from transit_core.gtfs_static import load_schedule, select_version
from transit_core.gtfs_time import parse_gtfs_time

SUBSET = Path(__file__).resolve().parents[1] / "fixtures" / "gtfs_subset"
NOW = datetime(2026, 10, 21, 12, tzinfo=timezone.utc)


def subset_zip(feed_version=None, extra=b""):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for f in sorted(SUBSET.glob("*.txt")):
            text = f.read_bytes()
            if f.name == "feed_info.txt" and feed_version:
                text = text.replace(b"20261007130000_26N", feed_version.encode())
            z.writestr(f.name, text + (extra if f.name == "routes.txt" else b""))
    return buf.getvalue()


def test_new_version_is_archived_with_parquet_and_index(tmp_path):
    store = sl.LocalStore(tmp_path)
    data = subset_zip()
    result = sl.run(store, data, NOW)
    assert result["status"] == "new" and result["feed_version"] == "20261007130000_26N"
    assert (result["feed_start_date"], result["feed_end_date"]) == ("20260824", "20270103")
    prefix = "static/gtfs_version=20261007130000_26N/"
    assert store.get(prefix + "gtfs_stm.zip") == data
    assert json.loads(store.get(prefix + "manifest.json"))["sha256"] == result["sha256"]
    index = json.loads(store.get(sl.INDEX_KEY))
    assert [v["feed_version"] for v in index["versions"]] == ["20261007130000_26N"]

    st = pq.read_table(io.BytesIO(store.get(prefix + "stop_times.parquet"))).to_pylist()
    first = st[0]
    assert first["arrival_s"] == parse_gtfs_time(first["arrival_time"])
    assert isinstance(first["trip_id"], str) and isinstance(first["stop_id"], str)  # ids stay text
    assert {f.name for f in tmp_path.rglob("*.parquet")} >= {"stop_times.parquet", "trips.parquet", "stops.parquet"}


def test_same_file_is_unchanged_and_new_content_never_overwrites(tmp_path):
    store = sl.LocalStore(tmp_path)
    first = sl.run(store, subset_zip(), NOW)
    assert sl.run(store, subset_zip(), NOW)["status"] == "unchanged"
    changed = sl.run(store, subset_zip(extra=b"\n"), NOW)  # same feed_version, different bytes
    assert changed["status"] == "new" and changed["feed_version"] == f"20261007130000_26N-{changed['sha256'][:8]}"
    assert store.get("static/gtfs_version=20261007130000_26N/gtfs_stm.zip") == subset_zip()  # original kept
    newer = sl.run(store, subset_zip("20261201130000_27H"), NOW)
    assert newer["status"] == "new"
    assert len(sl.load_versions(store)) == 3 and first["status"] == "new"


def test_select_version_prefers_the_newest_valid_one():
    versions = [
        {"feed_version": "20260810130000_26S", "feed_start_date": "20260608", "feed_end_date": "20261025"},
        {"feed_version": "20261007130000_26N", "feed_start_date": "20260824", "feed_end_date": "20270103"},
    ]
    assert select_version(versions, "20260901")["feed_version"] == "20261007130000_26N"  # both valid: newest
    assert select_version(versions, "20260701")["feed_version"] == "20260810130000_26S"
    assert select_version(versions, "20270201") is None


def test_schedule_from_parquet_matches_csv_loader(tmp_path):
    store = sl.LocalStore(tmp_path)
    sl.run(store, subset_zip(), NOW)
    csv = load_schedule(SUBSET)
    trips = sorted(csv.trips)[:5]
    pq_all = sl.load_schedule_parquet(store, "20261007130000_26N")
    assert pq_all.stop_times == csv.stop_times and pq_all.trips == csv.trips
    some = sl.load_schedule_parquet(store, "20261007130000_26N", trips)
    assert set(some.stop_times) == set(trips) and some.feed_version == "20261007130000_26N"
    assert sl.version_for(store, "20261021")["feed_version"] == "20261007130000_26N"


def test_s3_store(monkeypatch):
    for k, v in {"AWS_ACCESS_KEY_ID": "t", "AWS_SECRET_ACCESS_KEY": "t", "AWS_DEFAULT_REGION": "ca-central-1"}.items():
        monkeypatch.setenv(k, v)
    with mock_aws():
        s3 = boto3.client("s3")
        s3.create_bucket(Bucket="lake", CreateBucketConfiguration={"LocationConstraint": "ca-central-1"})
        store = sl.S3Store("lake", s3)
        assert store.get(sl.INDEX_KEY) is None
        assert sl.run(store, subset_zip(), NOW)["status"] == "new"
        keys = {o["Key"] for o in s3.list_objects_v2(Bucket="lake")["Contents"]}
        assert "static/gtfs_version=20261007130000_26N/gtfs_stm.zip" in keys and sl.INDEX_KEY in keys
        assert store.path("x") == "s3a://lake/x"


def test_fetch_local_path(tmp_path):
    p = tmp_path / "g.zip"
    p.write_bytes(b"zip")
    assert sl.fetch(str(p)) == b"zip"
    with pytest.raises(FileNotFoundError):
        sl.fetch(str(tmp_path / "missing.zip"))

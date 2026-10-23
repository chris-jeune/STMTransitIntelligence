"""Static GTFS loader (analysis D4): archive every STM GTFS version, never overwrite.

Run daily. It downloads the public zip (assumed not to count against the API quota, analysis 5.6),
hashes it and, when the hash is new, stores under static/gtfs_version=<feed_version>/:
  gtfs_stm.zip      the original file
  manifest.json     version, validity, size, SHA-256, download time
  <table>.parquet   the tables the jobs need; stop_times gets arrival_s (seconds after the
                    service-day reference) so Spark never parses GTFS times
and updates static/versions.json, the index the batch and streaming jobs read to pick the newest
version valid on a service date (transit_core.gtfs_static.select_version). A republished version
name with different content is kept as <feed_version>-<sha prefix> instead of overwriting.

    python spark/static_gtfs/static_loader.py --dir data                 # local, STM URL
    python spark/static_gtfs/static_loader.py --dir data --source gtfs_stm.zip
    python spark/static_gtfs/static_loader.py --bucket <bucket>          # S3
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import logging
import zipfile
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pv
import pyarrow.parquet as pq

from transit_core.gtfs_static import ScheduledStop, StaticSchedule, Trip, select_version
from transit_core.s3 import static_key

log = logging.getLogger("static_loader")

STM_URL = "https://www.stm.info/sites/default/files/gtfs/gtfs_stm.zip"
INDEX_KEY = "static/versions.json"
TABLES = ("routes", "trips", "stops", "stop_times", "calendar", "calendar_dates", "directions", "feed_info")


# --- storage: local directory or S3, same keys -------------------------------------------------

class LocalStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def get(self, key: str) -> bytes | None:
        p = self.root / key
        return p.read_bytes() if p.exists() else None

    def put(self, key: str, data: bytes) -> None:
        p = self.root / key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def path(self, key: str) -> str:
        return str(self.root / key)


class S3Store:
    def __init__(self, bucket: str, s3: Any = None):
        if s3 is None:
            import boto3
            s3 = boto3.client("s3")
        self.bucket, self.s3 = bucket, s3

    def get(self, key: str) -> bytes | None:
        try:
            return self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except self.s3.exceptions.NoSuchKey:
            return None

    def put(self, key: str, data: bytes) -> None:
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=data)

    def path(self, key: str) -> str:
        return f"s3a://{self.bucket}/{key}"


# --- zip -> metadata and Parquet ----------------------------------------------------------------

def zip_info(data: bytes) -> dict[str, Any]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        rows = pv.read_csv(io.BytesIO(z.read("feed_info.txt"))).to_pylist() if "feed_info.txt" in z.namelist() else []
    info = rows[0] if rows else {}
    return {
        "feed_version": str(info.get("feed_version") or "unknown"),
        "feed_start_date": str(info.get("feed_start_date") or ""),
        "feed_end_date": str(info.get("feed_end_date") or ""),
        "sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data),
    }


def _seconds(times: pa.ChunkedArray) -> pa.Array:
    """'25:10:00' -> 90600 (GTFS hours can exceed 24); empty -> null."""
    parts = pc.split_pattern(pc.utf8_trim_whitespace(times), ":")
    h = pc.cast(pc.list_element(parts, 0), pa.int32(), safe=False)
    m = pc.cast(pc.list_element(parts, 1), pa.int32(), safe=False)
    s = pc.cast(pc.list_element(parts, 2), pa.int32(), safe=False)
    return pc.add(pc.add(pc.multiply(h, 3600), pc.multiply(m, 60)), s)


def to_parquet(data: bytes, tables: Iterable[str] = TABLES) -> dict[str, bytes]:
    """GTFS tables as Parquet. All columns are read as strings (ids like '0123' must not become numbers)."""
    out: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        for name in tables:
            if f"{name}.txt" not in names:
                continue
            raw = z.read(f"{name}.txt")
            header = raw.split(b"\n", 1)[0].decode("utf-8-sig").strip().split(",")
            table = pv.read_csv(io.BytesIO(raw), convert_options=pv.ConvertOptions(
                column_types={c.strip('"'): pa.string() for c in header}, strings_can_be_null=True))
            if name == "stop_times":
                times = pc.coalesce(table["arrival_time"], table["departure_time"])
                table = table.append_column("arrival_s", _seconds(times))
                table = table.append_column("stop_sequence_i", pc.cast(table["stop_sequence"], pa.int32()))
            buf = io.BytesIO()
            pq.write_table(table, buf, compression="zstd")
            out[name] = buf.getvalue()
    return out


def version_prefix(feed_version: str) -> str:
    return f"static/gtfs_version={feed_version}/"


# --- the daily run --------------------------------------------------------------------------------

def fetch(source: str) -> bytes:
    if source.startswith(("http://", "https://")):
        import requests
        r = requests.get(source, timeout=300)
        r.raise_for_status()
        return r.content
    return Path(source).read_bytes()


def run(store: Any, data: bytes, now: datetime | None = None) -> dict[str, Any]:
    """Archive `data` if it is a version we don't have. Returns the index entry and whether it was new."""
    index = json.loads(store.get(INDEX_KEY) or b'{"versions": []}')
    info = zip_info(data)
    known = next((v for v in index["versions"] if v["sha256"] == info["sha256"]), None)
    if known:
        return {"status": "unchanged", **known}

    version = info["feed_version"]
    if any(v["feed_version"] == version for v in index["versions"]):  # same name, new content
        version = f"{version}-{info['sha256'][:8]}"
    entry = {**info, "feed_version": version,
             "downloaded_at": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    prefix = version_prefix(version)
    store.put(static_key(version), data)
    for name, parquet in to_parquet(data).items():
        store.put(f"{prefix}{name}.parquet", parquet)
    store.put(f"{prefix}manifest.json", json.dumps(entry, indent=2).encode())
    index["versions"] = sorted(index["versions"] + [entry], key=lambda v: v["feed_version"])
    store.put(INDEX_KEY, json.dumps(index, indent=2).encode())
    log.info("archived GTFS %s (%d bytes)", version, info["size"])
    return {"status": "new", **entry}


# --- reading a version back (batch and streaming jobs) -------------------------------------------

def load_versions(store: Any) -> list[dict[str, Any]]:
    return json.loads(store.get(INDEX_KEY) or b'{"versions": []}')["versions"]


def version_for(store: Any, service_date: str) -> dict[str, Any] | None:
    return select_version(load_versions(store), service_date)


def _read_table(store: Any, feed_version: str, name: str, columns: list[str]) -> pa.Table:
    return pq.read_table(io.BytesIO(store.get(f"{version_prefix(feed_version)}{name}.parquet")), columns=columns)


def _schedule_from(feed_version: str, trips: pa.Table, stop_times: pa.Table,
                   trip_ids: Iterable[str] | None) -> StaticSchedule:
    if trip_ids is not None:
        wanted = pa.array(sorted(set(trip_ids)), pa.string())
        trips = trips.filter(pc.is_in(trips["trip_id"], value_set=wanted))
        stop_times = stop_times.filter(pc.is_in(stop_times["trip_id"], value_set=wanted))
    schedule = StaticSchedule(feed_version=feed_version)
    for r in trips.to_pylist():
        d = r["direction_id"]
        schedule.trips[r["trip_id"]] = Trip(r["route_id"], int(d) if d not in (None, "") else None, r["service_id"])
    for r in stop_times.to_pylist():
        if r["arrival_s"] is not None:
            schedule.stop_times.setdefault(r["trip_id"], {})[r["stop_sequence_i"]] = ScheduledStop(
                r["stop_id"], r["arrival_s"])
    return schedule


TRIP_COLUMNS = ["trip_id", "route_id", "direction_id", "service_id"]
STOP_TIME_COLUMNS = ["trip_id", "stop_sequence_i", "stop_id", "arrival_s"]


def load_schedule_parquet(store: Any, feed_version: str, trip_ids: Iterable[str] | None = None) -> StaticSchedule:
    """StaticSchedule from a stored version's Parquet, optionally only some trips."""
    return _schedule_from(feed_version, _read_table(store, feed_version, "trips", TRIP_COLUMNS),
                          _read_table(store, feed_version, "stop_times", STOP_TIME_COLUMNS), trip_ids)


class ScheduleCache:
    """Keeps static versions in memory (the speed layer joins every minute; re-reading 60 MB of
    Parquet each time would be too slow). Versions are picked per service date, newest valid first."""

    def __init__(self, store: Any):
        self.store = store
        self.versions = load_versions(store)
        self.tables: dict[str, dict[str, Any]] = {}

    def _version(self, service_date: str) -> str | None:
        v = select_version(self.versions, service_date)
        if v is None:
            self.versions = load_versions(self.store)  # a new version may have been archived since
            v = select_version(self.versions, service_date)
        return v["feed_version"] if v else None

    def _tables(self, version: str) -> dict[str, Any]:
        if version not in self.tables:
            stops = _read_table(self.store, version, "stops", ["stop_id", "stop_code"]).to_pylist()
            dirs = _read_table(self.store, version, "directions",
                               ["route_id", "direction_id", "direction_legacy"]).to_pylist()
            self.tables[version] = {
                "trips": _read_table(self.store, version, "trips", TRIP_COLUMNS),
                "stop_times": _read_table(self.store, version, "stop_times", STOP_TIME_COLUMNS),
                "stop_codes": {r["stop_code"]: r["stop_id"] for r in stops if r["stop_code"]},
                "directions": {(r["route_id"], (r["direction_legacy"] or "").upper()): int(r["direction_id"])
                               for r in dirs if r["direction_legacy"] and r["direction_id"] not in (None, "")},
            }
        return self.tables[version]

    def schedule(self, service_date: str, trip_ids: Iterable[str]) -> StaticSchedule:
        version = self._version(service_date)
        if version is None:
            return StaticSchedule(feed_version="unknown")
        t = self._tables(version)
        return _schedule_from(version, t["trips"], t["stop_times"], trip_ids)

    def stop_codes(self, service_date: str) -> dict[str, str]:
        version = self._version(service_date)
        return self._tables(version)["stop_codes"] if version else {}

    def directions(self, service_date: str) -> dict[tuple[str, str], int]:
        version = self._version(service_date)
        return self._tables(version)["directions"] if version else {}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default=STM_URL, help="URL or local zip path")
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--dir", help="local data lake root")
    where.add_argument("--bucket", help="S3 bucket")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    store = LocalStore(args.dir) if args.dir else S3Store(args.bucket)
    result = run(store, fetch(args.source))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

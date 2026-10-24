"""Load the parts of a static GTFS feed needed to compute delays.

`source` is the STM zip or a directory of .txt files (the test fixture). stop_times.txt is ~326 MB
unzipped, so pass `trip_ids` to keep only the trips you need; the full join belongs in Spark.
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from .gtfs_time import parse_gtfs_time


@dataclass(frozen=True, slots=True)
class ScheduledStop:
    stop_id: str
    arrival_s: int  # seconds after the service-day reference


@dataclass(frozen=True, slots=True)
class Trip:
    route_id: str
    direction_id: int | None
    service_id: str


@dataclass(slots=True)
class StaticSchedule:
    feed_version: str
    trips: dict[str, Trip] = field(default_factory=dict)
    # trip_id -> stop_sequence -> scheduled stop
    stop_times: dict[str, dict[int, ScheduledStop]] = field(default_factory=dict)


def _rows(source: Path, name: str) -> Iterator[dict[str, str]]:
    if source.is_dir():
        path = source / name
        if not path.exists():
            return
        with path.open(encoding="utf-8-sig", newline="") as f:
            yield from csv.DictReader(f)
    else:
        with zipfile.ZipFile(source) as z:
            if name not in z.namelist():
                return
            with z.open(name) as raw:
                yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""))


def read_feed_version(source: str | Path) -> str:
    for row in _rows(Path(source), "feed_info.txt"):
        return row.get("feed_version") or "unknown"
    return "unknown"


def load_schedule(source: str | Path, trip_ids: Iterable[str] | None = None) -> StaticSchedule:
    source = Path(source)
    wanted = set(trip_ids) if trip_ids is not None else None
    schedule = StaticSchedule(feed_version=read_feed_version(source))

    for row in _rows(source, "trips.txt"):
        tid = row["trip_id"]
        if wanted is None or tid in wanted:
            d = row.get("direction_id", "")
            schedule.trips[tid] = Trip(row["route_id"], int(d) if d != "" else None, row["service_id"])

    for row in _rows(source, "stop_times.txt"):
        tid = row["trip_id"]
        if wanted is not None and tid not in wanted:
            continue
        # arrival_time may be empty for non-timepoint stops; fall back to departure_time
        t = row.get("arrival_time") or row.get("departure_time")
        if not t:
            continue
        schedule.stop_times.setdefault(tid, {})[int(row["stop_sequence"])] = ScheduledStop(
            row["stop_id"], parse_gtfs_time(t)
        )
    return schedule


def load_stop_codes(source: str | Path) -> dict[str, str]:
    """stop_code -> stop_id (i3 alerts name stops by stop_code)."""
    return {r["stop_code"]: r["stop_id"] for r in _rows(Path(source), "stops.txt") if r.get("stop_code")}


def load_directions(source: str | Path) -> dict[tuple[str, str], int]:
    """(route_id, EAST|WEST|NORTH|SOUTH) -> direction_id, from STM's directions.txt."""
    out: dict[tuple[str, str], int] = {}
    for r in _rows(Path(source), "directions.txt"):
        legacy = (r.get("direction_legacy") or "").upper()
        if legacy and r.get("direction_id", "") != "":
            out[(r["route_id"], legacy)] = int(r["direction_id"])
    return out


def select_version(versions: Iterable[dict], service_date: str) -> dict | None:
    """Newest static version valid on service_date (YYYYMMDD), analysis D4.

    versions: entries of static/versions.json with feed_version, feed_start_date, feed_end_date.
    Versions overlap (one zip can span two schedule periods), so the newest one wins; STM's
    feed_version starts with its publication timestamp, so it sorts by age.
    """
    valid = [v for v in versions
             if (v.get("feed_start_date") or "0") <= service_date <= (v.get("feed_end_date") or "99999999")]
    return max(valid, key=lambda v: v["feed_version"], default=None)

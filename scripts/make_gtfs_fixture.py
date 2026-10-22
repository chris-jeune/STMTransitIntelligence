"""Cut a small static GTFS subset for tests, matching the realtime fixture.

Keeps only the routes given, and only the trips of those routes that appear in the trip-updates
fixture, so tests can join realtime to schedule without the 66 MB STM zip. No API calls.
stops.txt keeps the stops of those trips plus the stops that i3 alerts for those routes refer to
(read from sample_service_status.json next to the trip-updates file, when present).

    python scripts/make_gtfs_fixture.py <gtfs_stm.zip> tests/fixtures/sample_trip_updates.pb \
        tests/fixtures/gtfs_subset 13 202 470
"""

import csv
import io
import json
import sys
import zipfile
from pathlib import Path

from google.transit import gtfs_realtime_pb2


def main(zip_path: str, trip_updates: str, out_dir: str, *routes: str) -> None:
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(Path(trip_updates).read_bytes())
    trip_ids = {e.trip_update.trip.trip_id for e in feed.entity
                if e.HasField("trip_update") and e.trip_update.trip.route_id in routes}

    stop_codes: set[str] = set()
    i3 = Path(trip_updates).with_name("sample_service_status.json")
    if i3.exists():
        for alert in json.loads(i3.read_text(encoding="utf-8"))["alerts"]:
            entities = alert["informed_entities"]
            if any(e.get("route_short_name") in routes for e in entities):
                stop_codes |= {e["stop_code"] for e in entities if "stop_code" in e}
    with zipfile.ZipFile(zip_path) as z:
        with z.open("stop_times.txt") as raw:
            reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""))
            stop_ids = {r["stop_id"] for r in reader if r["trip_id"] in trip_ids}

    keep = {
        "feed_info.txt": lambda r: True,
        "routes.txt": lambda r: r["route_id"] in routes,
        "directions.txt": lambda r: r["route_id"] in routes,
        "trips.txt": lambda r: r["trip_id"] in trip_ids,
        "stop_times.txt": lambda r: r["trip_id"] in trip_ids,
        "stops.txt": lambda r: r["stop_id"] in stop_ids or r.get("stop_code") in stop_codes,
    }
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        for name, pred in keep.items():
            with z.open(name) as raw:
                reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""))
                rows = [r for r in reader if pred(r)]
            with (out / name).open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=reader.fieldnames, lineterminator="\n")
                w.writeheader()
                w.writerows(rows)
            print(f"{name}: {len(rows)} rows")
    print(f"{len(trip_ids)} realtime trips on routes {', '.join(routes)}")


if __name__ == "__main__":
    if len(sys.argv) < 5:
        sys.exit(__doc__)
    main(*sys.argv[1:])

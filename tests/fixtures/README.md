# fixtures

Real STM snapshots captured with `scripts/stm_test_feed.py` on Oct 14, 2026:

- `sample_trip_updates.pb` (protobuf, ~1 MB)
- `sample_vehicle_positions.pb` (protobuf, ~43 KB)
- `sample_service_status.json` (JSON, ~738 KB)

Copy the files saved by `stm_test_feed.py` here.

`gtfs_subset/` — static GTFS (version `20261007130000_26N`) cut down to routes 13, 202 and 470 and to their
25 trips in `sample_trip_updates.pb`, plus the stops that i3 alerts for those routes name (`stops.txt`),
made with `scripts/make_gtfs_fixture.py`. Covers cancelled trips
and skipped stops (13), a trip 66 min late (202) and a NO_DATA stop (470).

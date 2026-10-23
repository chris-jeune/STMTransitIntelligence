# scripts

Diagnostics for the STM feeds. Not part of the deployed service.

- `stm_test_feed.py` — polls all three STM feeds 3 times each (**9 requests**, counts against the daily quota),
  prints status, size, refresh behaviour and field coverage, and saves one sample of each feed.
- `inspect_pb.py` — full field inventory of saved protobuf snapshots, unknown-field check, and a complete
  decoded dump. **No API calls.**
  `python scripts/inspect_pb.py tests/fixtures/sample_trip_updates.pb tests/fixtures/sample_vehicle_positions.pb`
- `make_gtfs_fixture.py` — cuts `tests/fixtures/gtfs_subset/` from the STM GTFS zip: the given routes, and only
  their trips present in the trip-updates fixture. **No API calls.**
  `python scripts/make_gtfs_fixture.py <gtfs_stm.zip> tests/fixtures/sample_trip_updates.pb tests/fixtures/gtfs_subset 13 202 470`
- `measure_i3_changes.py` — polls i3 every minute for an hour (**60 requests**) and counts how many distinct
  versions appear, to choose the i3 polling interval (analysis D7).

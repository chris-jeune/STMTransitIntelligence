# scripts

Diagnostics for the STM feeds. Not part of the deployed service.

- `stm_test_feed.py` — polls all three STM feeds 3 times each (**9 requests**, counts against the daily quota),
  prints status, size, refresh behaviour and field coverage, and saves one sample of each feed.
- `inspect_pb.py` — full field inventory of saved protobuf snapshots, unknown-field check, and a complete
  decoded dump. **No API calls.**
  `python scripts/inspect_pb.py tests/fixtures/sample_trip_updates.pb tests/fixtures/sample_vehicle_positions.pb`

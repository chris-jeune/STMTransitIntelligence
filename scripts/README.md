# scripts

Diagnostics for the STM feeds, and the canary controller. Not part of the deployed service.

- `v2_eval.py` — runs the v2 agent with the real model on three mock routes and prints the tools it chose,
  tokens and seconds per request; exits 1 above 25 s. Used by `.github/workflows/v2-eval.yml`.
- `canary.py` — shifts the API Gateway stage canary (`set`, `rollback`, `status`), measures v2 against the
  criteria table over a window (`evaluate`: Lambda errors and p95 from CloudWatch, correctness by invoking v1
  and v2 with the same request and comparing every field but `explanation`, cost from duration × memory plus
  RequestLog model cost) and runs the whole 10 → 25 → 50 → 100% promotion with automatic rollback (`run`).
  Needs AWS credentials; `transit-api.yaml` deployed.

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

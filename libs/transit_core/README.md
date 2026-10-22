# transit_core — Owner: Christian (changes reviewed by Jeff)

Shared Python library used by the pipeline, v1 and v2.

- GTFS / GTFS-RT / i3 parsing and normalization
- Data schemas (StopObservation, LiveState, Alerts, ...)
- S3 and DynamoDB access
- **Metric formulas** (delay, on-time %, cancellation rate, reliability score)

v1 calls the metric functions directly; v2's agent tools wrap the same functions. This guarantees both
versions return identical numbers, which is what makes the canary correctness check meaningful.

## Install and modules (v0.1)

`python -m pip install -e libs/transit_core` (included in `requirements-dev.txt`). Pure Python; depends on
`gtfs-realtime-bindings`, `protobuf`, `tzdata`.

| Module | Contents |
|---|---|
| `schemas` | Dataclasses mirroring `docs/uml/03-data-model.puml`: StopObservation, LiveState, Baseline, SegmentDelay, Crowding, PredictionAccuracy, Anomaly, RouteSummary, Alert, RequestLog |
| `gtfs_time` | GTFS time parsing; service-day reference = noon minus 12 h (America/Montreal), correct on DST days |
| `gtfs_static` | Load trips + stop_times from the STM zip or a directory (optionally filtered by trip_id), stop_code → stop_id, directions |
| `i3` | i3 service status → Alerts: cause from French text, stop_code / compass direction mapping, synthetic alert key, resolution when an alert disappears, change hash for the poller |
| `gtfs_rt` | Parse trip updates (per-stop predictions, per-trip statuses) and vehicle positions |
| `observations` | Build StopObservations: last prediction per stop, pending stops held back, cancelled trips expanded to their scheduled stops, `JoinStats` counts of dropped rows |
| `service_metrics` | Delay propagation (segment deltas), headway regularity / bunching / excess wait time, crowding from vehicle positions, accuracy of STM's predictions by horizon |
| `live_state` | LiveState rows: fresh vehicle positions joined to their trip update for the live delay |
| `dynamo` | DynamoDB: records ↔ items (Decimal, omitted None/empty), batch put, get, query by route / sort-key prefix, `create_tables` for tests and DynamoDB Local |
| `s3` | Data lake keys (UTC partitions), raw batches as gzipped JSON Lines, upload / list / read |
| `metrics` | Delay, on-time window (−60 s / +300 s, team proposal), percentiles, MAD, `reliability_score` (% of stop visits served on time), `summarize` (Baselines fields), robust z-score and anomaly rule, `route_summaries` (7-day RouteSummary with weekly trend) |

All modules are pure Python; `dynamo` and `s3` take a boto3 resource / client, so tests use moto (no AWS needed).
Tests: `tests/transit_core/`.

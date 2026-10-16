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
| `schemas` | Dataclasses mirroring `docs/uml/03-data-model.puml`: StopObservation, LiveState, Baseline, Anomaly, RouteSummary, Alert, RequestLog |
| `gtfs_time` | GTFS time parsing; service-day reference = noon minus 12 h (America/Montreal), correct on DST days |
| `gtfs_static` | Load trips + stop_times from the STM zip or a directory, optionally filtered by trip_id |
| `gtfs_rt` | Parse trip updates into per-stop predictions and per-trip statuses |
| `observations` | Build StopObservations: last prediction per stop, pending stops held back, cancelled trips expanded to their scheduled stops, `JoinStats` counts of dropped rows |
| `metrics` | Delay, on-time window (−60 s / +300 s, team proposal), percentiles, `summarize` (Baselines fields) |

Not yet: vehicle positions / LiveState, i3 parsing, anomaly z-score, reliability score formula (undefined),
S3 / DynamoDB access. Tests: `tests/transit_core/`.

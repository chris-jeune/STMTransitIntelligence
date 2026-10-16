# transit_core — Owner: Christian (changes reviewed by Jeff)

Shared Python library used by the pipeline, v1 and v2.

- GTFS / GTFS-RT / i3 parsing and normalization
- Data schemas (StopObservation, LiveState, Alerts, ...)
- S3 and DynamoDB access
- **Metric formulas** (delay, on-time %, cancellation rate, reliability score)

v1 calls the metric functions directly; v2's agent tools wrap the same functions. This guarantees both
versions return identical numbers, which is what makes the canary correctness check meaningful.

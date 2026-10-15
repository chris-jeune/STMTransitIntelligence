# batch (batch layer) — Owner: Christian

Hourly PySpark job. Dedupes raw snapshots to one StopObservation per (trip_id, start_date, stop_sequence)
(last prediction before the stop drops out), writes curated Parquet, recomputes Baselines and RouteSummary.

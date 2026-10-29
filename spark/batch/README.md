# batch (batch layer) — Owner: Christian

`batch_job.py`, PySpark. Two stages:

- **`curate`, hourly** (previous UTC hour): raw → `curated/<dataset>/date=YYYY-MM-DD/hour=HH/` (Parquet,
  35-day lifecycle), overwriting the hour so re-runs give the same result.
  - `stop_observations`: stops that became final during the hour (`transit_core.observations.
    finalized_stop_observations`: a stop is final when it is missing from the first snapshot after its last
    appearance; each stop lands in exactly one hour, so hours never double count). Cancelled trips are
    expanded to their scheduled stops.
  - `prediction_errors`: STM's earlier predictions for those stops vs their final prediction (reads trip
    updates from 70 min before the hour).
  - `vehicle_occupancy`: fresh vehicle positions (≤ 2 min old).
- **`aggregate`, weekly**: curated → DynamoDB `Baselines`, `SegmentDelays`, `Crowding`, `PredictionAccuracy`
  (`--window-days`, default 56; curated data is kept 63 days) and `RouteSummary` (14 days). Weekly because every DynamoDB write is billed and
  Baselines / SegmentDelays reach ~1–2 M rows each at weekday × hour. Each Baselines row gets its anomaly
  reference: the cell if it has ≥ 30 samples, else the same hour pooled over the day type, else the day type's
  period. `--driver-writes` writes DynamoDB from the driver (small local runs; needed on Windows).

Spark only distributes work: rows are grouped by trip (or aggregate key) and handed to `transit_core`, so the
numbers equal v1's and v2's. Tests assert Spark output == pure `transit_core` output.

```
python spark/batch/batch_job.py curate --lake data [--hour 2026-10-22T03] [--writer pyarrow]
python spark/batch/batch_job.py aggregate --lake data --dry-run
```

`--lake s3a://<bucket>` on EC2 (needs `hadoop-aws` and an instance role). Requires Java 11 or 17 and
pyspark 3.5.9. On Windows, Spark can't list or write local directories without Hadoop's `winutils`: the job
lists local files itself, and `--writer pyarrow` writes curated data without Spark.

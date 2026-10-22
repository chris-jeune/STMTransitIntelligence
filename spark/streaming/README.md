# streaming (speed layer) — Owner: Christian

`streaming_job.py`. Spark Structured Streaming over `raw/` (1-minute trigger, checkpointed). Each
micro-batch goes to `SpeedLayer.process` (plain Python):

- **LiveState**: newest trip updates + newest vehicle positions → `transit_core.live_state`
- **Anomalies**: each live delay vs its Baselines row (route, current stop, weekday, hour) → robust z-score,
  flagged at |z| ≥ 3.5 (baselines cached for 6 h; they change daily)
- **Alerts**: newest i3 → `transit_core.i3`; new and resolved alerts are written, the full active set once a
  day (TTL refresh). Active alerts are reloaded from DynamoDB at start-up.

The static schedule stays in memory (`static_loader.ScheduleCache`). DynamoDB puts are idempotent, so a
replayed micro-batch rewrites the same rows.

```
python spark/streaming/streaming_job.py stream --lake s3a://<bucket> --checkpoint s3a://<bucket>/checkpoints/speed
python spark/streaming/streaming_job.py replay --lake data --dry-run     # local lake, no Spark
```

`replay` feeds a local lake through the same code minute by minute (development on Windows, where Spark's
file stream can't list directories; demos).

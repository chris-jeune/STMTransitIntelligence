# streaming (speed layer) — Owner: Christian

`streaming_job.py`. Spark Structured Streaming over a **local copy** of `raw/` (5-minute trigger, local
checkpoint). The poller runs with `SINK=both`: every batch goes to S3 (history, batch jobs) and to
`LOCAL_DIR` on the same machine, which the stream reads; processed local files are deleted
(`cleanSource`). Never point the stream or its checkpoint at S3: a file stream lists its whole source tree
each trigger and writes several checkpoint files per batch, which cost ~4 M S3 requests (~$25) a day at a
1-minute trigger (Oct 25–29, 2026). LiveState is therefore up to ~6 min old (TTL 10 min). Each
micro-batch goes to `SpeedLayer.process` (plain Python):

- **LiveState**: newest trip updates + newest vehicle positions → `transit_core.live_state`
- **Anomalies**: each live delay vs its Baselines row (route, current stop, weekday, hour) → robust z-score,
  flagged at |z| ≥ 3.5 (baselines cached for 6 h; they change daily)
- **Alerts**: newest i3 → `transit_core.i3`; new and resolved alerts are written, the full active set once a
  day (TTL refresh). Active alerts are reloaded from DynamoDB at start-up.

The static schedule stays in memory (`static_loader.ScheduleCache`). DynamoDB puts are idempotent, so a
replayed micro-batch rewrites the same rows.

```
python spark/streaming/streaming_job.py stream --lake s3a://<bucket> --raw /opt/stm/raw-local \
    --checkpoint /opt/stm/spark-checkpoints/speed      # --lake: static GTFS; --trigger "5 minutes"
python spark/streaming/streaming_job.py replay --lake data --dry-run     # local lake, no Spark
```

`replay` feeds a local lake through the same code minute by minute (development on Windows, where Spark's
file stream can't list directories; demos).

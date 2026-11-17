# poller — Owner: Christian (code); Anuli (container and EC2 deployment)

Polls STM and lands raw snapshots in S3. Nothing else. Code: `stm_poller/poller.py`.

- Trip updates and vehicle positions every 30 s, **back to back** (LiveState joins them); i3 every 15 min,
  1 min after each quarter hour, when STM refreshes it (measured) (~5,860 requests/day of 10,000)
- Skips unchanged snapshots (protobuf `header.timestamp`; i3 `transit_core.i3.content_hash`, which ignores
  the header)
- Writes one batch per feed every `BATCH_SECONDS` (default **60 s**) with `transit_core.s3`: `raw/feed=<feed>/date=YYYY-MM-DD/hour=HH/<first>-<last>.jsonl.gz` (UTC).
  A failed write keeps the batch and retries. `SINK=local | s3 | both`; on EC2 `both` also writes each batch
  to `LOCAL_DIR`, which the streaming job reads (a stream on S3 costs ~$25/day in requests). Local files are
  written to `.tmp` and renamed, so a reader never sees half a file. S3 gets the same 60-s batches.
  `S3_BATCH_SECONDS` (off on EC2) can buffer S3 uploads, e.g. one object per feed every 30 min, flushed on
  shutdown; it saves ~$0.60/month, but S3 then lags up to 30 min and `curate` must wait for it. `LOCAL_MAX_AGE_S` (3600 on
  EC2) deletes local batches older than that, so the folder can't fill the disk while spark-streaming is down.
- Daily request counter (Montreal date) with a safety cap, saved in `STATE_PATH` so restarts don't reset it.
  HTTP 429 → back off 30 / 60 / 120 s. HTTP 400 (our quota exhausted) → stop and probe once an hour
  (STM's reset time is unknown).

Run locally (from the repo root, after `pip install -r requirements-dev.txt`):

```
PYTHONPATH=services/poller SINK=local LOCAL_DIR=data python -m stm_poller
```

Against the project bucket from a laptop (credentials from `aws login`, profile `stm`):

```
AWS_PROFILE=stm PYTHONPATH=services/poller SINK=s3 S3_BUCKET=stm-transit-008638004445 python -m stm_poller
```

In Git Bash on Windows, prefix `MSYS_NO_PATHCONV=1` when passing `STM_API_KEY_PARAM`: Git Bash rewrites values
starting with `/` into Windows paths, and the lookup fails with ParameterNotFound.

Environment: `STM_API_KEY` (or `STM_API_KEY_PARAM=/transit/stm/api_key`, the SSM parameter, on EC2), `SINK` (`local` | `s3`),
`LOCAL_DIR`, `LOCAL_MAX_AGE_S`, `S3_BUCKET`, `RT_INTERVAL_S`, `I3_INTERVAL_S`, `BATCH_SECONDS`, `DAILY_CAP` (9500),
`STATE_PATH`, `MAX_RUNTIME_S` (development only). Dependencies: `requirements.txt` plus `libs/transit_core`.
SIGTERM (docker stop) flushes pending batches before exiting.

# poller — Owner: Christian (code); Anuli (container and EC2 deployment)

Polls STM and lands raw snapshots in S3. Nothing else.

- Trip updates and vehicle positions every 30 s, i3 every 15 min (~5,860 requests/day of 10,000)
- Skips unchanged snapshots (protobuf `header.timestamp`; i3 content hash excluding `header`)
- Gzips and uploads to `s3://<bucket>/raw/feed=<feed>/date=YYYY-MM-DD/hour=HH/` in ~10-minute batches
- Daily request counter with a safety cap; HTTP 429 → exponential backoff; HTTP 400 → pause until next day
- API key from SSM Parameter Store (EC2) or `.env` (local)

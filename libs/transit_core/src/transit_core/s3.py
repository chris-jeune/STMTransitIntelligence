"""S3 data lake layout and raw snapshot batches (CLAUDE.md "S3 layout").

raw/feed=<trip_updates|vehicle_positions|i3>/date=YYYY-MM-DD/hour=HH/<first>-<last>.jsonl.gz

- date/hour partitions are UTC, so the DST change never produces a duplicated hour.
- A batch is gzipped JSON Lines, one snapshot per line:
  {"feed": "trip_updates", "fetched_at": 1792028247, "payload_b64": "<raw response bytes>"}
  Spark reads gzipped JSON Lines natively (spark.read.json), and ~10-minute batches avoid
  the small-files problem; the payload is the unchanged response (protobuf or i3 JSON).
- Objects are immutable; S3 lifecycle rules delete raw/ after 2 days.
"""

from __future__ import annotations

import base64
import gzip
import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

FEEDS = ("trip_updates", "vehicle_positions", "i3")


@dataclass(frozen=True, slots=True)
class RawSnapshot:
    feed: str
    fetched_at: int  # epoch seconds, when the poller received it
    payload: bytes  # unchanged response body


def raw_prefix(feed: str, epoch: int) -> str:
    if feed not in FEEDS:
        raise ValueError(f"unknown feed {feed!r}")
    t = datetime.fromtimestamp(epoch, timezone.utc)
    return f"raw/feed={feed}/date={t:%Y-%m-%d}/hour={t:%H}/"


def raw_key(feed: str, snapshots: list[RawSnapshot]) -> str:
    """Key of a batch: partitioned by its first snapshot, named by its first and last fetch time."""
    first, last = snapshots[0].fetched_at, snapshots[-1].fetched_at
    return f"{raw_prefix(feed, first)}{first}-{last}.jsonl.gz"


def static_key(feed_version: str, name: str = "gtfs_stm.zip") -> str:
    return f"static/gtfs_version={feed_version}/{name}"


def encode_batch(snapshots: Iterable[RawSnapshot]) -> bytes:
    lines = (json.dumps({"feed": s.feed, "fetched_at": s.fetched_at,
                         "payload_b64": base64.b64encode(s.payload).decode("ascii")})
             for s in snapshots)
    return gzip.compress(("\n".join(lines) + "\n").encode("utf-8"))


def decode_batch(data: bytes) -> Iterator[RawSnapshot]:
    for line in gzip.decompress(data).decode("utf-8").splitlines():
        if line:
            d = json.loads(line)
            yield RawSnapshot(d["feed"], int(d["fetched_at"]), base64.b64decode(d["payload_b64"]))


def upload_batch(s3: Any, bucket: str, snapshots: list[RawSnapshot]) -> str:
    """Write one batch (all snapshots of the same feed). Returns its key."""
    if not snapshots:
        raise ValueError("empty batch")
    feeds = {s.feed for s in snapshots}
    if len(feeds) != 1:
        raise ValueError(f"a batch holds one feed, got {sorted(feeds)}")
    snapshots = sorted(snapshots, key=lambda s: s.fetched_at)
    key = raw_key(snapshots[0].feed, snapshots)
    s3.put_object(Bucket=bucket, Key=key, Body=encode_batch(snapshots),
                  ContentType="application/x-ndjson")
    return key


def list_raw_keys(s3: Any, bucket: str, feed: str, epoch: int) -> list[str]:
    """Batch keys in the UTC hour containing epoch."""
    keys: list[str] = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=raw_prefix(feed, epoch)):
        keys += [o["Key"] for o in page.get("Contents", [])]
    return sorted(keys)


def read_batch(s3: Any, bucket: str, key: str) -> list[RawSnapshot]:
    return list(decode_batch(s3.get_object(Bucket=bucket, Key=key)["Body"].read()))

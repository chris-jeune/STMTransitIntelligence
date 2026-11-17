"""STM poller: fetch the three feeds, skip unchanged snapshots, land raw batches (analysis D7, D8).

- Trip updates and vehicle positions every 30 s, fetched back to back (LiveState joins them), i3
  every 15 min: ~5,860 requests/day of STM's 10,000/day account quota.
- Unchanged snapshots are skipped: protobuf header.timestamp, i3 content hash (its header changes on
  every call).
- Quota: daily counter (Montreal date) with a safety cap, persisted so restarts don't reset it.
  HTTP 429 (STM's global limit) -> back off 30, 60, 120 s. HTTP 400 (our own quota exhausted) -> stop
  and probe once an hour (STM's reset time is unknown, so it is detected rather than assumed).
- Snapshots are batched per feed (BATCH_SECONDS, default 60 s)
  and written with transit_core.s3 to S3 or, for local development, to a directory with the same
  key layout. A failed write keeps the batch and retries on the next flush.
- SINK=both writes each batch to LOCAL_DIR (read by the streaming job) and buffers it for S3, which
  gets one object per feed every S3_BATCH_SECONDS (default BATCH_SECONDS, which EC2 uses). A batch of up
  to an hour still lands in the hour partition of its first snapshot, which curate's 70-minute
  look-back covers; curate must run after the last upload of its hour (e.g. :35 past the hour at 1800 s).
  LOCAL_MAX_AGE_S (3600 on EC2) prunes older local batches: the stream deletes what it processed, but
  while spark-streaming is down the folder would grow ~1.2 GB/day until the instance's disk is full.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from google.transit import gtfs_realtime_pb2

from transit_core.gtfs_time import MONTREAL
from transit_core.i3 import content_hash
from transit_core.s3 import RawSnapshot, encode_batch, raw_key, upload_batch

log = logging.getLogger("stm_poller")

URLS = {
    "trip_updates": "https://api.stm.info/pub/od/gtfs-rt/ic/v2/tripUpdates",
    "vehicle_positions": "https://api.stm.info/pub/od/gtfs-rt/ic/v2/vehiclePositions",
    "i3": "https://api.stm.info/pub/od/i3/v2/messages/etatservice",
}
BACKOFF_S = (30, 60, 120)
EXHAUSTED_PROBE_S = 3600


@dataclass
class Config:
    api_key: str
    sink: str = "local"  # local | s3 | both
    local_dir: str = "data"
    s3_bucket: str | None = None
    rt_interval_s: int = 30
    i3_interval_s: int = 900
    i3_offset_s: int = 60  # poll i3 this long after each 15-min boundary (when STM refreshes it)
    batch_seconds: int = 60
    s3_batch_seconds: int | None = None  # SINK=both: S3 upload interval (None = batch_seconds)
    local_max_age_s: int | None = None  # SINK=both: prune local batches older than this (None = keep)
    daily_cap: int = 9500
    state_path: str = "poller_state.json"
    timeout_s: int = 20

    @classmethod
    def from_env(cls) -> Config:
        key = os.environ.get("STM_API_KEY")
        if not key and os.environ.get("STM_API_KEY_PARAM"):  # SSM Parameter Store on EC2
            import boto3
            key = boto3.client("ssm").get_parameter(
                Name=os.environ["STM_API_KEY_PARAM"], WithDecryption=True)["Parameter"]["Value"]
        if not key:
            raise RuntimeError("set STM_API_KEY (local .env) or STM_API_KEY_PARAM (SSM parameter name)")
        env = os.environ.get
        return cls(
            api_key=key, sink=env("SINK", "local"), local_dir=env("LOCAL_DIR", "data"),
            s3_bucket=env("S3_BUCKET"), rt_interval_s=int(env("RT_INTERVAL_S", 30)),
            i3_interval_s=int(env("I3_INTERVAL_S", 900)), i3_offset_s=int(env("I3_OFFSET_S", 60)),
            batch_seconds=int(env("BATCH_SECONDS", 60)),
            s3_batch_seconds=int(env("S3_BATCH_SECONDS")) if env("S3_BATCH_SECONDS") else None,
            local_max_age_s=int(env("LOCAL_MAX_AGE_S")) if env("LOCAL_MAX_AGE_S") else None,
            daily_cap=int(env("DAILY_CAP", 9500)), state_path=env("STATE_PATH", "poller_state.json"),
        )


class DailyQuota:
    """Requests used today (Montreal date), the safety cap, and the 'own quota exhausted' state."""

    def __init__(self, cap: int, state_path: str | None = None, clock: Callable[[], float] = time.time):
        self.cap, self.state_path, self.clock = cap, state_path, clock
        self.day, self.used, self.exhausted_at = self._today(), 0, None
        if state_path and Path(state_path).exists():
            s = json.loads(Path(state_path).read_text())
            if s.get("day") == self.day:
                self.used, self.exhausted_at = s.get("used", 0), s.get("exhausted_at")

    def _today(self) -> str:
        return datetime.fromtimestamp(self.clock(), MONTREAL).strftime("%Y-%m-%d")

    def _roll(self) -> None:
        if self._today() != self.day:
            self.day, self.used = self._today(), 0  # keep exhausted_at: STM may reset at another hour

    def allow(self) -> bool:
        self._roll()
        if self.used >= self.cap:
            return False
        if self.exhausted_at is not None:
            return self.clock() - self.exhausted_at >= EXHAUSTED_PROBE_S  # one probe per hour
        return True

    def record(self, status: int) -> None:
        self._roll()
        self.used += 1
        if status == 400:
            self.exhausted_at = self.clock()
        elif status == 200:
            self.exhausted_at = None
        self._save()

    def _save(self) -> None:
        if self.state_path:
            Path(self.state_path).write_text(json.dumps(
                {"day": self.day, "used": self.used, "exhausted_at": self.exhausted_at}))


class LocalSink:
    """Writes batches under a directory with the S3 key layout (for development and Spark local)."""

    def __init__(self, root: str, max_age_s: float | None = None):
        self.root, self.max_age_s = Path(root), max_age_s

    def write(self, snapshots: list[RawSnapshot]) -> str:
        key = raw_key(snapshots[0].feed, snapshots)
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")  # write then rename: a reader never sees half a file
        tmp.write_bytes(encode_batch(snapshots))
        os.replace(tmp, path)
        if self.max_age_s is not None:
            try:
                self.prune(self.max_age_s)
            except OSError as e:  # the batch is written; pruning again next time is enough
                log.warning("pruning %s failed: %s", self.root, e)
        return key

    def prune(self, max_age_s: float, now: float | None = None) -> int:
        """Delete batches older than max_age_s (file mtime) and the hour folders they leave empty."""
        cutoff = (time.time() if now is None else now) - max_age_s
        removed = 0
        for f in (self.root / "raw").rglob("*.jsonl.gz"):
            if f.stat().st_mtime < cutoff:
                f.unlink(missing_ok=True)
                removed += 1
        for d in sorted((self.root / "raw").rglob("*"), key=lambda p: len(p.parts), reverse=True):
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
        return removed


class S3Sink:
    def __init__(self, bucket: str, s3: Any = None):
        self.bucket, self.s3, self.own_client = bucket, s3, s3 is None

    def write(self, snapshots: list[RawSnapshot]) -> str:
        if self.s3 is None:
            import boto3
            self.s3 = boto3.client("s3")
        try:
            return upload_batch(self.s3, self.bucket, snapshots)
        except Exception:
            if self.own_client:
                # a client keeps the credentials it started with: after an expired session is renewed
                # (aws login), only a new client picks up the new ones
                self.s3 = None
            raise


@dataclass
class Stats:
    stored: dict[str, int] = field(default_factory=lambda: dict.fromkeys(URLS, 0))
    unchanged: dict[str, int] = field(default_factory=lambda: dict.fromkeys(URLS, 0))
    errors: int = 0
    batches: int = 0
    write_failures: int = 0


class Poller:
    def __init__(self, config: Config, sink: Any, session: Any = None,
                 clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep):
        if session is None:
            import requests
            session = requests.Session()
        self.config, self.sink, self.session, self.clock, self.sleep = config, sink, session, clock, sleep
        self.quota = DailyQuota(config.daily_cap, config.state_path, clock)
        self.stats = Stats()
        self.last_version: dict[str, Any] = {}
        self.backoff_until: dict[str, float] = {}
        self.backoff_step: dict[str, int] = {}
        self.pending: dict[str, list[RawSnapshot]] = {f: [] for f in URLS}
        self.batch_started: dict[str, float | None] = dict.fromkeys(URLS)
        self.next_rt = self.next_i3 = clock()

    # --- one feed ---

    def fetch(self, feed: str) -> bytes | None:
        now = self.clock()
        if now < self.backoff_until.get(feed, 0) or not self.quota.allow():
            return None
        try:
            r = self.session.get(URLS[feed], headers={"apikey": self.config.api_key},
                                 timeout=self.config.timeout_s)
        except Exception as e:  # network errors: try again next cycle
            self.stats.errors += 1
            log.warning("fetch %s failed: %s", feed, e)
            return None
        self.quota.record(r.status_code)
        if r.status_code == 200:
            self.backoff_step[feed] = 0
            return r.content
        self.stats.errors += 1
        if r.status_code == 429:
            step = self.backoff_step.get(feed, 0)
            self.backoff_until[feed] = now + BACKOFF_S[min(step, len(BACKOFF_S) - 1)]
            self.backoff_step[feed] = step + 1
            log.warning("%s: HTTP 429 (STM global limit), backing off %ss", feed, self.backoff_until[feed] - now)
        elif r.status_code == 400:
            log.error("HTTP 400: our daily STM quota is exhausted; probing once an hour")
        else:
            log.warning("%s: HTTP %s", feed, r.status_code)
        return None

    def version(self, feed: str, payload: bytes) -> Any:
        if feed == "i3":
            return content_hash(json.loads(payload))
        msg = gtfs_realtime_pb2.FeedMessage()
        msg.ParseFromString(payload)
        return msg.header.timestamp

    def poll(self, feed: str) -> bool:
        """Fetch one feed and queue it if it changed. Returns True when a snapshot was queued."""
        now = self.clock()
        payload = self.fetch(feed)
        if payload is None:
            return False
        try:
            v = self.version(feed, payload)
        except Exception as e:  # malformed response: count it, don't store it
            self.stats.errors += 1
            log.warning("%s: unreadable payload: %s", feed, e)
            return False
        if v == self.last_version.get(feed):
            self.stats.unchanged[feed] += 1
            return False
        self.last_version[feed] = v
        self.pending[feed].append(RawSnapshot(feed, int(now), payload))
        if self.batch_started[feed] is None:
            self.batch_started[feed] = now
        self.stats.stored[feed] += 1
        return True

    # --- batching ---

    def flush(self, force: bool = False) -> None:
        now = self.clock()
        for feed, snaps in self.pending.items():
            started = self.batch_started[feed]
            if not snaps or (not force and now - started < self.config.batch_seconds):
                continue
            try:
                key = self.sink.write(snaps)
            except Exception as e:  # keep the batch; retry on the next flush
                self.stats.write_failures += 1
                log.error("writing %d %s snapshots failed (kept for retry): %s", len(snaps), feed, e)
                continue
            log.info("wrote %s (%d snapshots)", key, len(snaps))
            self.stats.batches += 1
            self.pending[feed], self.batch_started[feed] = [], None

    # --- schedule ---

    def run_once(self) -> None:
        now = self.clock()
        if now >= self.next_rt:
            self.poll("trip_updates")
            self.poll("vehicle_positions")  # right after: LiveState joins the two
            self.next_rt = max(self.next_rt + self.config.rt_interval_s, now + 1)
        if now >= self.next_i3:
            self.poll("i3")
            # STM regenerates i3 on the quarter hour (measured Oct 21): poll just after each refresh
            # instead of up to 15 min after it
            step = self.config.i3_interval_s
            self.next_i3 = now - now % step + step + self.config.i3_offset_s
        self.flush()

    def run(self, should_stop: Callable[[], bool] = lambda: False) -> None:
        log.info("polling: rt every %ss, i3 every %ss, batches every %ss, cap %d/day",
                 self.config.rt_interval_s, self.config.i3_interval_s, self.config.batch_seconds,
                 self.config.daily_cap)
        try:
            while not should_stop():
                self.run_once()
                wake = min(self.next_rt, self.next_i3)
                self.sleep(max(0.0, min(wake - self.clock(), 5.0)))
        finally:
            self.flush(force=True)
            if hasattr(self.sink, "close"):
                self.sink.close()
            log.info("stopped; requests today %d, stored %s, unchanged %s, errors %d",
                     self.quota.used, self.stats.stored, self.stats.unchanged, self.stats.errors)


class TeeSink:
    """Writes every batch to several sinks (e.g. S3 for history plus a local lake for laptop jobs).
    A failure in any of them fails the write, so the batch is kept and retried everywhere."""

    def __init__(self, *sinks: Any):
        self.sinks = sinks

    def write(self, snapshots: list[RawSnapshot]) -> str:
        return [s.write(snapshots) for s in self.sinks][0]

    def close(self) -> None:
        for s in self.sinks:
            if hasattr(s, "close"):
                s.close()


class SlowSink:
    """Buffers batches per feed and writes them to `inner` as one batch once the oldest is `seconds`
    old (fewer, larger S3 objects). A failed write is logged and retried on the next batch, never
    raised: raising would make the poller resend batches this sink already holds."""

    def __init__(self, inner: Any, seconds: int, clock: Callable[[], float] = time.time):
        self.inner, self.seconds, self.clock = inner, seconds, clock
        self.held: dict[str, list[RawSnapshot]] = {}
        self.since: dict[str, float] = {}

    def write(self, snapshots: list[RawSnapshot]) -> str:
        feed = snapshots[0].feed
        self.held.setdefault(feed, []).extend(snapshots)
        self.since.setdefault(feed, self.clock())
        self._send(force=False)
        return f"held {feed} ({len(self.held.get(feed, []))} snapshots)"

    def close(self) -> None:
        self._send(force=True)

    def _send(self, force: bool) -> None:
        for feed in list(self.held):
            if not force and self.clock() - self.since[feed] < self.seconds:
                continue
            try:
                key = self.inner.write(sorted(self.held[feed], key=lambda s: s.fetched_at))
            except Exception as e:
                log.warning("S3 write of %d %s snapshots failed, retrying later: %s", len(self.held[feed]), feed, e)
                continue
            log.info("uploaded %s (%d snapshots)", key, len(self.held[feed]))
            del self.held[feed], self.since[feed]


def make_sink(config: Config) -> Any:
    if config.sink in ("s3", "both"):
        if not config.s3_bucket:
            raise RuntimeError(f"SINK={config.sink} needs S3_BUCKET")
        s3 = S3Sink(config.s3_bucket)
        if config.sink == "s3":
            return s3
        slow = config.s3_batch_seconds and config.s3_batch_seconds > config.batch_seconds
        return TeeSink(LocalSink(config.local_dir, config.local_max_age_s), SlowSink(s3, config.s3_batch_seconds) if slow else s3)
    return LocalSink(config.local_dir)

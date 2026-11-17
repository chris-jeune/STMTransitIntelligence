"""Speed layer: Spark Structured Streaming over a local copy of raw/ (5-minute trigger, local checkpoint).

The poller writes every batch to S3 (history) and to a local folder on the same machine (SINK=both).
The stream reads only the local copy and keeps its checkpoint on local disk: a file stream lists its
whole source tree on every trigger and writes several checkpoint files per batch, which on S3 cost
~4 M requests (~$25) a day at a 1-minute trigger. Processed local files are deleted (cleanSource).

Each micro-batch holds the raw batches the poller wrote since the previous trigger. foreachBatch
hands their snapshots to SpeedLayer.process (plain Python, testable without Spark):
  LiveState  newest trip updates + newest vehicle positions -> transit_core.live_state
  Anomalies  each live delay vs its Baselines row (route, current stop, weekday, hour), robust z-score
  Alerts     newest i3 snapshot -> transit_core.i3; alerts gone since the previous one are resolved
The checkpoint gives exactly-once input; DynamoDB puts are idempotent (same key, same item), so a
replayed micro-batch rewrites the same rows.

    python spark/streaming/streaming_job.py stream --lake s3a://<bucket> --raw /opt/stm/raw-local \\
        --checkpoint /opt/stm/spark-checkpoints/speed
    python spark/streaming/streaming_job.py replay --lake data [--dry-run]   # local lake, no Spark
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "static_gtfs"))
import static_loader  # noqa: E402

from transit_core.gtfs_rt import parse_trip_updates, parse_vehicle_positions  # noqa: E402
from transit_core.gtfs_time import MONTREAL, local_weekday_hour  # noqa: E402
from transit_core.i3 import parse_alerts, resolve_alerts  # noqa: E402
from transit_core.live_state import build_live_state  # noqa: E402
from transit_core.metrics import ANOMALY_Z, anomaly_reference, robust_z_score  # noqa: E402
from transit_core.s3 import RawSnapshot, decode_batch  # noqa: E402
from transit_core.schemas import Alert, Anomaly, Baseline  # noqa: E402

log = logging.getLogger("streaming_job")

ANOMALY_TTL_S = 7 * 86400
BASELINE_CACHE_S = 6 * 3600  # baselines are recomputed daily
ALERT_REFRESH_S = 86400  # rewrite every active alert once a day so its TTL keeps moving


def _iso(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Counts:
    live: int = 0
    anomalies: int = 0
    alerts_written: int = 0
    alerts_resolved: int = 0


@dataclass
class SpeedLayer:
    dynamo: Any  # transit_core.dynamo.Dynamo, or None for a dry run
    schedules: Any  # static_loader.ScheduleCache
    active_alerts: dict[tuple[str, str], Alert] = field(default_factory=dict)
    last_alert_refresh: float = 0.0
    baselines: dict[tuple, tuple[float, Baseline | None]] = field(default_factory=dict)

    @classmethod
    def start(cls, dynamo: Any, store: Any) -> SpeedLayer:
        layer = cls(dynamo, static_loader.ScheduleCache(store))
        if dynamo is not None:  # resume alert resolution where the previous run stopped
            layer.active_alerts = {(a.route_short_name, a.alert_key): a
                                   for a in dynamo.scan("Alerts") if a.status == "active"}
        return layer

    def _put(self, table: str, records: list[Any]) -> None:
        if self.dynamo is not None and records:
            self.dynamo.put(table, records)

    def baseline(self, route_id: str, stop_id: str, weekday: int, hour: int, now: float) -> Baseline | None:
        key = (route_id, stop_id, weekday, hour)
        cached = self.baselines.get(key)
        if cached is None or now - cached[0] > BASELINE_CACHE_S:
            b = self.dynamo.get("Baselines", route_id, f"{stop_id}#{weekday}#{hour}") if self.dynamo else None
            cached = (now, b)
            self.baselines[key] = cached
        return cached[1]

    def process(self, snapshots: list[RawSnapshot], now: float | None = None) -> Counts:
        now = time.time() if now is None else now
        counts = Counts()
        newest = {}
        for s in snapshots:
            if s.feed not in newest or s.fetched_at > newest[s.feed].fetched_at:
                newest[s.feed] = s
        if "trip_updates" in newest and "vehicle_positions" in newest:
            self._live(newest["trip_updates"], newest["vehicle_positions"], now, counts)
        if "i3" in newest:
            self._alerts(newest["i3"], now, counts)
        return counts

    def _live(self, tu_raw: RawSnapshot, vp_raw: RawSnapshot, now: float, counts: Counts) -> None:
        tu, vp = parse_trip_updates(tu_raw.payload), parse_vehicle_positions(vp_raw.payload)
        dates = {t.start_date for t in tu.trips} or {datetime.fromtimestamp(now, MONTREAL).strftime("%Y%m%d")}
        trip_ids = {v.trip_id for v in vp.vehicles}
        schedule = self.schedules.schedule(max(dates), trip_ids)  # one version covers today's trips
        rows, stats = build_live_state(vp, tu, schedule)
        self._put("LiveState", rows)
        counts.live = len(rows)

        anomalies = []
        for r in rows:
            if r.delay_s is None:
                continue
            weekday, hour = local_weekday_hour(int(now))
            b = self.baseline(r.route_id, r.current_stop_id, weekday, hour, now)
            ref = anomaly_reference(b) if b is not None else None
            if ref is None:
                continue
            median, mad, scope = ref
            z = robust_z_score(r.delay_s, median, mad)
            if abs(z) >= ANOMALY_Z:
                minute = int(now) - int(now) % 60
                anomalies.append(Anomaly(r.route_id, _iso(minute), r.current_stop_id, r.delay_s,
                                         median, round(z, 2), minute + ANOMALY_TTL_S, scope))
        self._put("Anomalies", anomalies)
        counts.anomalies = len(anomalies)

    def _alerts(self, i3_raw: RawSnapshot, now: float, counts: Counts) -> None:
        today = datetime.fromtimestamp(now, MONTREAL).strftime("%Y%m%d")
        alerts, _ = parse_alerts(json.loads(i3_raw.payload), self.schedules.stop_codes(today),
                                 self.schedules.directions(today), observed_at=i3_raw.fetched_at)
        resolved = resolve_alerts(self.active_alerts.values(), alerts, int(now))
        refresh = now - self.last_alert_refresh >= ALERT_REFRESH_S
        changed = [a for a in alerts if refresh or (a.route_short_name, a.alert_key) not in self.active_alerts]
        self._put("Alerts", changed + resolved)
        if refresh:
            self.last_alert_refresh = now
        self.active_alerts = {(a.route_short_name, a.alert_key): a for a in alerts}
        counts.alerts_written, counts.alerts_resolved = len(changed), len(resolved)


# --- Spark Structured Streaming --------------------------------------------------------------------

def stream(raw_dir: str, checkpoint: str, layer: SpeedLayer, trigger: str = "5 minutes") -> Any:
    """raw_dir: the local folder the poller mirrors raw batches into (its LOCAL_DIR)."""
    if any(p.startswith(("s3a://", "s3://")) for p in (raw_dir, checkpoint)):
        raise ValueError("stream source and checkpoint must be local paths, not S3 (request cost)")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "batch"))
    from batch_job import RAW_SCHEMA, get_spark
    from pyspark.sql import functions as F
    import base64

    spark = get_spark("streaming_job")
    # the poller prunes old local batches (LOCAL_MAX_AGE_S): one listed but pruned before it is read must
    # not fail the micro-batch
    spark.conf.set("spark.sql.files.ignoreMissingFiles", "true")
    raw = (spark.readStream.schema(RAW_SCHEMA).option("cleanSource", "delete")  # S3 keeps the history
           .json(f"{Path(raw_dir).resolve().as_uri()}/raw/*/*/*/*.jsonl.gz"))

    def handle(df, batch_id):
        # SpeedLayer.process only uses the newest snapshot per feed, so reduce in Spark and
        # collect at most one row per feed; collecting a backlog of payloads OOMs the driver.
        newest = (df.groupBy("feed")
                    .agg(F.max_by("payload_b64", "fetched_at").alias("payload_b64"),
                         F.max("fetched_at").alias("fetched_at"))
                    .collect())
        snaps = [RawSnapshot(r.feed, int(r.fetched_at), base64.b64decode(r.payload_b64)) for r in newest]
        c = layer.process(snaps)
        log.info("batch %s: %d feeds, %s", batch_id, len(snaps), c)

    return (raw.writeStream.foreachBatch(handle).option("checkpointLocation", checkpoint)
            .trigger(processingTime=trigger).start())


# --- local replay (development, demos; no Spark) ---------------------------------------------------

def replay(lake: str, layer: SpeedLayer) -> Counts:
    """Feed a local lake's raw batches through the speed layer in fetch order, one minute at a time."""
    snaps = sorted((s for f in Path(lake, "raw").rglob("*.jsonl.gz") for s in decode_batch(f.read_bytes())),
                   key=lambda s: s.fetched_at)
    total = Counts()
    minute: list[RawSnapshot] = []
    for s in snaps + [None]:
        if minute and (s is None or s.fetched_at // 60 != minute[0].fetched_at // 60):
            c = layer.process(minute, now=minute[-1].fetched_at)
            total.live, total.anomalies = c.live, total.anomalies + c.anomalies
            total.alerts_written += c.alerts_written
            total.alerts_resolved += c.alerts_resolved
            minute = []
        if s is not None:
            minute.append(s)
    return total


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=["stream", "replay"])
    parser.add_argument("--lake", required=True)
    parser.add_argument("--raw", help="stream: local folder the poller mirrors raw/ into (SINK=both, LOCAL_DIR)")
    parser.add_argument("--checkpoint", help="stream: local checkpoint folder")
    parser.add_argument("--trigger", default="5 minutes", help="stream: micro-batch interval (default 5 minutes)")
    parser.add_argument("--dry-run", action="store_true", help="replay: compute, don't write DynamoDB")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    from transit_core.dynamo import Dynamo
    dynamo = None if args.dry_run else Dynamo()
    store = (static_loader.S3Store(args.lake[len("s3a://"):].split("/", 1)[0]) if args.lake.startswith("s3a://")
             else static_loader.LocalStore(args.lake))
    layer = SpeedLayer.start(dynamo, store)
    if args.mode == "replay":
        print(replay(args.lake, layer))
    else:
        if not args.raw or not args.checkpoint:
            parser.error("stream needs --raw and --checkpoint (local paths)")
        stream(args.raw, args.checkpoint, layer, args.trigger).awaitTermination()


if __name__ == "__main__":
    main()

"""Batch layer (PySpark): raw snapshots -> curated Parquet (hourly) -> DynamoDB aggregates (daily).

curate (hourly, for the previous UTC hour H)
  Reads trip updates from H - 70 min to the end of H (70 min: STM predicts up to an hour ahead, and
  prediction accuracy needs those early predictions) and vehicle positions of H, then writes three
  curated datasets under curated/<name>/date=YYYY-MM-DD/hour=HH/ (UTC of H), overwriting that
  partition so a re-run gives the same result:
    stop_observations   stops that became final during H (transit_core finalized_stop_observations:
                        each stop lands in exactly one hour, so hours never double count)
    prediction_errors   STM's earlier predictions for those stops vs their final prediction
    vehicle_occupancy   fresh vehicle positions (<= 2 min old), one row per reading
aggregate (weekly)
  Recomputes Baselines, SegmentDelays, Crowding, PredictionAccuracy (last --window-days, default 56) and
  RouteSummary (last 14 days) from curated data and writes them to DynamoDB. Weekly: Baselines and
  SegmentDelays reach ~1-2 M rows each at weekday x hour and every item written is billed; a 56-day
  baseline barely moves in a week. Each Baselines row also carries its anomaly reference: the cell
  itself when it has >= 30 samples, else the same hour pooled over the day type, else the day type's
  period (transit_core.metrics.anomaly_reference).

Spark only distributes the work: rows are grouped by trip (or by aggregate key) and each group is
handed to the transit_core functions, so the numbers are identical to v1 / v2 (canary correctness).

    python spark/batch/batch_job.py curate --lake data [--hour 2026-10-22T03] [--writer pyarrow]
    python spark/batch/batch_job.py aggregate --lake data [--dry-run]
    (--lake s3a://<bucket> on EC2)
"""

from __future__ import annotations

import argparse
import base64
import dataclasses
import json
import logging
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql import types as T

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "static_gtfs"))
import static_loader  # noqa: E402

from transit_core import gtfs_rt  # noqa: E402
from transit_core.gtfs_rt import StopTimePrediction, TripStatus, TripUpdatesSnapshot  # noqa: E402
from transit_core.gtfs_static import ScheduledStop, StaticSchedule, Trip, select_version  # noqa: E402
from transit_core.gtfs_time import PERIODS, local_weekday_hour  # noqa: E402
from transit_core.metrics import (MIN_BASELINE_SAMPLES, median_absolute_deviation, percentile,  # noqa: E402
                                  route_summaries, summarize)
from transit_core.observations import finalized_stop_observations  # noqa: E402
from transit_core.s3 import raw_prefix  # noqa: E402
from transit_core.schemas import Baseline, Crowding, PredictionAccuracy, RouteSummary, SegmentDelay, StopObservation  # noqa: E402
from transit_core.service_metrics import (accuracy_summary, crowding_summary, fresh_positions,  # noqa: E402
                                          headway_summary, prediction_errors, segment_deltas, summarize_segment)

log = logging.getLogger("batch_job")

HOUR = 3600
TU_LOOKBACK_S = 70 * 60
BASELINE_DAYS = 56  # with the pooled fallback: 88% of cells use their own stats (28 days: 36%)
SUMMARY_DAYS = 14
WINDOW_LABEL = f"last {BASELINE_DAYS} days"

RAW_SCHEMA = T.StructType([T.StructField("feed", T.StringType()), T.StructField("fetched_at", T.LongType()),
                           T.StructField("payload_b64", T.StringType())])
# exploded trip updates (kind = stop | trip) and schedule rows (kind = sched) share one schema
GROUP_SCHEMA = T.StructType([T.StructField(n, t) for n, t in [
    ("kind", T.StringType()), ("feed_ts", T.LongType()), ("trip_id", T.StringType()),
    ("start_date", T.StringType()), ("route_id", T.StringType()), ("direction_id", T.IntegerType()),
    ("stop_id", T.StringType()), ("stop_sequence", T.IntegerType()), ("predicted", T.LongType()),
    ("rel", T.StringType()), ("observed_at", T.LongType()), ("arrival_s", T.IntegerType()),
    ("feed_version", T.StringType())]])
OBS_SCHEMA = T.StructType([T.StructField(n, t) for n, t in [
    ("start_date", T.StringType()), ("trip_id", T.StringType()), ("route_id", T.StringType()),
    ("direction_id", T.IntegerType()), ("stop_id", T.StringType()), ("stop_sequence", T.IntegerType()),
    ("scheduled_arrival", T.LongType()), ("final_predicted_arrival", T.LongType()), ("delay_s", T.LongType()),
    ("schedule_relationship", T.StringType()), ("gtfs_version", T.StringType()), ("weekday", T.IntegerType()),
    ("hour", T.IntegerType())]])
ERR_SCHEMA = T.StructType([T.StructField("route_id", T.StringType()), T.StructField("horizon", T.StringType()),
                           T.StructField("error_s", T.LongType())])
OCC_SCHEMA = T.StructType([T.StructField(n, t) for n, t in [
    ("route_id", T.StringType()), ("direction_id", T.IntegerType()), ("vehicle_id", T.StringType()),
    ("timestamp", T.LongType()), ("occupancy_status", T.StringType()), ("weekday", T.IntegerType()),
    ("hour", T.IntegerType())]])
OBS_FIELDS = [f.name for f in OBS_SCHEMA]
_ARROW = {T.StringType: pa.string(), T.LongType: pa.int64(), T.IntegerType: pa.int32(), T.DoubleType: pa.float64()}


def get_spark(app: str = "batch_job", master: str | None = None) -> SparkSession:
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
    # Python workers unpickle functions defined in these modules: they must be importable there too
    here = Path(__file__).resolve().parent
    extra = [str(here), str(here.parent / "static_gtfs"), str(here.parent / "streaming")]
    current = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p]
    os.environ["PYTHONPATH"] = os.pathsep.join(dict.fromkeys(extra + current))
    builder = (
        SparkSession.builder
        .appName(app)
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.execution.arrow.pyspark.enabled", "true")
        .config("spark.sql.shuffle.partitions", os.environ.get("SHUFFLE_PARTITIONS", "8"))
        .config("spark.default.parallelism", "2")
        .config("spark.sql.files.maxPartitionBytes", "134217728")
        .config("spark.ui.enabled", "false")
    )
    if master or not os.environ.get("SPARK_MASTER"):
        builder = builder.master(master or "local[2]")
    return builder.getOrCreate()


def _int(x: Any) -> int | None:
    return None if x is None or pd.isna(x) else int(x)


def _store(lake: str) -> Any:
    if lake.startswith("s3a://"):
        return static_loader.S3Store(lake[len("s3a://"):].split("/", 1)[0])
    return static_loader.LocalStore(lake)


# --- reading raw ---------------------------------------------------------------------------------

def raw_paths(lake: str, feed: str, start: int, end: int) -> list[str]:
    """Hour directories overlapping [start, end) on S3; on a local lake, the batch files themselves
    (Spark lists local directories through Hadoop's native I/O, which Windows lacks without winutils)."""
    paths = []
    for h in range(start - start % HOUR, end, HOUR):
        prefix = raw_prefix(feed, h)
        if lake.startswith("s3a://"):
            import boto3
            bucket = lake[len("s3a://"):].split("/", 1)[0]
            if boto3.client("s3").list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=1).get("KeyCount"):
                paths.append(f"{lake.rstrip('/')}/{prefix}")
        else:
            paths += sorted(str(p) for p in (Path(lake) / prefix).glob("*.jsonl.gz"))
    return paths


def read_raw(spark: SparkSession, lake: str, feed: str, start: int, end: int) -> DataFrame:
    paths = raw_paths(lake, feed, start, end)
    if not paths:
        return spark.createDataFrame([], RAW_SCHEMA)
    return (spark.read.schema(RAW_SCHEMA).json(paths)
            .where((F.col("fetched_at") >= start) & (F.col("fetched_at") < end)))


def explode_trip_updates(raw: DataFrame) -> DataFrame:
    def rows(r):
        snap = gtfs_rt.parse_trip_updates(base64.b64decode(r.payload_b64))
        ft = snap.feed_timestamp
        for t in snap.trips:
            yield ("trip", ft, t.trip_id, t.start_date, t.route_id, t.direction_id, None, None, None,
                   t.schedule_relationship, t.observed_at, None, None)
        for p in snap.predictions:
            yield ("stop", ft, p.trip_id, p.start_date, p.route_id, p.direction_id, p.stop_id, p.stop_sequence,
                   p.predicted_arrival, p.schedule_relationship, p.observed_at, None, None)

    df = raw.rdd.flatMap(rows).toDF(GROUP_SCHEMA)
    # the same snapshot stored twice (e.g. a poller restart) must not count twice
    return df.dropDuplicates(["kind", "feed_ts", "trip_id", "start_date", "stop_sequence"])


def schedule_rows(spark: SparkSession, store: Any, keys: DataFrame) -> DataFrame:
    """stop_times of the static version valid on each start_date (newest wins), as kind='sched' rows."""
    versions = static_loader.load_versions(store)
    by_version: dict[str, list[str]] = defaultdict(list)
    for (d,) in keys.select("start_date").distinct().collect():
        v = select_version(versions, d)
        if v is not None:
            by_version[v["feed_version"]].append(d)
    parts = []
    for version, dates in by_version.items():
        prefix = static_loader.version_prefix(version)
        st = spark.read.parquet(store.path(f"{prefix}stop_times.parquet")).select(
            "trip_id", F.col("stop_sequence_i").alias("stop_sequence"), "stop_id", "arrival_s")
        trips = spark.read.parquet(store.path(f"{prefix}trips.parquet")).select(
            "trip_id", "route_id", F.col("direction_id").cast("int").alias("direction_id"))
        k = keys.where(F.col("start_date").isin(dates))
        parts.append(k.join(st, "trip_id").join(trips, "trip_id", "left").select(
            F.lit("sched").alias("kind"), F.lit(None).cast("long").alias("feed_ts"), "trip_id", "start_date",
            "route_id", "direction_id", "stop_id", "stop_sequence", F.lit(None).cast("long").alias("predicted"),
            F.lit(None).cast("string").alias("rel"), F.lit(None).cast("long").alias("observed_at"),
            "arrival_s", F.lit(version).alias("feed_version")))
    if not parts:
        return spark.createDataFrame([], GROUP_SCHEMA)
    out = parts[0]
    for p in parts[1:]:
        out = out.unionByName(p)
    return out


# --- per-trip group -> transit_core ---------------------------------------------------------------

def _group_inputs(pdf: pd.DataFrame) -> tuple[list[TripUpdatesSnapshot], StaticSchedule]:
    sched = pdf[pdf["kind"] == "sched"]
    schedule = StaticSchedule(feed_version=str(sched["feed_version"].iloc[0]) if len(sched) else "unknown")
    for r in sched.itertuples(index=False):
        schedule.stop_times.setdefault(r.trip_id, {})[int(r.stop_sequence)] = ScheduledStop(r.stop_id, int(r.arrival_s))
        schedule.trips[r.trip_id] = Trip(r.route_id, _int(r.direction_id), "")
    snaps: dict[int, TripUpdatesSnapshot] = {}
    for r in pdf[pdf["kind"] != "sched"].itertuples(index=False):
        ft = int(r.feed_ts)
        s = snaps.setdefault(ft, TripUpdatesSnapshot(ft, [], []))
        if r.kind == "trip":
            s.trips.append(TripStatus(r.trip_id, r.start_date, r.route_id, _int(r.direction_id), r.rel,
                                      int(r.observed_at)))
        else:
            s.predictions.append(StopTimePrediction(r.trip_id, r.start_date, r.route_id, _int(r.direction_id),
                                                    r.stop_id, int(r.stop_sequence), _int(r.predicted), r.rel,
                                                    int(r.observed_at)))
    return list(snaps.values()), schedule


def _obs_frame(rows: list[StopObservation]) -> pd.DataFrame:
    df = pd.DataFrame([dataclasses.astuple(o) for o in rows], columns=OBS_FIELDS)
    for c in ("direction_id", "final_predicted_arrival", "delay_s"):
        df[c] = df[c].astype("Int64")
    return df


def observations_fn(window: tuple[int, int], feed_times: list[int]):
    def fn(pdf: pd.DataFrame) -> pd.DataFrame:
        snapshots, schedule = _group_inputs(pdf)
        rows, _ = finalized_stop_observations(snapshots, schedule, window, feed_times)
        return _obs_frame(rows)
    return fn


def errors_fn(window: tuple[int, int], feed_times: list[int]):
    def fn(pdf: pd.DataFrame) -> pd.DataFrame:
        snapshots, schedule = _group_inputs(pdf)
        rows, _ = finalized_stop_observations(snapshots, schedule, window, feed_times)
        keys = {(o.trip_id, o.start_date, o.stop_sequence) for o in rows if o.delay_s is not None}
        errs = prediction_errors(snapshots, keys=keys) if keys else []
        return pd.DataFrame([(e.route_id, e.horizon, e.error_s) for e in errs],
                            columns=["route_id", "horizon", "error_s"])
    return fn


def occupancy_rows(raw_vp: DataFrame) -> DataFrame:
    def rows(r):
        snap = gtfs_rt.parse_vehicle_positions(base64.b64decode(r.payload_b64))
        for v in fresh_positions([snap]):
            if v.occupancy_status and v.route_id:
                weekday, hour = local_weekday_hour(v.timestamp)
                yield (v.route_id, v.direction_id, v.vehicle_id, v.timestamp, v.occupancy_status, weekday, hour)

    return raw_vp.rdd.flatMap(rows).toDF(OCC_SCHEMA).dropDuplicates(["vehicle_id", "timestamp"])


def curate(spark: SparkSession, lake: str, hour_start: int, store: Any = None) -> dict[str, DataFrame]:
    """Curated DataFrames for the UTC hour starting at hour_start (not written yet)."""
    store = store or _store(lake)
    window = (hour_start, hour_start + HOUR)
    rt = explode_trip_updates(read_raw(spark, lake, "trip_updates", hour_start - TU_LOOKBACK_S, window[1])).cache()
    feed_times = sorted(r.feed_ts for r in rt.select("feed_ts").distinct().collect())
    keys = rt.select("trip_id", "start_date").distinct()
    grouped = rt.unionByName(schedule_rows(spark, store, keys)).groupBy("trip_id", "start_date")
    obs = grouped.applyInPandas(observations_fn(window, feed_times), OBS_SCHEMA)
    errs = grouped.applyInPandas(errors_fn(window, feed_times), ERR_SCHEMA)
    occ = occupancy_rows(read_raw(spark, lake, "vehicle_positions", *window))
    return {"stop_observations": obs, "prediction_errors": errs, "vehicle_occupancy": occ}


def curated_path(lake: str, name: str, hour_start: int) -> str:
    t = datetime.fromtimestamp(hour_start, timezone.utc)
    return f"{lake.rstrip('/')}/curated/{name}/date={t:%Y-%m-%d}/hour={t:%H}"


def write_curated(dfs: dict[str, DataFrame], lake: str, hour_start: int, writer: str = "spark") -> dict[str, int]:
    """Overwrite the hour's partition of each dataset. writer='pyarrow' collects to the driver and
    writes with pyarrow (local development on Windows, where Spark needs winutils to write files)."""
    counts = {}
    for name, df in dfs.items():
        path = curated_path(lake, name, hour_start)
        if writer == "pyarrow":
            import shutil
            import pyarrow.parquet as pq
            pdf = df.toPandas()
            shutil.rmtree(path, ignore_errors=True)
            Path(path).mkdir(parents=True, exist_ok=True)
            pq.write_table(pa.Table.from_pandas(pdf, schema=pa.schema(
                [(f.name, _ARROW[type(f.dataType)]) for f in df.schema]), preserve_index=False),
                f"{path}/part-0.parquet")
            counts[name] = len(pdf)
        else:
            df.write.mode("overwrite").parquet(path)
            counts[name] = df.count()
    return counts


# --- daily aggregates ------------------------------------------------------------------------------

def with_buckets(df: DataFrame) -> DataFrame:
    """Add day_type / period from weekday / hour (same rule as transit_core.gtfs_time)."""
    p = F.lit(None).cast("string")
    for name, lo, hi in reversed(PERIODS):
        p = F.when((F.col("hour") >= lo) & (F.col("hour") < hi), F.lit(name)).otherwise(p)
    d = F.when(F.col("weekday") < 5, "weekday").when(F.col("weekday") == 5, "saturday").otherwise("sunday")
    return df.withColumn("day_type", d).withColumn("period", p)


_POOL_SCHEMA = [("p50", T.DoubleType()), ("mad", T.DoubleType()), ("n", T.LongType())]


def per_route(df: DataFrame, keys: list[str], cell_fn, schema: T.StructType) -> DataFrame:
    """Run cell_fn on each `keys` cell, grouped by route: one Python call per route (~200), which loops over
    its cells in pandas, instead of one per cell. Spark's per-group overhead dominated: grouped by cell, the
    ~2 million Baselines cells of two weeks of data did not finish in 3 hours. cell_fn sees the same rows
    either way, so the numbers are unchanged."""
    columns = schema.fieldNames()

    def fn(pdf: pd.DataFrame) -> pd.DataFrame:
        frames = [cell_fn(g) for _, g in pdf.groupby(keys, sort=False, dropna=False)]
        frames = [f for f in frames if len(f)]
        if not frames:
            return pd.DataFrame(columns=columns)
        out = pd.concat(frames, ignore_index=True)[columns]
        # pandas 3 concatenates strings into Arrow-backed columns, which PySpark 3.5 can't take back
        # ("Expected Array, got ChunkedArray"): hand them over as plain Python objects
        for c in out.columns:
            if pd.api.types.is_string_dtype(out[c].dtype):
                out[c] = out[c].astype(object)
        return out
    return df.groupBy("route_id").applyInPandas(fn, schema)


def pooled_delays(obs: DataFrame, keys: list[str], prefix: str) -> DataFrame:
    """Median, MAD and count of the delays of each group (transit_core formulas)."""
    def fn(pdf):
        d = [int(x) for x in pdf["delay_s"].dropna()]
        row = {k: pdf[k].iloc[0] for k in keys}
        row.update({f"{prefix}_p50": float(percentile(d, 50)), f"{prefix}_mad": float(median_absolute_deviation(d)),
                    f"{prefix}_n": len(d)})
        return pd.DataFrame([row])
    schema = T.StructType([obs.schema[k] for k in keys] + [T.StructField(f"{prefix}_{n}", t) for n, t in _POOL_SCHEMA])
    served = obs.where((F.col("schedule_relationship") == "SCHEDULED") & F.col("delay_s").isNotNull())
    assert keys[0] == "route_id"
    return per_route(served, keys[1:], fn, schema)


def attach_anomaly_reference(baselines: DataFrame, obs: DataFrame) -> DataFrame:
    """Fill each Baselines row's anomaly_* fields: the first level with >= MIN_BASELINE_SAMPLES."""
    obs = with_buckets(obs)
    l2 = pooled_delays(obs, ["route_id", "stop_id", "day_type", "hour"], "l2")
    l3 = pooled_delays(obs, ["route_id", "stop_id", "day_type", "period"], "l3")
    b = (with_buckets(baselines)
         .join(l2, ["route_id", "stop_id", "day_type", "hour"], "left")
         .join(l3, ["route_id", "stop_id", "day_type", "period"], "left"))
    cell = (F.col("sample_count") >= MIN_BASELINE_SAMPLES) & F.col("mad_delay_s").isNotNull()
    lv2, lv3 = F.col("l2_n") >= MIN_BASELINE_SAMPLES, F.col("l3_n") >= MIN_BASELINE_SAMPLES

    def pick(own, a, c):
        return F.when(cell, F.col(own)).when(lv2, F.col(a)).when(lv3, F.col(c))

    b = (b.withColumn("anomaly_p50_s", pick("p50_delay_s", "l2_p50", "l3_p50").cast("double"))
          .withColumn("anomaly_mad_s", pick("mad_delay_s", "l2_mad", "l3_mad").cast("double"))
          .withColumn("anomaly_sample_count", pick("sample_count", "l2_n", "l3_n").cast("long"))
          .withColumn("anomaly_scope", F.when(cell, "cell").when(lv2, "day_type_hour").when(lv3, "day_type_period")))
    return b.select(*[f.name for f in dataclasses.fields(Baseline)])


def read_curated(spark: SparkSession, lake: str, name: str, schema: T.StructType) -> DataFrame:
    root = f"{lake.rstrip('/')}/curated/{name}"
    if lake.startswith("s3a://"):
        return spark.read.schema(schema).parquet(root)
    files = sorted(str(p) for p in Path(root).rglob("*.parquet"))  # local: no directory listing (see raw_paths)
    return spark.read.schema(schema).parquet(*files) if files else spark.createDataFrame([], schema)


def _obs_from_frame(pdf: pd.DataFrame) -> list[StopObservation]:
    return [StopObservation(r.start_date, r.trip_id, r.route_id, _int(r.direction_id), r.stop_id,
                            int(r.stop_sequence), int(r.scheduled_arrival), _int(r.final_predicted_arrival),
                            _int(r.delay_s), r.schedule_relationship, r.gtfs_version, int(r.weekday), int(r.hour))
            for r in pdf.itertuples(index=False)]


def _record_schema(cls: type, json_fields: tuple[str, ...] = ()) -> T.StructType:
    kinds = {"str": T.StringType(), "int": T.LongType(), "float": T.DoubleType()}
    fields = []
    for f in dataclasses.fields(cls):
        base = str(f.type).split("|")[0].strip()
        fields.append(T.StructField(f.name, T.StringType() if f.name in json_fields else kinds.get(base, T.StringType())))
    return T.StructType(fields)


def _records_frame(records: list[Any], cls: type, json_fields: tuple[str, ...] = ()) -> pd.DataFrame:
    rows = []
    for r in records:
        d = dataclasses.asdict(r)
        for f in json_fields:
            d[f] = json.dumps(d[f])
        rows.append(d)
    df = pd.DataFrame(rows, columns=[f.name for f in dataclasses.fields(cls)])
    for f in dataclasses.fields(cls):
        if str(f.type).split("|")[0].strip() == "int":
            df[f.name] = df[f.name].astype("Int64")
    return df


def aggregate(spark: SparkSession, lake: str, now: int,
              window_days: int = BASELINE_DAYS) -> dict[str, tuple[DataFrame, type, tuple[str, ...]]]:
    """DataFrames of DynamoDB records per table: {table: (df, record class, JSON-encoded fields)}."""
    computed_at = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    WINDOW_LABEL = f"last {window_days} days"  # noqa: N806 (shadows the module default)
    obs = read_curated(spark, lake, "stop_observations", OBS_SCHEMA).where(
        F.col("scheduled_arrival") >= now - window_days * 86400).dropDuplicates(
        ["trip_id", "start_date", "stop_sequence"]).cache()

    def baseline_fn(pdf):
        rows = _obs_from_frame(pdf)
        s, h, r0 = summarize(rows), headway_summary(rows), rows[0]
        return _records_frame([Baseline(r0.route_id, r0.stop_id, r0.weekday, r0.hour, s.on_time_pct, s.mean_delay_s,
                                        s.p50_delay_s, s.p90_delay_s, s.mad_delay_s, s.cancel_rate, h.headway_cv,
                                        h.bunching_pct, h.excess_wait_s, s.sample_count, WINDOW_LABEL, computed_at)],
                              Baseline)

    def deltas_fn(pdf):
        return pd.DataFrame([dataclasses.astuple(d) for d in segment_deltas(_obs_from_frame(pdf))],
                            columns=["route_id", "direction_id", "from_stop_id", "to_stop_id", "weekday", "hour",
                                     "delay_change_s"]).astype({"direction_id": "Int64"})

    def segment_fn(pdf):
        r0 = pdf.iloc[0]
        s = summarize_segment([_Delta(int(x)) for x in pdf["delay_change_s"]])
        return _records_frame([SegmentDelay(r0.route_id, _int(r0.direction_id) or 0, r0.from_stop_id, r0.to_stop_id,
                                            int(r0.weekday), int(r0.hour), s.mean_delay_change_s, s.p50_delay_change_s,
                                            s.p90_delay_change_s, s.sample_count, WINDOW_LABEL, computed_at)],
                              SegmentDelay)

    def route_fn(pdf):
        return _records_frame(route_summaries(_obs_from_frame(pdf), now, computed_at), RouteSummary)

    delta_schema = T.StructType([T.StructField(n, t) for n, t in [
        ("route_id", T.StringType()), ("direction_id", T.IntegerType()), ("from_stop_id", T.StringType()),
        ("to_stop_id", T.StringType()), ("weekday", T.IntegerType()), ("hour", T.IntegerType()),
        ("delay_change_s", T.LongType())]])
    baselines = attach_anomaly_reference(
        per_route(obs, ["stop_id", "weekday", "hour"], baseline_fn, _record_schema(Baseline)), obs)
    deltas = per_route(obs, ["trip_id", "start_date"], deltas_fn, delta_schema)  # a trip runs on one route
    segments = per_route(deltas, ["direction_id", "from_stop_id", "to_stop_id", "weekday", "hour"], segment_fn,
                         _record_schema(SegmentDelay))
    routes = obs.where(F.col("scheduled_arrival") >= now - SUMMARY_DAYS * 86400).groupBy("route_id").applyInPandas(
        route_fn, _record_schema(RouteSummary))

    occ = read_curated(spark, lake, "vehicle_occupancy", OCC_SCHEMA).where(
        F.col("timestamp") >= now - window_days * 86400)

    def crowding_fn(pdf):
        r0 = pdf.iloc[0]
        c = crowding_summary(_Occ(s) for s in pdf["occupancy_status"])
        return _records_frame([Crowding(r0.route_id, _int(r0.direction_id) or 0, int(r0.weekday), int(r0.hour),
                                        c.crowded_pct, c.occupancy_pct, c.sample_count, WINDOW_LABEL, computed_at)],
                              Crowding, ("occupancy_pct",))

    crowding = per_route(occ, ["direction_id", "weekday", "hour"], crowding_fn,
                         _record_schema(Crowding, ("occupancy_pct",)))

    errs = read_curated(spark, lake, "prediction_errors", ERR_SCHEMA)

    def accuracy_fn(pdf):
        r0 = pdf.iloc[0]
        a = accuracy_summary([_Err(int(x)) for x in pdf["error_s"]])
        return _records_frame([PredictionAccuracy(r0.route_id, r0.horizon, a.mean_abs_error_s, a.p90_abs_error_s,
                                                  a.bias_s, a.sample_count, WINDOW_LABEL, computed_at)],
                              PredictionAccuracy)

    accuracy = errs.groupBy("route_id", "horizon").applyInPandas(accuracy_fn, _record_schema(PredictionAccuracy))
    # written in this order: the small tables first, so a run cut short still refreshes them
    return {"RouteSummary": (routes, RouteSummary, ()), "PredictionAccuracy": (accuracy, PredictionAccuracy, ()),
            "Crowding": (crowding, Crowding, ("occupancy_pct",)), "SegmentDelays": (segments, SegmentDelay, ()),
            "Baselines": (baselines, Baseline, ())}


@dataclasses.dataclass(frozen=True)
class _Delta:  # what summarize_segment reads
    delay_change_s: int


@dataclasses.dataclass(frozen=True)
class _Occ:  # what crowding_summary reads
    occupancy_status: str


@dataclasses.dataclass(frozen=True)
class _Err:  # what accuracy_summary reads
    error_s: int


def to_records(rows: list[Any], cls: type, json_fields: tuple[str, ...] = ()) -> list[Any]:
    out = []
    for row in rows:
        d = row.asDict()
        for f in json_fields:
            d[f] = json.loads(d[f]) if d[f] else {}
        out.append(cls(**d))
    return out


def write_dynamo(df: DataFrame, table: str, cls: type, json_fields: tuple[str, ...] = (), dynamo: Any = None) -> int:
    """Write a records DataFrame to DynamoDB. With `dynamo` given, rows are collected to the driver
    (tests, small local runs); otherwise each partition writes with its own client."""
    if dynamo is not None:
        return dynamo.put(table, to_records(df.collect(), cls, json_fields))

    written = df.sparkSession.sparkContext.accumulator(0)

    def write_partition(rows):
        from transit_core.dynamo import Dynamo
        written.add(Dynamo().put(table, to_records(list(rows), cls, json_fields)))

    df.foreachPartition(write_partition)
    return written.value  # df.count() would recompute the whole aggregation a second time


# --- CLI ----------------------------------------------------------------------------------------------

def previous_hour(now: float) -> int:
    return int(now) - int(now) % HOUR - HOUR


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("stage", choices=["curate", "aggregate"])
    parser.add_argument("--lake", required=True, help="data lake root: local path or s3a://<bucket>")
    parser.add_argument("--hour", help="UTC hour to curate, e.g. 2026-10-22T03 (default: previous hour)")
    parser.add_argument("--writer", choices=["spark", "pyarrow"], default="spark")
    parser.add_argument("--dry-run", action="store_true", help="aggregate: count records, don't write DynamoDB")
    parser.add_argument("--window-days", type=int, default=BASELINE_DAYS, help="aggregate: history window (default 56)")
    parser.add_argument("--driver-writes", action="store_true",
                        help="aggregate: collect records and write DynamoDB from the driver (small local runs; "
                             "on Windows, workers writing from foreachPartition time out)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    spark = get_spark()
    spark.sparkContext.setLogLevel("WARN")
    if args.stage == "curate":
        hour = (int(datetime.strptime(args.hour, "%Y-%m-%dT%H").replace(tzinfo=timezone.utc).timestamp())
                if args.hour else previous_hour(datetime.now(timezone.utc).timestamp()))
        counts = write_curated(curate(spark, args.lake, hour), args.lake, hour, args.writer)
        log.info("curated %s: %s", datetime.fromtimestamp(hour, timezone.utc).strftime("%Y-%m-%dT%H"), counts)
    else:
        now = int(datetime.now(timezone.utc).timestamp())
        driver_db = None
        if args.driver_writes and not args.dry_run:
            from transit_core.dynamo import Dynamo
            driver_db = Dynamo()
        for table, (df, cls, json_fields) in aggregate(spark, args.lake, now, args.window_days).items():
            started = datetime.now(timezone.utc)
            n = df.count() if args.dry_run else write_dynamo(df, table, cls, json_fields, dynamo=driver_db)
            log.info("%s: %d records%s in %.0f s", table, n, " (dry run)" if args.dry_run else "",
                     (datetime.now(timezone.utc) - started).total_seconds())
    spark.stop()


if __name__ == "__main__":
    main()
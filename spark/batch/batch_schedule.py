"""Batch scheduler: runs the batch layer on the EC2 box, one job at a time.

  static GTFS loader  daily at 09:00 UTC (early morning in Montréal), and at start-up if it hasn't run today
  curate              hourly, 5 minutes after the hour (the poller uploads to S3 every 60 s), for every hour
                      since the last curated one, at most CATCH_UP_HOURS back (raw/ is kept 2 days)
  aggregate           weekly, Monday 07:00 UTC, after that morning's curate hours

Each job is its own process with its own Spark JVM; running them one at a time keeps them from competing
with each other and with the streaming job for the instance's 8 GB. Progress is saved in a state file after
each job, so a restart resumes where it stopped and curate catches up on the hours it missed (curate is
idempotent). A failed job is retried after RETRY_S, not every minute.

    python spark/batch/batch_schedule.py --bucket <bucket> --state /opt/stm/schedule_state.json
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

log = logging.getLogger("batch_schedule")

HOUR = 3600
CURATE_DELAY_S = 5 * 60
CATCH_UP_HOURS = 47
STATIC_HOUR_UTC = 9
AGGREGATE_WEEKDAY, AGGREGATE_HOUR_UTC = 0, 7  # Monday
RETRY_S = 15 * 60
# A failed aggregate waits a day: each attempt rewrites DynamoDB tables (Nov 30: 12 retries of a run that never
# fit in 3 h rewrote Baselines 12 times). The timeout leaves room for the full history (56 days).
RETRY_AFTER_S = {"aggregate": 24 * HOUR}
TIMEOUT_S = {"static": 30 * 60, "curate": 30 * 60, "aggregate": 8 * HOUR}
SPARK = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Job:
    name: str  # static | curate | aggregate
    argv: list[str]
    done: dict  # state keys to save once the job succeeds


def _utc(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, timezone.utc)


def _week(ts: float) -> str:
    y, w, _ = _utc(ts).isocalendar()
    return f"{y}-W{w:02d}"


def due_jobs(now: float, state: dict, bucket: str | None = None, lake_dir: str | None = None) -> list[Job]:
    """The jobs due at `now`, in the order to run them: static (curate needs the schedule), curate hours
    oldest first, then aggregate (after the curate hours it reads)."""
    lake = f"s3a://{bucket}" if bucket else lake_dir
    static_target = ["--bucket", bucket] if bucket else ["--dir", lake_dir]
    t, jobs = _utc(now), []

    day = t.strftime("%Y-%m-%d")
    if state.get("static_day") != day and (state.get("static_day") is None or t.hour >= STATIC_HOUR_UTC):
        jobs.append(Job("static", [str(SPARK / "static_gtfs" / "static_loader.py"), *static_target],
                        {"static_day": day}))

    last_complete = int(now - CURATE_DELAY_S) // HOUR * HOUR - HOUR  # newest hour whose data is all in S3
    start = int(state.get("curated_through", last_complete - HOUR)) + HOUR
    for hour in range(max(start, last_complete - (CATCH_UP_HOURS - 1) * HOUR), last_complete + 1, HOUR):
        jobs.append(Job("curate", [str(SPARK / "batch" / "batch_job.py"), "curate", "--lake", lake,
                                   "--hour", _utc(hour).strftime("%Y-%m-%dT%H")], {"curated_through": hour}))

    monday = (t - timedelta(days=t.weekday())).replace(hour=AGGREGATE_HOUR_UTC, minute=0, second=0, microsecond=0)
    if state.get("aggregate_week") != _week(now) and t >= monday:
        jobs.append(Job("aggregate", [str(SPARK / "batch" / "batch_job.py"), "aggregate", "--lake", lake],
                        {"aggregate_week": _week(now)}))
    return jobs


def load_state(path: str) -> dict:
    p = Path(path)
    return json.loads(p.read_text()) if p.exists() else {}


def save_state(path: str, state: dict) -> None:
    tmp = Path(path + ".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    os.replace(tmp, path)  # a crash mid-write never leaves half a state file


def run_due(now: float, state: dict, state_path: str, run: Callable[[Job], int], failed_at: dict[str, float],
            **lake) -> None:
    """Run the due jobs in order. A failure stops this round (later curate hours or the aggregate would
    read what it was meant to produce) and holds that job back for its retry delay, counted from when it
    ended: counted from the round's start, a 3-hour job that failed was retried at once."""
    for job in due_jobs(now, state, **lake):
        hold = RETRY_AFTER_S.get(job.name, RETRY_S)
        if now - failed_at.get(job.name, -hold) < hold:
            return
        log.info("running %s: %s", job.name, " ".join(job.argv[1:]))
        started = time.monotonic()
        code = run(job)
        if code != 0:
            log.error("%s failed (exit %s); retrying in %d min", job.name, code, hold // 60)
            failed_at[job.name] = now + int(time.monotonic() - started)  # whole seconds
            return
        failed_at.pop(job.name, None)
        state.update(job.done)
        save_state(state_path, state)


def run_process(job: Job) -> int:
    try:
        return subprocess.run([sys.executable, *job.argv], timeout=TIMEOUT_S[job.name]).returncode
    except subprocess.TimeoutExpired:
        log.error("%s timed out after %d min", job.name, TIMEOUT_S[job.name] // 60)
        return -1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--bucket", help="S3 bucket of the data lake")
    where.add_argument("--dir", help="local data lake root (development)")
    parser.add_argument("--state", default="schedule_state.json", help="progress file (keep it on a volume)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    state, failed_at = load_state(args.state), {}
    log.info("scheduler started; state %s", state or "(none: curates the previous hour first)")
    while True:
        run_due(time.time(), state, args.state, run_process, failed_at, bucket=args.bucket, lake_dir=args.dir)
        time.sleep(60 - time.time() % 60)


if __name__ == "__main__":
    main()

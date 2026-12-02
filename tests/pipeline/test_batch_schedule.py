import json
from datetime import datetime, timezone

import batch_schedule as bs


def ts(s: str) -> float:
    return datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).timestamp()


def hours(jobs):
    return [j.argv[-1] for j in jobs if j.name == "curate"]


def test_first_start_runs_static_then_only_the_previous_hour():
    jobs = bs.due_jobs(ts("2026-11-25 14:10"), {}, bucket="lake")  # a Wednesday
    assert [j.name for j in jobs] == ["static", "curate", "aggregate"]
    assert jobs[0].argv[-2:] == ["--bucket", "lake"]
    assert hours(jobs) == ["2026-11-25T13"]
    assert jobs[1].argv[2:4] == ["--lake", "s3a://lake"]


def test_curate_waits_until_the_hour_is_uploaded():
    state = {"static_day": "2026-11-25", "aggregate_week": "2026-W48", "curated_through": ts("2026-11-25 12:00")}
    assert hours(bs.due_jobs(ts("2026-11-25 14:04"), state, bucket="lake")) == []
    assert hours(bs.due_jobs(ts("2026-11-25 14:05"), state, bucket="lake")) == ["2026-11-25T13"]


def test_curate_catches_up_missed_hours_but_not_past_raw_retention():
    state = {"static_day": "2026-11-25", "aggregate_week": "2026-W48", "curated_through": ts("2026-11-25 09:00")}
    assert hours(bs.due_jobs(ts("2026-11-25 14:10"), state, bucket="lake")) == [
        "2026-11-25T10", "2026-11-25T11", "2026-11-25T12", "2026-11-25T13"]
    old = dict(state, curated_through=ts("2026-11-10 00:00"))
    caught_up = hours(bs.due_jobs(ts("2026-11-25 14:10"), old, bucket="lake"))
    assert len(caught_up) == bs.CATCH_UP_HOURS and caught_up[-1] == "2026-11-25T13"


def test_static_runs_daily_after_9_utc():
    state = {"static_day": "2026-11-24", "aggregate_week": "2026-W48", "curated_through": ts("2026-11-25 07:00")}
    assert "static" not in [j.name for j in bs.due_jobs(ts("2026-11-25 08:30"), state, bucket="lake")]
    assert "static" in [j.name for j in bs.due_jobs(ts("2026-11-25 09:00"), state, bucket="lake")]


def test_aggregate_runs_once_a_week_from_monday_7_utc():
    state = {"static_day": "2026-11-30", "aggregate_week": "2026-W48", "curated_through": ts("2026-11-30 05:00")}
    assert "aggregate" not in [j.name for j in bs.due_jobs(ts("2026-11-30 06:30"), state, bucket="lake")]  # Monday
    jobs = bs.due_jobs(ts("2026-11-30 07:10"), state, bucket="lake")
    assert [j.name for j in jobs][-1] == "aggregate" and jobs[-1].done == {"aggregate_week": "2026-W49"}


def test_local_lake():
    jobs = bs.due_jobs(ts("2026-11-25 14:10"), {}, lake_dir="data")
    assert jobs[0].argv[-2:] == ["--dir", "data"] and jobs[1].argv[2:4] == ["--lake", "data"]


def test_run_due_saves_progress_and_holds_back_a_failed_job(tmp_path):
    path = str(tmp_path / "state.json")
    state = {"static_day": "2026-11-25", "aggregate_week": "2026-W48", "curated_through": ts("2026-11-25 10:00")}
    ran = []

    def run(job):
        ran.append(job.argv[-1])
        return 1 if job.argv[-1] == "2026-11-25T12" else 0

    failed = {}
    now = ts("2026-11-25 14:10")
    bs.run_due(now, state, path, run, failed, bucket="lake")
    assert ran == ["2026-11-25T11", "2026-11-25T12"]  # stops at the failure, 13 waits
    assert json.loads(open(path).read())["curated_through"] == ts("2026-11-25 11:00")
    bs.run_due(now + 600, state, path, run, failed, bucket="lake")  # within RETRY_S: nothing runs
    assert len(ran) == 2
    ok = lambda job: ran.append(job.argv[-1]) or 0  # noqa: E731
    bs.run_due(now + bs.RETRY_S, state, path, ok, failed, bucket="lake")
    assert ran[2:] == ["2026-11-25T12", "2026-11-25T13"] and failed == {}
    assert bs.load_state(path)["curated_through"] == ts("2026-11-25 13:00")


def test_job_scripts_exist_and_take_these_arguments():
    import subprocess
    import sys
    from pathlib import Path
    jobs = bs.due_jobs(ts("2026-11-30 07:10"), {}, bucket="lake")
    assert [j.name for j in jobs] == ["static", "curate", "aggregate"]
    for job in jobs:
        assert Path(job.argv[0]).is_file(), job.argv[0]
    # the argparse of each job accepts what the scheduler passes (static_loader has no Spark to start)
    out = subprocess.run([sys.executable, jobs[0].argv[0], "--help"], capture_output=True, text=True)
    assert out.returncode == 0 and "--bucket" in out.stdout


def test_a_timeout_counts_as_a_failure(monkeypatch):
    import subprocess

    def slow(*a, **k):
        raise subprocess.TimeoutExpired(cmd="x", timeout=1)
    monkeypatch.setattr(bs.subprocess, "run", slow)
    assert bs.run_process(bs.Job("curate", ["x"], {})) == -1


def test_a_failed_aggregate_waits_a_day_counted_from_its_end(tmp_path, monkeypatch):
    """Nov 30: the aggregate timed out after 3 h and was retried at once (the hold counted from the round's
    start), 12 times, each attempt rewriting Baselines."""
    path = str(tmp_path / "state.json")
    now = ts("2026-11-30 07:10")
    state = {"static_day": "2026-11-30", "aggregate_week": "2026-W48", "curated_through": ts("2026-11-30 06:00")}
    clock = [1000.0]
    monkeypatch.setattr(bs.time, "monotonic", lambda: clock[0])
    ran = []

    def run(job):  # curate succeeds; the aggregate runs into the timeout
        ran.append(job.name)
        if job.name != "aggregate":
            return 0
        clock[0] += 8 * 3600
        return -1
    bs.run_due(now, state, path, run, failed := {}, bucket="lake")
    assert ran == ["aggregate"] and failed["aggregate"] == now + 8 * 3600
    bs.run_due(now + 8 * 3600 + 15 * 60, state, path, run, failed, bucket="lake")  # 15 min after it ended
    assert ran.count("aggregate") == 1 and "curate" in ran  # the curate hours carry on
    bs.run_due(now + 8 * 3600 + 24 * 3600, state, path, run, failed, bucket="lake")  # a day after
    assert ran.count("aggregate") == 2
    assert bs.TIMEOUT_S["aggregate"] >= 8 * 3600

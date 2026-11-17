import json
import os

import boto3
import pytest
from google.transit import gtfs_realtime_pb2
from moto import mock_aws

from stm_poller.poller import URLS, Config, DailyQuota, LocalSink, Poller, S3Sink, make_sink
from transit_core.s3 import RawSnapshot, decode_batch, read_batch

T0 = 1_792_028_247  # 2026-10-14 21:37 Montreal


def pb(ts):
    msg = gtfs_realtime_pb2.FeedMessage()
    msg.header.gtfs_realtime_version = "2.0"
    msg.header.timestamp = ts
    return msg.SerializeToString()


def i3(ts, alerts):
    return json.dumps({"header": {"timestamp": ts}, "alerts": alerts}).encode()


class Resp:
    def __init__(self, status, content=b""):
        self.status_code, self.content = status, content


class FakeSession:
    """Returns queued responses per feed; the last one repeats."""

    def __init__(self, **queues):
        self.queues = {URLS[f]: list(q) for f, q in queues.items()}
        self.calls = []

    def get(self, url, headers, timeout):
        assert headers["apikey"] == "k"
        self.calls.append(next(f for f, u in URLS.items() if u == url))
        q = self.queues[url]
        r = q.pop(0) if len(q) > 1 else q[0]
        if isinstance(r, Exception):
            raise r
        return r


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


def make(tmp_path, session, **cfg):
    clock = Clock()
    config = Config(api_key="k", state_path=str(tmp_path / "state.json"), **cfg)
    return Poller(config, LocalSink(str(tmp_path / "data")), session, clock=clock, sleep=lambda s: None), clock


def test_unchanged_snapshots_are_skipped(tmp_path):
    s = FakeSession(trip_updates=[Resp(200, pb(100)), Resp(200, pb(100)), Resp(200, pb(130))],
                    vehicle_positions=[Resp(200, pb(90))],
                    i3=[Resp(200, i3(1, [{"a": 1}])), Resp(200, i3(2, [{"a": 1}])), Resp(200, i3(3, [{"a": 2}]))])
    p, clock = make(tmp_path, s)
    for _ in range(3):
        p.poll("trip_updates")
        p.poll("vehicle_positions")
        p.poll("i3")  # header timestamp changes every call; content only on the 3rd
        clock.t += 30
    assert p.stats.stored == {"trip_updates": 2, "vehicle_positions": 1, "i3": 2}
    assert p.stats.unchanged == {"trip_updates": 1, "vehicle_positions": 2, "i3": 1}
    assert p.quota.used == 9


def test_schedule_fetches_rt_feeds_back_to_back_and_i3_every_15_min(tmp_path):
    s = FakeSession(trip_updates=[Resp(200, pb(1))], vehicle_positions=[Resp(200, pb(1))], i3=[Resp(200, i3(1, []))])
    p, clock = make(tmp_path, s)
    for _ in range(61):  # 30 minutes in 30 s steps
        p.run_once()
        clock.t += 30
    assert s.calls[:3] == ["trip_updates", "vehicle_positions", "i3"]
    assert s.calls.count("trip_updates") == 61 and s.calls.count("i3") == 3  # t = 0, 15, 30 min
    pairs = [c for c in s.calls if c != "i3"]
    assert pairs == ["trip_updates", "vehicle_positions"] * 61


def test_batches_are_written_after_batch_seconds_and_on_stop(tmp_path):
    s = FakeSession(trip_updates=[Resp(200, pb(t)) for t in range(1000, 1010)],
                    vehicle_positions=[Resp(200, pb(5))], i3=[Resp(200, i3(1, []))])
    p, clock = make(tmp_path, s, batch_seconds=60)
    for _ in range(3):  # t = 0, 30, 60 s
        p.run_once()
        clock.t += 30
    files = sorted((tmp_path / "data").rglob("*.jsonl.gz"))
    tu = [f for f in files if "feed=trip_updates" in str(f)]
    assert len(tu) == 1 and "date=2026-10-15/hour=01" in str(tu[0]).replace("\\", "/")  # UTC partition
    snaps = list(decode_batch(tu[0].read_bytes()))
    assert [x.fetched_at for x in snaps] == [T0, T0 + 30, T0 + 60] and snaps[0].payload == pb(1000)
    p.poll("trip_updates")
    p.run(should_stop=lambda: True)  # stopping flushes what is pending
    assert not any(p.pending.values())
    assert len([f for f in (tmp_path / "data").rglob("*.jsonl.gz") if "feed=trip_updates" in str(f)]) == 2


def test_429_backs_off_then_retries(tmp_path):
    s = FakeSession(trip_updates=[Resp(429), Resp(429), Resp(200, pb(1))])
    p, clock = make(tmp_path, s)
    assert p.poll("trip_updates") is False
    clock.t += 10
    p.poll("trip_updates")
    assert len(s.calls) == 1  # still backing off (30 s)
    clock.t += 25
    p.poll("trip_updates")  # second 429: now 60 s
    clock.t += 59
    p.poll("trip_updates")
    assert len(s.calls) == 2
    clock.t += 2
    assert p.poll("trip_updates") is True and len(s.calls) == 3


def test_400_stops_and_probes_hourly(tmp_path):
    s = FakeSession(trip_updates=[Resp(400), Resp(400), Resp(200, pb(1))])
    p, clock = make(tmp_path, s)
    p.poll("trip_updates")
    for _ in range(10):
        clock.t += 300
        p.poll("trip_updates")
    assert len(s.calls) == 1  # nothing for the first hour
    clock.t += 600  # 1 h 0 min after the 400
    p.poll("trip_updates")  # probe: still 400
    assert len(s.calls) == 2
    clock.t += 3600
    assert p.poll("trip_updates") is True  # quota is back
    assert p.quota.exhausted_at is None


def test_daily_cap_and_state_survive_restart(tmp_path):
    clock = Clock()
    q = DailyQuota(cap=2, state_path=str(tmp_path / "q.json"), clock=clock)
    q.record(200)
    q.record(200)
    assert not q.allow()
    q2 = DailyQuota(cap=2, state_path=str(tmp_path / "q.json"), clock=clock)  # restart, same day
    assert q2.used == 2 and not q2.allow()
    clock.t += 86400  # next day (Montreal)
    assert q2.allow() and q2.used == 0


def test_network_errors_and_bad_payloads_are_counted_not_stored(tmp_path):
    s = FakeSession(trip_updates=[ConnectionError("down"), Resp(200, b"not protobuf\xff\xff")])
    p, _ = make(tmp_path, s)
    assert p.poll("trip_updates") is False and p.poll("trip_updates") is False
    assert p.stats.errors == 2 and p.stats.stored["trip_updates"] == 0


def test_failed_write_is_kept_and_retried(tmp_path):
    class FlakySink:
        def __init__(self):
            self.fail, self.written = True, []

        def write(self, snaps):
            if self.fail:
                raise OSError("S3 unavailable")
            self.written.append(list(snaps))
            return "key"

    sink = FlakySink()
    clock = Clock()
    p = Poller(Config(api_key="k", state_path=None), sink,
               FakeSession(trip_updates=[Resp(200, pb(1))]), clock=clock)
    p.poll("trip_updates")
    p.flush(force=True)
    assert p.stats.write_failures == 1 and len(p.pending["trip_updates"]) == 1
    sink.fail = False
    p.flush(force=True)
    assert len(sink.written) == 1 and not p.pending["trip_updates"]


def test_s3_sink(monkeypatch):
    for k, v in {"AWS_ACCESS_KEY_ID": "t", "AWS_SECRET_ACCESS_KEY": "t", "AWS_DEFAULT_REGION": "ca-central-1"}.items():
        monkeypatch.setenv(k, v)
    with mock_aws():
        s3 = boto3.client("s3")
        s3.create_bucket(Bucket="lake", CreateBucketConfiguration={"LocationConstraint": "ca-central-1"})
        p = Poller(Config(api_key="k", state_path=None), S3Sink("lake", s3),
                   FakeSession(vehicle_positions=[Resp(200, pb(7))]), clock=Clock())
        p.poll("vehicle_positions")
        p.flush(force=True)
        key = s3.list_objects_v2(Bucket="lake")["Contents"][0]["Key"]
        assert key.startswith("raw/feed=vehicle_positions/date=2026-10-15/hour=01/")
        assert read_batch(s3, "lake", key)[0].payload == pb(7)


def test_config_needs_a_key(monkeypatch):
    monkeypatch.delenv("STM_API_KEY", raising=False)
    monkeypatch.delenv("STM_API_KEY_PARAM", raising=False)
    with pytest.raises(RuntimeError):
        Config.from_env()
    monkeypatch.setenv("STM_API_KEY", "abc")
    monkeypatch.setenv("BATCH_SECONDS", "120")
    c = Config.from_env()
    assert (c.api_key, c.batch_seconds, c.sink) == ("abc", 120, "local")


def test_i3_polls_align_to_one_minute_after_each_quarter_hour(tmp_path):
    s = FakeSession(trip_updates=[Resp(200, pb(1))], vehicle_positions=[Resp(200, pb(1))], i3=[Resp(200, i3(1, []))])
    p, clock = make(tmp_path, s)
    i3_times = []
    for _ in range(121):  # one hour in 30 s steps
        before = s.calls.count("i3")
        p.run_once()
        if s.calls.count("i3") > before:
            i3_times.append(clock.t)
        clock.t += 30
    assert i3_times[0] == T0  # right away at start-up
    assert all(t % 900 in range(60, 90) for t in i3_times[1:])  # then 60-90 s after :00/:15/:30/:45
    assert len(i3_times) == 5


def test_both_sink_writes_s3_and_local(tmp_path, monkeypatch):
    from stm_poller.poller import TeeSink, make_sink
    for k, v in {"AWS_ACCESS_KEY_ID": "t", "AWS_SECRET_ACCESS_KEY": "t", "AWS_DEFAULT_REGION": "ca-central-1"}.items():
        monkeypatch.setenv(k, v)
    with mock_aws():
        boto3.client("s3").create_bucket(Bucket="lake", CreateBucketConfiguration={"LocationConstraint": "ca-central-1"})
        sink = make_sink(Config(api_key="k", sink="both", s3_bucket="lake", local_dir=str(tmp_path)))
        assert isinstance(sink, TeeSink)
        key = sink.write([RawSnapshot("i3", T0, b"{}")])
        assert (tmp_path / key).exists()
        assert boto3.client("s3").list_objects_v2(Bucket="lake")["Contents"][0]["Key"] == key
    with pytest.raises(RuntimeError):
        make_sink(Config(api_key="k", sink="both"))


def test_slow_sink_uploads_every_s3_batch_seconds_and_on_close():
    from stm_poller.poller import SlowSink

    class Inner:
        def __init__(self):
            self.batches, self.fail = [], False

        def write(self, snaps):
            if self.fail:
                raise OSError("S3 down")
            self.batches.append([s.fetched_at for s in snaps])
            return "key"

    now = [T0]
    inner = Inner()
    sink = SlowSink(inner, 1800, clock=lambda: now[0])
    for i in range(31):  # one 60-s batch a minute; the 31st arrives 30 minutes after the first
        sink.write([RawSnapshot("trip_updates", T0 + 60 * i + 30, b"x"), RawSnapshot("trip_updates", T0 + 60 * i, b"y")])
        now[0] += 60
    assert len(inner.batches) == 1 and len(inner.batches[0]) == 62  # one object for the 30 minutes
    assert inner.batches[0] == sorted(inner.batches[0])
    sink.write([RawSnapshot("trip_updates", now[0], b"z")])
    now[0] += 1800
    inner.fail = True
    sink.write([RawSnapshot("trip_updates", now[0], b"w")])  # due, but S3 fails: kept, not raised
    assert len(inner.batches) == 1
    sink.write([RawSnapshot("i3", now[0], b"{}")])
    inner.fail = False
    sink.close()
    assert sorted(len(b) for b in inner.batches) == [1, 2, 62]


def test_both_sink_with_s3_interval_keeps_local_writes_immediate(tmp_path, monkeypatch):
    from stm_poller.poller import SlowSink, TeeSink, make_sink
    for k, v in {"AWS_ACCESS_KEY_ID": "t", "AWS_SECRET_ACCESS_KEY": "t", "AWS_DEFAULT_REGION": "us-east-2"}.items():
        monkeypatch.setenv(k, v)
    with mock_aws():
        boto3.client("s3").create_bucket(Bucket="lake", CreateBucketConfiguration={"LocationConstraint": "us-east-2"})
        sink = make_sink(Config(api_key="k", sink="both", s3_bucket="lake", local_dir=str(tmp_path), s3_batch_seconds=1800))
        assert isinstance(sink, TeeSink) and isinstance(sink.sinks[1], SlowSink)
        key = sink.write([RawSnapshot("i3", T0, b"{}")])
        assert (tmp_path / key).exists()
        assert "Contents" not in boto3.client("s3").list_objects_v2(Bucket="lake")
        sink.close()
        assert boto3.client("s3").list_objects_v2(Bucket="lake")["KeyCount"] == 1


def test_local_batches_older_than_max_age_are_pruned(tmp_path):
    local = LocalSink(str(tmp_path / "live"))
    old = local.write([RawSnapshot("i3", T0, b"{}")])
    new = local.write([RawSnapshot("i3", T0 + 7200, b"{}")])
    os.utime(tmp_path / "live" / old, (T0, T0))
    os.utime(tmp_path / "live" / new, (T0 + 7200, T0 + 7200))
    assert local.prune(3600, now=T0 + 7200) == 1
    assert [f.name for f in (tmp_path / "live").rglob("*.jsonl.gz")] == [new.rsplit("/", 1)[1]]
    assert not (tmp_path / "live" / old).parent.exists()  # its emptied hour folder too


def test_writing_prunes_only_when_a_max_age_is_set(tmp_path):
    for root, max_age, kept in (("keep", None, 2), ("prune", 3600, 1)):
        local = LocalSink(str(tmp_path / root), max_age)
        old = local.write([RawSnapshot("i3", T0, b"{}")])
        os.utime(tmp_path / root / old, (0, 0))  # far older than an hour
        local.write([RawSnapshot("i3", T0 + 60, b"{}")])
        assert len(list((tmp_path / root).rglob("*.jsonl.gz"))) == kept


def test_both_sink_passes_the_max_age_to_the_local_copy(tmp_path):
    tee = make_sink(Config(api_key="k", sink="both", s3_bucket="lake", local_dir=str(tmp_path),
                           local_max_age_s=3600))
    assert tee.sinks[0].max_age_s == 3600

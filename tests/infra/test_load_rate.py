"""The load test's rate must not depend on how long the API takes to answer (the canary's "same load at every
step"). Locust is not a CI dependency, so a minimal stand-in replaces it for the import."""

import importlib.util
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def locustfile(monkeypatch):
    fake = types.ModuleType("locust")
    fake.HttpUser = type("HttpUser", (), {})
    fake.task = lambda weight=1: (lambda f: f) if isinstance(weight, int) else weight
    monkeypatch.setitem(sys.modules, "locust", fake)
    monkeypatch.setenv("API_KEY", "test")
    spec = importlib.util.spec_from_file_location("locustfile_under_test", ROOT / "loadtest" / "locustfile.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def clock(locustfile, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(locustfile.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(locustfile.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    return now


def user(locustfile, users):
    u = locustfile.Commuter()
    u.client = types.SimpleNamespace(headers={})
    u.environment = types.SimpleNamespace(runner=types.SimpleNamespace(target_user_count=users))
    return u


def test_the_pace_splits_the_rate_over_the_users(locustfile):
    assert locustfile.RATE == 2.0
    assert locustfile.pace(60) == 30.0  # longer than the gateway's 29 s cut: no answer can slow the rate
    assert locustfile.pace(2) == 1.0


def test_users_start_at_random_points_of_the_interval_not_together(locustfile, clock):
    starts = []
    for _ in range(60):
        clock[0] = 1000.0
        u = user(locustfile, 60)
        u.on_start()  # sleeps the user's offset before its first request
        starts.append(clock[0] - 1000.0)
    assert all(0 <= s <= 30 for s in starts) and len(set(starts)) > 50
    assert max(sum(1 for s in starts if t <= s < t + 1) for t in range(30)) < 10  # far below the burst of 20


def test_slow_answers_do_not_lower_the_rate(locustfile, clock):
    u = user(locustfile, 60)
    u.on_start()
    starts = []
    for answer_s in (9.0, 13.0, 0.1, 29.0, 9.0):  # v2, slow v2, v1, gateway cut, v2
        starts.append(clock[0])
        clock[0] += answer_s
        clock[0] += u.wait_time()
    gaps = [b - a for a, b in zip(starts, starts[1:])]
    assert gaps == pytest.approx([30.0] * 4)  # one request every 30 s, whatever the latency


def test_a_request_slower_than_the_pace_does_not_build_a_backlog(locustfile, clock):
    u = user(locustfile, 2)  # 1 s pace
    u.on_start()
    first = clock[0]
    clock[0] += 10.0  # a 10 s answer
    assert u.wait_time() == 0.0 and u._last == first + 10.0  # next request now, not 9 in a burst
    clock[0] += 0.2
    assert u.wait_time() == pytest.approx(0.8)

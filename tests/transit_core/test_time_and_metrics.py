from datetime import datetime

import pytest

from transit_core.gtfs_time import (MONTREAL, local_weekday_hour, parse_gtfs_time,
                                    scheduled_epoch, service_day_reference)
from transit_core.metrics import compute_delay_s, is_on_time, percentile, summarize
from transit_core.schemas import CANCELED, SCHEDULED, SKIPPED, StopObservation


def midnight(y, m, d):
    return int(datetime(y, m, d, tzinfo=MONTREAL).timestamp())


@pytest.mark.parametrize("value, seconds", [
    ("00:00:00", 0), ("05:30:00", 19800), ("23:59:59", 86399), ("25:10:00", 90600), (" 7:05:09", 25509),
])
def test_parse_gtfs_time(value, seconds):
    assert parse_gtfs_time(value) == seconds


@pytest.mark.parametrize("value", ["", "12:00", "12:60:00", "12:00:61", "-1:00:00", "ab:cd:ef"])
def test_parse_gtfs_time_rejects_bad_values(value):
    with pytest.raises(ValueError):
        parse_gtfs_time(value)


def test_reference_is_midnight_on_a_normal_day():
    assert service_day_reference("20261014") == midnight(2026, 10, 14)


def test_reference_is_noon_minus_12h_on_dst_day():
    # Nov 1, 2026: clocks go back at 02:00. Midnight is EDT, noon is EST, so they differ by 1 h.
    ref = service_day_reference("20261101")
    assert ref == int(datetime(2026, 11, 1, 12, tzinfo=MONTREAL).timestamp()) - 12 * 3600
    assert ref - midnight(2026, 11, 1) == 3600
    # 12:00:00 in stop_times is local noon on that day
    assert local_weekday_hour(scheduled_epoch("20261101", 12 * 3600)) == (6, 12)


def test_times_after_midnight_belong_to_the_service_day():
    t = scheduled_epoch("20261014", parse_gtfs_time("25:10:00"))
    assert datetime.fromtimestamp(t, MONTREAL) == datetime(2026, 10, 15, 1, 10, tzinfo=MONTREAL)
    assert local_weekday_hour(t) == (3, 1)  # Thursday 01:00


def test_delay_sign():
    assert compute_delay_s(1000, 940) == 60  # late
    assert compute_delay_s(940, 1000) == -60  # early


@pytest.mark.parametrize("delay, expected", [
    (-61, False), (-60, True), (0, True), (300, True), (301, False),
])
def test_on_time_window(delay, expected):
    assert is_on_time(delay) is expected


def test_percentile_matches_linear_interpolation():
    xs = [10, 20, 30, 40]
    assert percentile(xs, 0) == 10
    assert percentile(xs, 50) == 25
    assert percentile(xs, 90) == pytest.approx(37)
    assert percentile(xs, 100) == 40
    with pytest.raises(ValueError):
        percentile([], 50)


def obs(rel, delay):
    # scheduled_arrival = 0, so the predicted arrival equals the delay
    return StopObservation("20261014", "t", "13", 0, "s", 1, 0, delay, delay, rel, "v", 2, 8)


def test_summarize():
    rows = [obs(SCHEDULED, 0), obs(SCHEDULED, 120), obs(SCHEDULED, 600), obs(SCHEDULED, -90),
            obs(SKIPPED, None), obs(CANCELED, None)]
    s = summarize(rows)
    assert s.sample_count == 4
    assert s.on_time_pct == 50  # 0 and 120 are on time, 600 and -90 are not
    assert s.mean_delay_s == pytest.approx(157.5)
    assert s.p50_delay_s == 60
    assert s.cancel_rate == pytest.approx(2 / 6)


def test_summarize_only_cancellations():
    s = summarize([obs(CANCELED, None)])
    assert (s.sample_count, s.on_time_pct, s.cancel_rate) == (0, None, 1.0)
    assert summarize([]).cancel_rate is None

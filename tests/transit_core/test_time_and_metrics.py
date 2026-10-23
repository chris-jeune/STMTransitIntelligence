from datetime import datetime

import pytest

from transit_core.gtfs_time import (MONTREAL, local_weekday_hour, parse_gtfs_time,
                                    scheduled_epoch, service_day_reference)
import statistics

from transit_core.metrics import (ANOMALY_Z, anomaly_z_score, compute_delay_s, is_on_time,
                                 median_absolute_deviation, percentile, reliability_score,
                                 robust_z_score, summarize)
from transit_core.schemas import CANCELED, SCHEDULED, SKIPPED, Baseline, StopObservation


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
    assert s.mad_delay_s == 105  # |d - 60| = 60, 60, 540, 150 -> median 105
    assert s.cancel_rate == pytest.approx(2 / 6)
    assert s.reliability_score == pytest.approx(100 * 2 / 6)  # 2 on time of 6 visits


def test_summarize_only_cancellations():
    s = summarize([obs(CANCELED, None)])
    assert (s.sample_count, s.on_time_pct, s.cancel_rate) == (0, None, 1.0)
    assert summarize([]).cancel_rate is None


def test_median_absolute_deviation():
    assert median_absolute_deviation([1, 1, 2, 2, 4, 6, 9]) == 1  # median 2, |x - 2| median 1


def test_robust_z_score_and_mad_floor():
    assert robust_z_score(480, 120, 90) == pytest.approx(0.6745 * 360 / 90)
    # MAD 0 (stop almost always exactly on time): the 30 s floor applies
    assert robust_z_score(60, 0, 0) == pytest.approx(0.6745 * 60 / 30)
    assert robust_z_score(-60, 0, 60) < 0  # earlier than usual


def baseline(sample_count=100, p50=60.0, mad=60.0):
    return Baseline(route_id="202", stop_id="54908", weekday=2, hour=17, on_time_pct=90.0,
                    mean_delay_s=80.0, p50_delay_s=p50, p90_delay_s=300.0, mad_delay_s=mad,
                    cancel_rate=0.02, headway_cv=None, bunching_pct=None, excess_wait_s=None,
                    sample_count=sample_count, window="last 28 days", computed_at="2026-10-16T00:00:00Z")


def test_anomaly_z_score():
    z = anomaly_z_score(600, baseline())
    assert z == pytest.approx(0.6745 * 540 / 60) and z >= ANOMALY_Z
    assert anomaly_z_score(120, baseline()) < ANOMALY_Z
    assert anomaly_z_score(600, baseline(sample_count=29)) is None  # too little history
    assert anomaly_z_score(600, baseline(mad=None)) is None


def test_robust_z_is_not_masked_by_outliers():
    # a normal stop (30-90 s late) whose history contains one trip 66 min late
    history = [30, 45, 60, 60, 75, 90] * 5 + [3978]
    observed = 600
    classic = (observed - statistics.mean(history)) / statistics.stdev(history)
    robust = robust_z_score(observed, percentile(history, 50), median_absolute_deviation(history))
    assert classic < 1  # the outlier inflates the std: 10 min late looks normal
    assert robust >= ANOMALY_Z  # the robust score still flags it


def test_reliability_score_counts_every_failure_kind():
    rows = [obs(SCHEDULED, 0), obs(SCHEDULED, 300),  # on time (edge of the window)
            obs(SCHEDULED, 301), obs(SCHEDULED, -61),  # late, early
            obs(SKIPPED, None), obs(CANCELED, None)]
    assert reliability_score(rows) == pytest.approx(100 * 2 / 6)
    assert reliability_score([obs(SCHEDULED, 10)]) == 100
    assert reliability_score([obs(CANCELED, None)]) == 0
    assert reliability_score([]) is None
    assert summarize(rows).reliability_score == reliability_score(rows)


def test_anomaly_uses_the_pooled_reference_when_the_cell_is_thin():
    from transit_core.metrics import anomaly_reference
    thin = baseline(sample_count=10, p50=500.0, mad=10.0)
    assert anomaly_reference(thin) is None  # no pooled reference stored: too few samples
    thin.anomaly_p50_s, thin.anomaly_mad_s, thin.anomaly_sample_count, thin.anomaly_scope = 60.0, 60.0, 80, "day_type_hour"
    assert anomaly_reference(thin) == (60.0, 60.0, "day_type_hour")
    assert anomaly_z_score(600, thin) == pytest.approx(0.6745 * 540 / 60)  # judged against the pool, not 500 s
    assert anomaly_reference(baseline())[2] == "cell"  # rows written before the fallback still work


@pytest.mark.parametrize("weekday, hour, expected", [
    (0, 0, ("weekday", "night")), (2, 8, ("weekday", "am_peak")), (2, 9, ("weekday", "midday")),
    (2, 15, ("weekday", "pm_peak")), (2, 23, ("weekday", "evening")), (5, 12, ("saturday", "midday")),
    (6, 17, ("sunday", "pm_peak")),
])
def test_pooling_groups(weekday, hour, expected):
    from transit_core.gtfs_time import day_type, period
    assert (day_type(weekday), period(hour)) == expected

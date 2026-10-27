"""Metric formulas. v1 calls these directly and v2's agent tools wrap them, so both return the
same numbers (the canary correctness check depends on it).

On-time window: 1 min early to 5 min late. This is the team's proposal (CLAUDE.md); agencies
differ, so the report states it explicitly.

Anomalies use a robust z-score (median and MAD) rather than mean and standard deviation: delays
are skewed (rarely early, often very late) and contain extreme outliers (a trip 66 min late), which
inflate the standard deviation and hide real anomalies.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone

from .schemas import CANCELED, SKIPPED, Baseline, RouteSummary, StopObservation

ON_TIME_EARLY_S = 60
ON_TIME_LATE_S = 300

# Anomaly rule (robust z-score). Thresholds are starting points, to tune on real history.
MAD_FLOOR_S = 30  # stops that are almost always on time have MAD ~ 0; don't divide by it
ANOMALY_Z = 3.5  # usual cutoff for the robust (modified) z-score
MIN_BASELINE_SAMPLES = 30
_MAD_TO_STD = 0.6745  # makes the robust z comparable to a classic z on normal data


def compute_delay_s(predicted: int, scheduled: int) -> int:
    """Positive = late, negative = early."""
    return int(predicted) - int(scheduled)


def is_on_time(delay_s: int, early_s: int = ON_TIME_EARLY_S, late_s: int = ON_TIME_LATE_S) -> bool:
    return -early_s <= delay_s <= late_s


def percentile(values: Sequence[float], q: float) -> float:
    """Linear interpolation between closest ranks (numpy's default), q in [0, 100]."""
    if not values:
        raise ValueError("percentile of empty sequence")
    if not 0 <= q <= 100:
        raise ValueError("q must be in [0, 100]")
    xs = sorted(values)
    pos = (len(xs) - 1) * q / 100
    lo, hi = math.floor(pos), math.ceil(pos)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def median_absolute_deviation(values: Sequence[float]) -> float:
    """median(|x - median(x)|): the robust counterpart of the standard deviation."""
    m = percentile(values, 50)
    return percentile([abs(x - m) for x in values], 50)


def robust_z_score(observed_s: float, median_s: float, mad_s: float,
                   mad_floor_s: float = MAD_FLOOR_S) -> float:
    """0.6745 x (observed - median) / max(MAD, floor). Positive = later than usual."""
    return _MAD_TO_STD * (observed_s - median_s) / max(mad_s, mad_floor_s)


def anomaly_reference(baseline: Baseline) -> tuple[float, float, str] | None:
    """(median, MAD, scope) a live delay at this cell is judged against, or None if too few samples.

    A weekday x hour cell sees only ~8 days in a 56-day window, so some cells have < 30 samples. The
    batch job then stores a pooled reference in the row (anomaly_*): the same hour over the day type
    (e.g. all weekdays at 23:00), else the day type's period (e.g. Saturday evening). Rows without it
    fall back to the cell's own statistics when those are big enough.
    """
    if baseline.anomaly_p50_s is not None and baseline.anomaly_mad_s is not None:
        return baseline.anomaly_p50_s, baseline.anomaly_mad_s, baseline.anomaly_scope or "cell"
    if (baseline.sample_count >= MIN_BASELINE_SAMPLES
            and baseline.p50_delay_s is not None and baseline.mad_delay_s is not None):
        return baseline.p50_delay_s, baseline.mad_delay_s, "cell"
    return None


def anomaly_z_score(observed_delay_s: int, baseline: Baseline) -> float | None:
    """Robust z of a live delay against its anomaly reference, or None if there isn't one.

    The delay is anomalous when abs(result) >= ANOMALY_Z.
    """
    ref = anomaly_reference(baseline)
    return None if ref is None else robust_z_score(observed_delay_s, ref[0], ref[1])


def reliability_score(observations: Iterable[StopObservation]) -> float | None:
    """% of scheduled stop visits served on time: on-time arrivals / all observed stop visits.

    Late, early, SKIPPED and CANCELED visits all count as failures, so on-time performance and
    cancellations combine in one number without weights. Trips missing from the feed are not
    counted (analysis D6). On very frequent routes this is harsher than riders' experience
    (gaps matter more than punctuality there); see the headway fields in Baselines.
    """
    total = on_time = 0
    for o in observations:
        if o.schedule_relationship in (SKIPPED, CANCELED):
            total += 1
        elif o.delay_s is not None:
            total += 1
            on_time += is_on_time(o.delay_s)
    return 100 * on_time / total if total else None


@dataclass(frozen=True, slots=True)
class DelaySummary:
    """Aggregate over a group of StopObservations (e.g. one Baselines key or one route)."""

    sample_count: int  # rows with a delay (SCHEDULED rows)
    on_time_pct: float | None  # 0-100, over sample_count
    mean_delay_s: float | None
    p50_delay_s: float | None
    p90_delay_s: float | None
    mad_delay_s: float | None
    cancel_rate: float | None  # (SKIPPED + CANCELED) / all rows, 0-1
    reliability_score: float | None  # 0-100, see reliability_score()


def summarize(observations: Iterable[StopObservation]) -> DelaySummary:
    delays: list[int] = []
    total = cancelled = 0
    for o in observations:
        total += 1
        if o.schedule_relationship in (SKIPPED, CANCELED):
            cancelled += 1
        elif o.delay_s is not None:
            delays.append(o.delay_s)
    if not delays:
        return DelaySummary(0, None, None, None, None, None, cancelled / total if total else None,
                            0.0 if total else None)
    return DelaySummary(
        sample_count=len(delays),
        on_time_pct=100 * sum(is_on_time(d) for d in delays) / len(delays),
        mean_delay_s=sum(delays) / len(delays),
        p50_delay_s=percentile(delays, 50),
        p90_delay_s=percentile(delays, 90),
        mad_delay_s=median_absolute_deviation(delays),
        cancel_rate=cancelled / total,
        reliability_score=100 * sum(is_on_time(d) for d in delays) / total,
    )


# --- route summaries -----------------------------------------------------------------------------

SUMMARY_WINDOW_S = 7 * 86400
TREND_DELTA_PTS = 2.0  # reliability change (percentage points) that counts as a trend
MIN_TREND_VISITS = 100  # stop visits needed in each week before a trend is reported


def route_summaries(observations: Iterable[StopObservation], now: int,
                    computed_at: str | None = None) -> list[RouteSummary]:
    """One RouteSummary per route with stop visits in the last 7 days (by scheduled_arrival).

    reliability_score, on_time_pct_7d and cancel_rate_7d cover [now - 7 d, now). trend compares
    this week's reliability with the 7 days before: more than +2 points is "improving", less than
    -2 "worsening", otherwise "stable"; None when either week has fewer than 100 stop visits.
    Pass the last 14 days of observations.
    """
    this_week: dict[str, list[StopObservation]] = defaultdict(list)
    last_week: dict[str, list[StopObservation]] = defaultdict(list)
    for o in observations:
        age = now - o.scheduled_arrival
        if 0 <= age < SUMMARY_WINDOW_S:
            this_week[o.route_id].append(o)
        elif SUMMARY_WINDOW_S <= age < 2 * SUMMARY_WINDOW_S:
            last_week[o.route_id].append(o)

    stamp = computed_at or datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = []
    for route, rows in sorted(this_week.items()):
        s = summarize(rows)
        before = last_week.get(route, [])
        trend = None
        if len(rows) >= MIN_TREND_VISITS and len(before) >= MIN_TREND_VISITS:
            delta = s.reliability_score - reliability_score(before)
            trend = "improving" if delta > TREND_DELTA_PTS else "worsening" if delta < -TREND_DELTA_PTS else "stable"
        out.append(RouteSummary(route, s.reliability_score, s.on_time_pct, s.cancel_rate, trend, stamp))
    return out

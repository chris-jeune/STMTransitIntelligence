"""Metric formulas. v1 calls these directly and v2's agent tools wrap them, so both return the
same numbers (the canary correctness check depends on it).

On-time window: 1 min early to 5 min late. This is the team's proposal (CLAUDE.md); agencies
differ, so the report states it explicitly.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from .schemas import CANCELED, SKIPPED, StopObservation

ON_TIME_EARLY_S = 60
ON_TIME_LATE_S = 300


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


@dataclass(frozen=True, slots=True)
class DelaySummary:
    """Aggregate over a group of StopObservations (e.g. one Baselines key or one route)."""

    sample_count: int  # rows with a delay (SCHEDULED rows)
    on_time_pct: float | None  # 0-100, over sample_count
    mean_delay_s: float | None
    p50_delay_s: float | None
    p90_delay_s: float | None
    cancel_rate: float | None  # (SKIPPED + CANCELED) / all rows, 0-1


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
        return DelaySummary(0, None, None, None, None, cancelled / total if total else None)
    return DelaySummary(
        sample_count=len(delays),
        on_time_pct=100 * sum(is_on_time(d) for d in delays) / len(delays),
        mean_delay_s=sum(delays) / len(delays),
        p50_delay_s=percentile(delays, 50),
        p90_delay_s=percentile(delays, 90),
        cancel_rate=cancelled / total,
    )

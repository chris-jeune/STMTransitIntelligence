"""
v1's deterministic explanation template.

v2 uses an LLM instead, but its `explanation` field must live in the
same JSON slot — that's the whole point of the contract.
"""

from typing import Any


_TREND_WORDS = {
    "improving": "improving",
    "stable": "stable",
    "worsening": "getting worse",
}


def explanation_template(
    metrics: dict[str, Any],
    alert_count: int,
    anomaly_count: int,
) -> str:
    """
    Build a 2–4 sentence explanation from metrics + counts.

    `metrics` must include: route_id, reliability_score, on_time_pct_7d, trend.
    """
    trend_word = _TREND_WORDS.get(metrics["trend"], metrics["trend"])

    parts = [
        f"Route {metrics['route_id']} is {metrics['on_time_pct_7d']:.1f}% on time "
        f"over the last 7 days, with a reliability score of "
        f"{metrics['reliability_score']:.2f}. The trend is {trend_word}."
    ]

    if anomaly_count:
        noun = "anomaly" if anomaly_count == 1 else "anomalies"
        parts.append(f"{anomaly_count} recent {noun} detected.")

    if alert_count:
        noun = "alert" if alert_count == 1 else "alerts"
        parts.append(f"{alert_count} active service {noun}.")

    return " ".join(parts)
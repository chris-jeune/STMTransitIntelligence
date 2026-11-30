"""
v1's deterministic explanation templates: explanation_template for the reliability endpoint, explain() for
the others.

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

def _seconds(s: float) -> str:
    m, sec = divmod(int(round(abs(s))), 60)
    return f"{m} min {sec} s" if m else f"{sec} s"


def explain(name: str, route_id: str, results: dict[str, Any], stop_id: str | None = None) -> str:
    """One or two factual sentences for the endpoint `name` (contracts/endpoints.py), from its tool results."""
    if name == "reliability":
        r = results
        return explanation_template(r["route_reliability"], len(r["alerts"].get("alerts", [])),
                                    len(r["anomalies"].get("anomalies", [])))
    if name == "live":
        live = results["live_status"]
        if not live["vehicle_count"]:
            return f"No bus of route {route_id} is in service right now."
        noun = "bus is" if live["vehicle_count"] == 1 else "buses are"
        text = f"{live['vehicle_count']} {noun} in service on route {route_id}."
        if live["mean_delay_s"] is not None:
            late = live["mean_delay_s"]
            text += f" On average they are {_seconds(late)} {'late' if late >= 0 else 'early'}."
        return text
    if name == "stop":
        cells = results["stop_reliability"]["cells"]
        rated = [c for c in cells if c["on_time_pct"] is not None]
        text = f"Stop {stop_id} on route {route_id} has {len(cells)} weekday and hour baselines."
        if rated:
            worst = min(rated, key=lambda c: (c["on_time_pct"], c["weekday"], c["hour"]))
            text += (f" It is least punctual on {_DAYS[worst['weekday']]} at {worst['hour']}:00 "
                     f"({worst['on_time_pct']:.1f}% on time).")
        return text
    if name == "segments":
        segs = results["segment_delays"]["segments"]
        if not segs:
            return f"No segment delays are recorded for route {route_id}."
        top = segs[0]
        return (f"Route {route_id} gains the most delay between stops {top['from_stop_id']} and "
                f"{top['to_stop_id']}: {_seconds(top['mean_delay_change_s'])} on average.")
    if name == "crowding":
        c = results["crowding"]
        return f"On route {route_id}, {c['crowded_pct']:.1f}% of bus observations are standing room only or fuller."
    if name == "prediction_accuracy":
        p = results["prediction_accuracy"]
        return (f"STM's arrival predictions for route {route_id} are off by "
                f"{_seconds(p['mean_abs_error_s'])} on average.")
    raise ValueError(f"unknown endpoint {name}")


_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

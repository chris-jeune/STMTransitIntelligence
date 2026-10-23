"""
The three tools exposed by transit_core.

v1 calls these functions directly.
v2 wraps them as LLM tools (OpenAI tool-calling).

Every tool returns a dict. No exceptions cross this boundary — errors
are returned as {"error": "..."} so both v1 and v2 can translate them
into HTTP 404/500 consistently.
"""

from typing import Any

from . import config
from .db import fetch_route_summary, fetch_recent_anomalies, fetch_active_alerts


def route_reliability(route_id: str) -> dict[str, Any]:
    """Return reliability metrics for a route, or {'error': ...}."""
    summary = fetch_route_summary(route_id)
    if summary is None:
        return {"error": f"No RouteSummary for route_id={route_id}"}

    raw_score = float(summary["reliability_score"])
    score = raw_score / 100.0 if raw_score > 1.0 else raw_score

    return {
        "route_id": summary["route_id"],
        "reliability_score": score,
        "on_time_pct_7d": float(summary["on_time_pct_7d"]),
        "cancel_rate_7d": float(summary["cancel_rate_7d"]),
        "trend": summary.get("trend", "stable"),
        "computed_at": summary["computed_at"],
    }


def anomalies(route_id: str, hours: int = 24) -> dict[str, Any]:
    """Return {'anomalies': [...]} for a route (empty list is valid)."""
    items = fetch_recent_anomalies(route_id, hours=hours)
    return {
        "anomalies": [
            {
                "detected_at": a.get("detected_at", ""),
                "stop_id": a.get("stop_id", ""),
                "observed_delay_s": float(a.get("observed_delay_s", 0)),
                "baseline_delay_s": float(a.get("baseline_delay_s", 0)),
                "z_score": float(a.get("z_score", 0)),
            }
            for a in items
        ]
    }


def alerts(route_id: str) -> dict[str, Any]:
    """Return {'alerts': [...]} for a route (empty list is valid)."""
    items = fetch_active_alerts(route_id)
    return {
        "alerts": [
            {
                "alert_key": a.get("alert_key", ""),
                "cause": a.get("cause", ""),
                "header_fr": a.get("header_fr", ""),
                "header_en": a.get("header_en"),
                "description_fr": a.get("description_fr"),
                "description_en": a.get("description_en"),
                "start": int(a.get("start", 0)),
                "end": int(a.get("end", 0)),
                "status": a.get("status", "active"),
            }
            for a in items
        ]
    }
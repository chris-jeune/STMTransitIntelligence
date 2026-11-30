"""
transit_core — shared library for v1 and v2.

Public API:
    config.MOCK_MODE        — the master on/off switch
    tools (one per table)   — route_reliability, anomalies, alerts, live_status, stop_reliability,
                              segment_delays, crowding, prediction_accuracy
    TOOLS                   — name -> function, for v1's handlers and v2's agent
    explanation_template(...), explain(...)  — v1's deterministic explanations
"""

from .config import MOCK_MODE
from .tools import (
    alerts,
    anomalies,
    crowding,
    live_status,
    prediction_accuracy,
    route_reliability,
    segment_delays,
    stop_reliability,
)
from .templates import explain, explanation_template

# Every tool takes the route id; stop_reliability also takes the stop id.
TOOLS = {
    "route_reliability": route_reliability,
    "anomalies": anomalies,
    "alerts": alerts,
    "live_status": live_status,
    "stop_reliability": stop_reliability,
    "segment_delays": segment_delays,
    "crowding": crowding,
    "prediction_accuracy": prediction_accuracy,
}


def call(tool: str, route_id: str, stop_id: str | None = None) -> dict:
    """Run one tool by name (the stop id only matters to stop_reliability)."""
    if tool == "stop_reliability":
        return stop_reliability(route_id, stop_id or "")
    return TOOLS[tool](route_id)


__all__ = [
    "MOCK_MODE", "TOOLS", "call", "explain", "explanation_template",
    "alerts", "anomalies", "crowding", "live_status", "prediction_accuracy", "route_reliability",
    "segment_delays", "stop_reliability",
]

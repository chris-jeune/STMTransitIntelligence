"""
transit_core — shared library for v1 and v2.

Public API:
    config.MOCK_MODE        — the master on/off switch
    route_reliability(...)  — reliability metrics tool
    anomalies(...)          — recent anomalies tool
    alerts(...)             — active alerts tool
    explanation_template(...)  — v1's deterministic explanation builder
"""

from .config import MOCK_MODE
from .tools import route_reliability, anomalies, alerts
from .templates import explanation_template

__all__ = [
    "MOCK_MODE",
    "route_reliability",
    "anomalies",
    "alerts",
    "explanation_template",
]
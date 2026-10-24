"""
Deterministic mock fixtures used when config.MOCK_MODE is True.

Shapes match the DynamoDB item structure from the data model:

  RouteSummary  →  PK route_id
  Anomalies     →  PK route_id, SK detected_at
  Alerts        →  PK route_short_name, SK alert_key
                   (mocked here as if route_short_name == route_id)

Unknown route_id → returns None (so the tool can 404, matching real behavior).
"""

from typing import Any, Optional


ROUTE_SUMMARIES: dict[str, dict[str, Any]] = {
    "42": {
        "route_id": "42",
        "reliability_score": 0.87,
        "on_time_pct_7d": 91.2,
        "cancel_rate_7d": 0.03,
        "trend": "improving",
        "computed_at": "2026-10-17T12:00:00Z",
    },
    "51": {
        "route_id": "51",
        "reliability_score": 0.62,
        "on_time_pct_7d": 71.4,
        "cancel_rate_7d": 0.08,
        "trend": "worsening",
        "computed_at": "2026-10-17T12:00:00Z",
    },
}


ANOMALIES: dict[str, list[dict[str, Any]]] = {
    "42": [
        {
            "detected_at": "2026-10-17T10:15:00Z",
            "stop_id": "52431",
            "observed_delay_s": 420.0,
            "baseline_delay_s": 60.0,
            "z_score": 3.8,
        },
        {
            "detected_at": "2026-10-17T08:42:00Z",
            "stop_id": "52418",
            "observed_delay_s": 240.0,
            "baseline_delay_s": 45.0,
            "z_score": 2.9,
        },
    ],
    "51": [
        {
            "detected_at": "2026-10-17T11:05:00Z",
            "stop_id": "51022",
            "observed_delay_s": 900.0,
            "baseline_delay_s": 120.0,
            "z_score": 5.1,
        },
    ],
}


ALERTS: dict[str, list[dict[str, Any]]] = {
    "42": [
        {
            "alert_key": "a1b2c3d4",
            "cause": "CONSTRUCTION",
            "header_fr": "Travaux — détour sur Mont-Royal",
            "header_en": "Construction — detour on Mont-Royal",
            "description_fr": "Arrêts déviés entre Saint-Denis et Papineau.",
            "description_en": "Stops rerouted between Saint-Denis and Papineau.",
            "start": 1729000000,
            "end": 1729600000,
            "status": "active",
        },
    ],
    "51": [],
}


def get_route_summary(route_id: str) -> Optional[dict[str, Any]]:
    return ROUTE_SUMMARIES.get(route_id)


def get_anomalies(route_id: str, limit: int = 10) -> list[dict[str, Any]]:
    return ANOMALIES.get(route_id, [])[:limit]


def get_alerts(route_id: str) -> list[dict[str, Any]]:
    return ALERTS.get(route_id, [])
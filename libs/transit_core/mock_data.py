"""
Deterministic mock fixtures used when config.MOCK_MODE is True.

Shapes match the DynamoDB item structure from the data model:

  RouteSummary  →  PK route_id
  Anomalies     →  PK route_id, SK detected_at
  Alerts        →  PK route_short_name, SK alert_key
                   (mocked here as if route_short_name == route_id)
  LiveState, Baselines, SegmentDelays, Crowding, PredictionAccuracy → PK route_id
                   (route 42 has everything; route 51 has no bus in service and no crowding data)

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


FAR_TTL = 4102444800  # 2100-01-01: mock buses never expire

LIVE_STATE: dict[str, list[dict[str, Any]]] = {
    "42": [
        {"route_id": "42", "vehicle_id": "40231", "trip_id": "283114567", "current_stop_id": "52431", "delay_s": 240,
         "status": "IN_TRANSIT_TO", "occupancy_status": "STANDING_ROOM_ONLY", "latitude": 45.5231,
         "longitude": -73.5817, "bearing": 52.0, "updated_at": "2026-10-17T12:04:30Z", "ttl": FAR_TTL},
        {"route_id": "42", "vehicle_id": "39108", "trip_id": "283114570", "current_stop_id": "52418", "delay_s": 60,
         "status": "STOPPED_AT", "occupancy_status": "MANY_SEATS_AVAILABLE", "latitude": 45.5302,
         "longitude": -73.5701, "bearing": None, "updated_at": "2026-10-17T12:04:10Z", "ttl": FAR_TTL},
        {"route_id": "42", "vehicle_id": "41777", "trip_id": "283114573", "current_stop_id": "52402", "delay_s": None,
         "status": "IN_TRANSIT_TO", "occupancy_status": None, "latitude": 45.5368,
         "longitude": -73.5622, "bearing": 233.0, "updated_at": "2026-10-17T12:03:50Z", "ttl": FAR_TTL},
        {"route_id": "42", "vehicle_id": "38001", "trip_id": "283114501", "current_stop_id": "52400", "delay_s": 30,
         "status": "STOPPED_AT", "occupancy_status": "FEW_SEATS_AVAILABLE", "latitude": 45.54,
         "longitude": -73.56, "bearing": 0.0, "updated_at": "2026-10-17T11:40:00Z", "ttl": 1729166400},  # expired
    ],
}

_CELL = {"window": "last 56 days", "computed_at": "2026-10-12T07:20:00Z"}

BASELINES: dict[str, list[dict[str, Any]]] = {
    "42": [
        {"route_id": "42", "sk": "52431#0#8", "stop_id": "52431", "weekday": 0, "hour": 8, "on_time_pct": 78.5,
         "mean_delay_s": 162.0, "p50_delay_s": 120.0, "p90_delay_s": 410.0, "cancel_rate": 0.01, "headway_cv": 0.42,
         "bunching_pct": 12.5, "excess_wait_s": 95.0, "sample_count": 48, **_CELL},
        {"route_id": "42", "sk": "52431#0#17", "stop_id": "52431", "weekday": 0, "hour": 17, "on_time_pct": 64.0,
         "mean_delay_s": 255.0, "p50_delay_s": 210.0, "p90_delay_s": 620.0, "cancel_rate": 0.02, "headway_cv": 0.61,
         "bunching_pct": 21.0, "excess_wait_s": 180.0, "sample_count": 52, **_CELL},
        {"route_id": "42", "sk": "52431#5#10", "stop_id": "52431", "weekday": 5, "hour": 10, "on_time_pct": 91.0,
         "mean_delay_s": 48.0, "p50_delay_s": 30.0, "p90_delay_s": 150.0, "cancel_rate": 0.0, "headway_cv": None,
         "bunching_pct": None, "excess_wait_s": None, "sample_count": 12, **_CELL},
    ],
    "51": [
        {"route_id": "51", "sk": "51022#2#18", "stop_id": "51022", "weekday": 2, "hour": 18, "on_time_pct": 55.0,
         "mean_delay_s": 330.0, "p50_delay_s": 280.0, "p90_delay_s": 820.0, "cancel_rate": 0.06, "headway_cv": 0.7,
         "bunching_pct": 25.0, "excess_wait_s": 240.0, "sample_count": 40, **_CELL},
    ],
}

SEGMENT_DELAYS: dict[str, list[dict[str, Any]]] = {
    "42": [
        {"route_id": "42", "direction_id": 0, "from_stop_id": "52418", "to_stop_id": "52431", "weekday": 0, "hour": 8,
         "mean_delay_change_s": 45.0, "p50_delay_change_s": 30.0, "p90_delay_change_s": 120.0, "sample_count": 40, **_CELL},
        {"route_id": "42", "direction_id": 0, "from_stop_id": "52418", "to_stop_id": "52431", "weekday": 0, "hour": 17,
         "mean_delay_change_s": 75.0, "p50_delay_change_s": 60.0, "p90_delay_change_s": 180.0, "sample_count": 60, **_CELL},
        {"route_id": "42", "direction_id": 0, "from_stop_id": "52402", "to_stop_id": "52418", "weekday": 0, "hour": 8,
         "mean_delay_change_s": 12.0, "p50_delay_change_s": 10.0, "p90_delay_change_s": 40.0, "sample_count": 50, **_CELL},
        {"route_id": "42", "direction_id": 1, "from_stop_id": "52431", "to_stop_id": "52418", "weekday": 0, "hour": 8,
         "mean_delay_change_s": -8.0, "p50_delay_change_s": -5.0, "p90_delay_change_s": 20.0, "sample_count": 30, **_CELL},
    ],
    "51": [
        {"route_id": "51", "direction_id": 0, "from_stop_id": "51010", "to_stop_id": "51022", "weekday": 2, "hour": 18,
         "mean_delay_change_s": 95.0, "p50_delay_change_s": 80.0, "p90_delay_change_s": 260.0, "sample_count": 35, **_CELL},
    ],
}

CROWDING: dict[str, list[dict[str, Any]]] = {
    "42": [
        {"route_id": "42", "direction_id": 0, "weekday": 0, "hour": 8, "crowded_pct": 35.0,
         "occupancy_pct": {"MANY_SEATS_AVAILABLE": 25.0, "FEW_SEATS_AVAILABLE": 40.0, "STANDING_ROOM_ONLY": 35.0},
         "sample_count": 80, **_CELL},
        {"route_id": "42", "direction_id": 0, "weekday": 0, "hour": 13, "crowded_pct": 5.0,
         "occupancy_pct": {"MANY_SEATS_AVAILABLE": 80.0, "FEW_SEATS_AVAILABLE": 15.0, "STANDING_ROOM_ONLY": 5.0},
         "sample_count": 20, **_CELL},
    ],
}

PREDICTION_ACCURACY: dict[str, list[dict[str, Any]]] = {
    "42": [
        {"route_id": "42", "horizon": "00-05", "mean_abs_error_s": 38.0, "p90_abs_error_s": 95.0, "bias_s": -12.0,
         "sample_count": 300, **_CELL},
        {"route_id": "42", "horizon": "05-10", "mean_abs_error_s": 78.0, "p90_abs_error_s": 190.0, "bias_s": -30.0,
         "sample_count": 100, **_CELL},
    ],
    "51": [
        {"route_id": "51", "horizon": "00-05", "mean_abs_error_s": 52.0, "p90_abs_error_s": 140.0, "bias_s": -20.0,
         "sample_count": 120, **_CELL},
    ],
}


def get_route_summary(route_id: str) -> Optional[dict[str, Any]]:
    return ROUTE_SUMMARIES.get(route_id)


def get_anomalies(route_id: str, limit: int = 10) -> list[dict[str, Any]]:
    return ANOMALIES.get(route_id, [])[:limit]


def get_alerts(route_id: str) -> list[dict[str, Any]]:
    return ALERTS.get(route_id, [])

def get_live_state(route_id: str) -> list[dict[str, Any]]:
    return LIVE_STATE.get(route_id, [])


def get_stop_baselines(route_id: str, stop_id: str) -> list[dict[str, Any]]:
    return [c for c in BASELINES.get(route_id, []) if c["stop_id"] == stop_id]


def get_segment_delays(route_id: str) -> list[dict[str, Any]]:
    return SEGMENT_DELAYS.get(route_id, [])


def get_crowding(route_id: str) -> list[dict[str, Any]]:
    return CROWDING.get(route_id, [])


def get_prediction_accuracy(route_id: str) -> list[dict[str, Any]]:
    return PREDICTION_ACCURACY.get(route_id, [])

"""
The tools exposed by transit_core, one per DynamoDB table the API reads:

  route_reliability    RouteSummary        anomalies            Anomalies
  alerts               Alerts              live_status          LiveState
  stop_reliability     Baselines           segment_delays       SegmentDelays
  crowding             Crowding            prediction_accuracy  PredictionAccuracy

v1 calls these functions directly; v2's agent offers them to the model as tools. Both versions therefore get
the same numbers, rounded here, which is what the canary's correctness check compares.

Every tool returns a dict. No exceptions cross this boundary — errors
are returned as {"error": "..."} so both v1 and v2 can translate them
into HTTP 404/500 consistently.
"""

import time
from typing import Any, Optional

from .db import (
    fetch_active_alerts,
    fetch_crowding,
    fetch_live_state,
    fetch_prediction_accuracy,
    fetch_recent_anomalies,
    fetch_route_summary,
    fetch_segment_delays,
    fetch_stop_baselines,
)

SEGMENT_LIMIT = 10  # segments returned by segment_delays, most delay gained first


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

# --- the newer tables -------------------------------------------------------------------------------------

def _num(v: Any) -> Optional[float]:
    return None if v is None else float(v)


def _weighted(items: list[dict[str, Any]], field: str) -> Optional[float]:
    """Sample-weighted mean of `field`, rounded to 0.1 (None when nothing is weighted)."""
    pairs = [(float(i[field]), int(i.get("sample_count", 0))) for i in items if i.get(field) is not None]
    total = sum(n for _, n in pairs)
    return round(sum(v * n for v, n in pairs) / total, 1) if total else None


def _latest(items: list[dict[str, Any]]) -> tuple[str, str]:
    """(window, computed_at) of the newest weekly aggregate among the rows."""
    row = max(items, key=lambda i: str(i.get("computed_at", "")))
    return str(row.get("window", "")), str(row.get("computed_at", ""))


def live_status(route_id: str, now: Optional[float] = None) -> dict[str, Any]:
    """Buses in service now. Rows past their ttl are dropped (DynamoDB deletes expired rows late). An empty
    route is valid: no bus at night, or the pipeline is stopped."""
    now = time.time() if now is None else now
    rows = [i for i in fetch_live_state(route_id) if int(i.get("ttl", 0)) > now]
    vehicles = sorted(({
        "vehicle_id": str(i.get("vehicle_id", "")),
        "trip_id": str(i.get("trip_id", "")),
        "current_stop_id": str(i.get("current_stop_id", "")),
        "delay_s": None if i.get("delay_s") is None else int(i["delay_s"]),
        "status": str(i.get("status", "")),
        "occupancy_status": i.get("occupancy_status"),
        "latitude": float(i.get("latitude", 0)),
        "longitude": float(i.get("longitude", 0)),
        "bearing": _num(i.get("bearing")),
        "updated_at": str(i.get("updated_at", "")),
    } for i in rows), key=lambda v: v["vehicle_id"])
    delays = [v["delay_s"] for v in vehicles if v["delay_s"] is not None]
    return {
        "vehicles": vehicles,
        "vehicle_count": len(vehicles),
        "mean_delay_s": round(sum(delays) / len(delays), 1) if delays else None,
        "updated_at": max((v["updated_at"] for v in vehicles), default=None),
    }


def stop_reliability(route_id: str, stop_id: str) -> dict[str, Any]:
    """A stop's weekday x hour baseline cells, or {'error': ...} when the stop has none on this route."""
    items = fetch_stop_baselines(route_id, stop_id)
    if not items:
        return {"error": f"No Baselines for stop_id={stop_id} on route_id={route_id}"}
    window, computed_at = _latest(items)
    fields = ("on_time_pct", "mean_delay_s", "p50_delay_s", "p90_delay_s", "cancel_rate", "headway_cv",
              "bunching_pct", "excess_wait_s")
    cells = sorted(({"weekday": int(i["weekday"]), "hour": int(i["hour"]),
                     **{f: _num(i.get(f)) for f in fields}, "sample_count": int(i.get("sample_count", 0))}
                    for i in items), key=lambda c: (c["weekday"], c["hour"]))
    return {"stop_id": stop_id, "window": window, "computed_at": computed_at, "cells": cells}


def segment_delays(route_id: str, limit: int = SEGMENT_LIMIT) -> dict[str, Any]:
    """The segments where the route gains the most delay, each cell weighted by its sample count."""
    items = fetch_segment_delays(route_id)
    if not items:
        return {"error": f"No SegmentDelays for route_id={route_id}"}
    window, computed_at = _latest(items)
    groups: dict[tuple[int, str, str], list[dict[str, Any]]] = {}
    for i in items:
        groups.setdefault((int(i["direction_id"]), str(i["from_stop_id"]), str(i["to_stop_id"])), []).append(i)
    segments = [{"direction_id": d, "from_stop_id": a, "to_stop_id": b,
                 "mean_delay_change_s": _weighted(rows, "mean_delay_change_s") or 0.0,
                 "p90_delay_change_s": _weighted(rows, "p90_delay_change_s") or 0.0,
                 "sample_count": sum(int(r.get("sample_count", 0)) for r in rows)}
                for (d, a, b), rows in groups.items()]
    segments.sort(key=lambda g: (-g["mean_delay_change_s"], g["direction_id"], g["from_stop_id"], g["to_stop_id"]))
    return {"window": window, "computed_at": computed_at, "segments": segments[:limit]}


def crowding(route_id: str) -> dict[str, Any]:
    """Crowded share per direction x weekday x hour and route-wide, or {'error': ...}."""
    items = fetch_crowding(route_id)
    if not items:
        return {"error": f"No Crowding for route_id={route_id}"}
    window, computed_at = _latest(items)
    cells = sorted(({"direction_id": int(i["direction_id"]), "weekday": int(i["weekday"]), "hour": int(i["hour"]),
                     "crowded_pct": round(float(i.get("crowded_pct", 0)), 1),
                     "occupancy_pct": {k: round(float(v), 1) for k, v in sorted((i.get("occupancy_pct") or {}).items())},
                     "sample_count": int(i.get("sample_count", 0))} for i in items),
                   key=lambda c: (c["direction_id"], c["weekday"], c["hour"]))
    return {"crowded_pct": _weighted(cells, "crowded_pct") or 0.0, "window": window, "computed_at": computed_at,
            "cells": cells}


def prediction_accuracy(route_id: str) -> dict[str, Any]:
    """STM's prediction error per horizon and over all horizons, or {'error': ...}."""
    items = fetch_prediction_accuracy(route_id)
    if not items:
        return {"error": f"No PredictionAccuracy for route_id={route_id}"}
    window, computed_at = _latest(items)
    horizons = sorted(({"horizon": str(i["horizon"]),
                        "mean_abs_error_s": round(float(i.get("mean_abs_error_s", 0)), 1),
                        "p90_abs_error_s": round(float(i.get("p90_abs_error_s", 0)), 1),
                        "bias_s": round(float(i.get("bias_s", 0)), 1),
                        "sample_count": int(i.get("sample_count", 0))} for i in items),
                      key=lambda h: h["horizon"])
    return {"mean_abs_error_s": _weighted(horizons, "mean_abs_error_s") or 0.0, "window": window,
            "computed_at": computed_at, "horizons": horizons}

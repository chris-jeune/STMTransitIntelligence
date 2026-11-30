"""
The API's endpoints, shared by v1 and v2 so both register the same routes, parameters and response shapes
(a client cannot tell which version answered).

Each endpoint names the tool whose data it needs (`required`: its error is the endpoint's 404) and the tools
whose results fill its fields (`fills`). A version only supplies an `answer` callable:

    answer(name, route_id, stop_id, request) -> (results, explanation)

where `results` maps tool names to tool results (libs/transit_core/tools.py). v1 calls the tools itself and
writes the explanation from a template; v2 lets its agent choose tools and write the explanation, then fills the
rest. The numbers in every response come from `results`, never from the explanation.
"""

from dataclasses import dataclass
from typing import Any, Callable, Optional

from .publish import ROUTE_ID_PATTERN, STOP_ID_PATTERN
from .schemas import (
    AlertSummary,
    AnomalySummary,
    CrowdingResponse,
    ErrorResponse,
    LiveResponse,
    LiveVehicle,
    PredictionAccuracyResponse,
    ReliabilityResponse,
    SegmentDelaysResponse,
    StopReliabilityResponse,
)

Results = dict[str, dict[str, Any]]
Answer = Callable[[str, str, Optional[str], Any], tuple[Results, str]]  # the last argument is the fastapi.Request


@dataclass(frozen=True)
class Endpoint:
    path: str
    model: type
    required: str  # tool whose error means 404
    fills: tuple[str, ...]  # tools the response is built from
    summary: str


ENDPOINTS: dict[str, Endpoint] = {
    "reliability": Endpoint(
        "/routes/{route_id}/reliability", ReliabilityResponse, "route_reliability",
        ("route_reliability", "alerts", "anomalies", "live_status", "crowding", "prediction_accuracy"),
        "Get reliability metrics for a route"),
    "live": Endpoint(
        "/routes/{route_id}/live", LiveResponse, "live_status", ("live_status",),
        "Get the route's buses in service now"),
    "stop": Endpoint(
        "/routes/{route_id}/stops/{stop_id}/reliability", StopReliabilityResponse, "stop_reliability",
        ("stop_reliability",), "Get a stop's reliability by weekday and hour"),
    "segments": Endpoint(
        "/routes/{route_id}/segments", SegmentDelaysResponse, "segment_delays", ("segment_delays",),
        "Get the segments where the route gains the most delay"),
    "crowding": Endpoint(
        "/routes/{route_id}/crowding", CrowdingResponse, "crowding", ("crowding",),
        "Get how crowded the route's buses are"),
    "prediction_accuracy": Endpoint(
        "/routes/{route_id}/prediction-accuracy", PredictionAccuracyResponse, "prediction_accuracy",
        ("prediction_accuracy",), "Get how accurate STM's arrival predictions are on the route"),
}


def _optional(result: Optional[dict[str, Any]], field: str) -> Any:
    return None if not result or "error" in result else result.get(field)


def build(name: str, route_id: str, results: Results, explanation: str):
    """The endpoint's response model from tool results (the required tool has no error)."""
    r = results
    if name == "reliability":
        m = r["route_reliability"]
        live = r.get("live_status") or {}
        return ReliabilityResponse(
            route_id=route_id,
            reliability_score=m["reliability_score"],
            on_time_pct_7d=m["on_time_pct_7d"],
            cancel_rate_7d=m["cancel_rate_7d"],
            trend=m["trend"],
            computed_at=m["computed_at"],
            active_alerts=[AlertSummary(**a) for a in r["alerts"].get("alerts", [])],
            recent_anomalies=[AnomalySummary(**a) for a in r["anomalies"].get("anomalies", [])],
            live_vehicle_count=live.get("vehicle_count", 0),
            live_mean_delay_s=live.get("mean_delay_s"),
            live_updated_at=live.get("updated_at"),
            crowded_pct=_optional(r.get("crowding"), "crowded_pct"),
            prediction_error_s=_optional(r.get("prediction_accuracy"), "mean_abs_error_s"),
            explanation=explanation,
        )
    if name == "live":
        live = r["live_status"]
        return LiveResponse(route_id=route_id, vehicle_count=live["vehicle_count"], mean_delay_s=live["mean_delay_s"],
                            updated_at=live["updated_at"], vehicles=[LiveVehicle(**v) for v in live["vehicles"]],
                            explanation=explanation)
    result = dict(r[ENDPOINTS[name].required])
    return ENDPOINTS[name].model(route_id=route_id, **result, explanation=explanation)


def install(app, answer: Answer, before: Optional[Callable[[], None]] = None) -> None:
    """Register every endpoint on the FastAPI `app`. `before` runs first on each request (v2's fault injection).
    FastAPI is imported here, not at the top: scripts/canary.py reads ENDPOINTS without it."""
    from fastapi import HTTPException, Path, Request

    errors = {404: {"model": ErrorResponse, "description": "No data for this route (or stop)."},
              500: {"model": ErrorResponse, "description": "Unexpected failure."}}

    def respond(name: str, route_id: str, stop_id: Optional[str], request: Request):
        if before is not None:
            before()
        results, explanation = answer(name, route_id, stop_id, request)
        required = results.get(ENDPOINTS[name].required) or {"error": f"No data for route {route_id}"}
        if "error" in required:
            raise HTTPException(status_code=404, detail=required["error"])
        return build(name, route_id, results, explanation)

    def route(name: str):
        e = ENDPOINTS[name]
        return app.get(e.path, response_model=e.model, responses=errors, summary=e.summary)

    RouteId = Path(pattern=ROUTE_ID_PATTERN)
    StopId = Path(pattern=STOP_ID_PATTERN)

    @route("reliability")
    def get_reliability(request: Request, route_id: str = RouteId) -> ReliabilityResponse:
        return respond("reliability", route_id, None, request)

    @route("live")
    def get_live(request: Request, route_id: str = RouteId) -> LiveResponse:
        return respond("live", route_id, None, request)

    @route("stop")
    def get_stop_reliability(request: Request, route_id: str = RouteId, stop_id: str = StopId) -> StopReliabilityResponse:
        return respond("stop", route_id, stop_id, request)

    @route("segments")
    def get_segments(request: Request, route_id: str = RouteId) -> SegmentDelaysResponse:
        return respond("segments", route_id, None, request)

    @route("crowding")
    def get_crowding(request: Request, route_id: str = RouteId) -> CrowdingResponse:
        return respond("crowding", route_id, None, request)

    @route("prediction_accuracy")
    def get_prediction_accuracy(request: Request, route_id: str = RouteId) -> PredictionAccuracyResponse:
        return respond("prediction_accuracy", route_id, None, request)

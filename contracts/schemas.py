"""
API contract for the Transit Reliability Intelligence API.

This module is the SINGLE SOURCE OF TRUTH for the response shape.
Both v1 (deterministic) and v2 (AI agent) import from here. If a field
is added here, it MUST be populated (or explicitly null) by BOTH versions —
otherwise a client can tell which version served the request, which
breaks the strangler-facade contract.

Contract version: 0.3.0
OpenAPI title:   Transit Reliability Intelligence API
Endpoints:       GET /routes/{route_id}/reliability                  ReliabilityResponse
                 GET /routes/{route_id}/live                         LiveResponse
                 GET /routes/{route_id}/stops/{stop_id}/reliability  StopReliabilityResponse
                 GET /routes/{route_id}/segments                     SegmentDelaysResponse
                 GET /routes/{route_id}/crowding                     CrowdingResponse
                 GET /routes/{route_id}/prediction-accuracy          PredictionAccuracyResponse

Every response ends with `explanation`: a template in v1, written by the model in v2. It is the only field
whose wording may differ between the versions.

Note: LLM-specific telemetry (calls, tokens, cost) is NOT part of this
response. It goes to CloudWatch logs so it cannot leak version identity
to clients.
"""

from typing import Dict, Literal, List, Optional

from pydantic import BaseModel, ConfigDict, Field


# ---------------------------------------------------------------------------
# Enumerated values (kept as Literal so they appear in the OpenAPI spec)
# ---------------------------------------------------------------------------

Trend = Literal["improving", "stable", "worsening"]
AlertStatus = Literal["active", "resolved"]


EXPLANATION = (
    "Natural-language summary. Template-generated in v1; LLM-written in v2. Wording may differ: this is "
    "the only field that is allowed to vary between versions."
)


# ---------------------------------------------------------------------------
# Nested response components
# ---------------------------------------------------------------------------

class AlertSummary(BaseModel):
    """
    Subset of the Alerts DynamoDB table exposed to API clients.

    Alerts are keyed in DynamoDB by route_short_name, but the response
    reports them under the route_id the client requested. Mapping is
    handled in transit_core.
    """

    model_config = ConfigDict(extra="forbid")

    alert_key: str = Field(
        ...,
        description="Stable hash of (route, direction, stops, window).",
    )
    cause: str = Field(
        ...,
        description="Normalized cause parsed from the French i3 text.",
        examples=["CONSTRUCTION", "ACCIDENT", "WEATHER"],
    )
    header_fr: str = Field(..., description="Short French headline.")
    header_en: Optional[str] = Field(
        None, description="Short English headline, if translated."
    )
    description_fr: Optional[str] = Field(
        None, description="Full French description, if provided."
    )
    description_en: Optional[str] = Field(
        None, description="Full English description, if translated."
    )
    start: int = Field(..., description="Alert start time (Unix epoch seconds).")
    end: int = Field(..., description="Alert end time (Unix epoch seconds).")
    status: AlertStatus = Field(..., description="Current alert status.")


class AnomalySummary(BaseModel):
    """Subset of the Anomalies DynamoDB table exposed to API clients."""

    model_config = ConfigDict(extra="forbid")

    detected_at: str = Field(
        ...,
        description="ISO 8601 timestamp of detection (also the sort key in DynamoDB).",
    )
    stop_id: str = Field(..., description="Stop where the anomaly was observed.")
    observed_delay_s: float = Field(
        ..., description="Observed delay, in seconds."
    )
    baseline_delay_s: float = Field(
        ..., description="Baseline (expected) delay at that stop/hour, in seconds."
    )
    z_score: float = Field(
        ..., description="Standard score of the observed vs. baseline delay."
    )


# ---------------------------------------------------------------------------
# Primary response
# ---------------------------------------------------------------------------

class ReliabilityResponse(BaseModel):
    """
    Response body for GET /routes/{route_id}/reliability.

    Contract rules enforced by the assignment:
      * Every field is populated by BOTH v1 and v2.
      * Numeric fields come from DynamoDB via transit_core tools —
        never from LLM text.
      * The `explanation` field is the only field whose wording may
        differ between versions (template in v1, LLM in v2).
    """

    model_config = ConfigDict(extra="forbid")

    route_id: str = Field(
        ...,
        description="STM route identifier (route_id, not route_short_name).",
    )
    reliability_score: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Composite reliability score (0.0 – 1.0).",
    )
    on_time_pct_7d: float = Field(
        ...,
        ge=0.0,
        le=100.0,
        description="Percentage of trips on time over the last 7 days.",
    )
    cancel_rate_7d: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Cancellation rate over the last 7 days (0.0 – 1.0).",
    )
    trend: Trend = Field(
        ...,
        description="Direction of change vs. the prior period.",
    )
    computed_at: str = Field(
        ...,
        description="ISO 8601 timestamp of when the underlying summary was computed.",
    )
    active_alerts: List[AlertSummary] = Field(
        ...,
        description="Currently active service alerts affecting this route.",
    )
    recent_anomalies: List[AnomalySummary] = Field(
        ...,
        description="Recent anomalies for this route, newest first.",
    )
    live_vehicle_count: int = Field(
        ..., ge=0, description="Buses of the route in service now (positions under 10 minutes old)."
    )
    live_mean_delay_s: Optional[float] = Field(
        ..., description="Mean current delay of those buses, in seconds; null when none has a prediction."
    )
    live_updated_at: Optional[str] = Field(
        ..., description="ISO 8601 time of the newest bus position; null when no bus is in service."
    )
    crowded_pct: Optional[float] = Field(
        ...,
        ge=0.0,
        le=100.0,
        description="% of bus observations at standing room only or fuller (baseline window); null without data.",
    )
    prediction_error_s: Optional[float] = Field(
        ...,
        ge=0.0,
        description="Mean absolute error of STM's arrival predictions over all horizons, seconds; null without data.",
    )
    explanation: str = Field(..., description=EXPLANATION)


# ---------------------------------------------------------------------------
# Live state: GET /routes/{route_id}/live (LiveState table)
# ---------------------------------------------------------------------------

class LiveVehicle(BaseModel):
    """One bus in service, from the LiveState table (refreshed every 5 minutes by the speed layer)."""

    model_config = ConfigDict(extra="forbid")

    vehicle_id: str = Field(..., description="STM vehicle identifier.")
    trip_id: str = Field(..., description="GTFS trip the bus is running.")
    current_stop_id: str = Field(..., description="Stop the bus is at or heading to.")
    delay_s: Optional[int] = Field(..., description="Current delay in seconds; null without a trip update.")
    status: str = Field(..., description="GTFS-RT vehicle status, e.g. IN_TRANSIT_TO or STOPPED_AT.")
    occupancy_status: Optional[str] = Field(..., description="GTFS-RT occupancy, e.g. MANY_SEATS_AVAILABLE.")
    latitude: float = Field(..., description="WGS 84 latitude.")
    longitude: float = Field(..., description="WGS 84 longitude.")
    bearing: Optional[float] = Field(..., description="Heading in degrees, if reported.")
    updated_at: str = Field(..., description="ISO 8601 time the position was measured.")


class LiveResponse(BaseModel):
    """Response body for GET /routes/{route_id}/live. An empty list is valid: no bus in service."""

    model_config = ConfigDict(extra="forbid")

    route_id: str = Field(..., description="STM route identifier.")
    vehicle_count: int = Field(..., ge=0, description="Number of buses in `vehicles`.")
    mean_delay_s: Optional[float] = Field(..., description="Mean delay of the buses with a prediction, seconds.")
    updated_at: Optional[str] = Field(..., description="ISO 8601 time of the newest position; null when empty.")
    vehicles: List[LiveVehicle] = Field(..., description="Buses in service, ordered by vehicle_id.")
    explanation: str = Field(..., description=EXPLANATION)


# ---------------------------------------------------------------------------
# Stop reliability: GET /routes/{route_id}/stops/{stop_id}/reliability (Baselines table)
# ---------------------------------------------------------------------------

class StopBaseline(BaseModel):
    """One weekday x hour cell of a stop's baseline (local time, 0 = Monday)."""

    model_config = ConfigDict(extra="forbid")

    weekday: int = Field(..., ge=0, le=6, description="Day of week, 0 = Monday.")
    hour: int = Field(..., ge=0, le=23, description="Hour of the scheduled arrival, local time.")
    on_time_pct: Optional[float] = Field(..., description="% of visits between 1 min early and 5 min late.")
    mean_delay_s: Optional[float] = Field(..., description="Mean delay, seconds.")
    p50_delay_s: Optional[float] = Field(..., description="Median delay, seconds.")
    p90_delay_s: Optional[float] = Field(..., description="90th percentile delay, seconds.")
    cancel_rate: Optional[float] = Field(..., description="Share of visits cancelled or skipped (0-1).")
    headway_cv: Optional[float] = Field(..., description="Coefficient of variation of the gaps between buses.")
    bunching_pct: Optional[float] = Field(..., description="% of gaps under 25% of the scheduled gap.")
    excess_wait_s: Optional[float] = Field(..., description="Average wait beyond the scheduled one, seconds.")
    sample_count: int = Field(..., ge=0, description="Stop visits in the cell.")


class StopReliabilityResponse(BaseModel):
    """Response body for GET /routes/{route_id}/stops/{stop_id}/reliability."""

    model_config = ConfigDict(extra="forbid")

    route_id: str = Field(..., description="STM route identifier.")
    stop_id: str = Field(..., description="GTFS stop identifier.")
    window: str = Field(..., description="History the baseline covers, e.g. 'last 56 days'.")
    computed_at: str = Field(..., description="ISO 8601 time of the weekly aggregate.")
    cells: List[StopBaseline] = Field(..., description="Cells ordered by weekday, then hour.")
    explanation: str = Field(..., description=EXPLANATION)


# ---------------------------------------------------------------------------
# Delay propagation: GET /routes/{route_id}/segments (SegmentDelays table)
# ---------------------------------------------------------------------------

class SegmentSummary(BaseModel):
    """Delay gained between two consecutive stops, over every weekday x hour cell (sample-weighted)."""

    model_config = ConfigDict(extra="forbid")

    direction_id: int = Field(..., description="GTFS direction (0 or 1).")
    from_stop_id: str = Field(..., description="Stop where the segment starts.")
    to_stop_id: str = Field(..., description="Next stop.")
    mean_delay_change_s: float = Field(..., description="Mean delay gained on the segment, seconds (negative: recovered).")
    p90_delay_change_s: float = Field(..., description="Sample-weighted mean of the cells' 90th percentiles, seconds.")
    sample_count: int = Field(..., ge=0, description="Bus passages measured.")


class SegmentDelaysResponse(BaseModel):
    """Response body for GET /routes/{route_id}/segments: where the route loses the most time."""

    model_config = ConfigDict(extra="forbid")

    route_id: str = Field(..., description="STM route identifier.")
    window: str = Field(..., description="History covered, e.g. 'last 56 days'.")
    computed_at: str = Field(..., description="ISO 8601 time of the weekly aggregate.")
    segments: List[SegmentSummary] = Field(..., description="Up to 10 segments, most delay gained first.")
    explanation: str = Field(..., description=EXPLANATION)


# ---------------------------------------------------------------------------
# Crowding: GET /routes/{route_id}/crowding (Crowding table)
# ---------------------------------------------------------------------------

class CrowdingCell(BaseModel):
    """Occupancy for one direction x weekday x hour (local time)."""

    model_config = ConfigDict(extra="forbid")

    direction_id: int = Field(..., description="GTFS direction (0 or 1).")
    weekday: int = Field(..., ge=0, le=6, description="Day of week, 0 = Monday.")
    hour: int = Field(..., ge=0, le=23, description="Hour, local time.")
    crowded_pct: float = Field(..., ge=0.0, le=100.0, description="% of observations at standing room only or fuller.")
    occupancy_pct: Dict[str, float] = Field(..., description="% of observations per GTFS-RT occupancy status.")
    sample_count: int = Field(..., ge=0, description="Vehicle observations in the cell.")


class CrowdingResponse(BaseModel):
    """Response body for GET /routes/{route_id}/crowding."""

    model_config = ConfigDict(extra="forbid")

    route_id: str = Field(..., description="STM route identifier.")
    crowded_pct: float = Field(..., ge=0.0, le=100.0, description="Route-wide crowded share, sample-weighted.")
    window: str = Field(..., description="History covered, e.g. 'last 56 days'.")
    computed_at: str = Field(..., description="ISO 8601 time of the weekly aggregate.")
    cells: List[CrowdingCell] = Field(..., description="Cells ordered by direction, weekday, hour.")
    explanation: str = Field(..., description=EXPLANATION)


# ---------------------------------------------------------------------------
# Prediction accuracy: GET /routes/{route_id}/prediction-accuracy (PredictionAccuracy table)
# ---------------------------------------------------------------------------

class PredictionHorizon(BaseModel):
    """How far STM's arrival predictions made this many minutes ahead are from the last one."""

    model_config = ConfigDict(extra="forbid")

    horizon: str = Field(..., description="Minutes ahead, e.g. '05-10'.")
    mean_abs_error_s: float = Field(..., ge=0.0, description="Mean absolute error, seconds.")
    p90_abs_error_s: float = Field(..., ge=0.0, description="90th percentile absolute error, seconds.")
    bias_s: float = Field(..., description="Mean signed error, seconds; negative = predicted too early.")
    sample_count: int = Field(..., ge=0, description="Predictions measured.")


class PredictionAccuracyResponse(BaseModel):
    """Response body for GET /routes/{route_id}/prediction-accuracy."""

    model_config = ConfigDict(extra="forbid")

    route_id: str = Field(..., description="STM route identifier.")
    mean_abs_error_s: float = Field(..., ge=0.0, description="Mean absolute error over all horizons, sample-weighted.")
    window: str = Field(..., description="History covered, e.g. 'last 56 days'.")
    computed_at: str = Field(..., description="ISO 8601 time of the weekly aggregate.")
    horizons: List[PredictionHorizon] = Field(..., description="Horizons, nearest first.")
    explanation: str = Field(..., description=EXPLANATION)


# ---------------------------------------------------------------------------
# Error envelope
# ---------------------------------------------------------------------------

class ErrorResponse(BaseModel):
    """Standard error body for 4xx / 5xx responses."""

    model_config = ConfigDict(extra="forbid")

    detail: str = Field(..., description="Human-readable error message.")
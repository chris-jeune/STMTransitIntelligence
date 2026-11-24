"""
API contract for the Transit Reliability Intelligence API.

This module is the SINGLE SOURCE OF TRUTH for the response shape.
Both v1 (deterministic) and v2 (AI agent) import from here. If a field
is added here, it MUST be populated (or explicitly null) by BOTH versions —
otherwise a client can tell which version served the request, which
breaks the strangler-facade contract.

Contract version: 0.2.0
OpenAPI title:   Transit Reliability Intelligence API
Endpoint:        GET /routes/{route_id}/reliability

Note: LLM-specific telemetry (calls, tokens, cost) is NOT part of this
response. It goes to CloudWatch logs so it cannot leak version identity
to clients.
"""

from typing import Literal, List, Optional

from pydantic import BaseModel, ConfigDict, Field


# ---------------------------------------------------------------------------
# Enumerated values (kept as Literal so they appear in the OpenAPI spec)
# ---------------------------------------------------------------------------

Trend = Literal["improving", "stable", "worsening"]
AlertStatus = Literal["active", "resolved"]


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
        default_factory=list,
        description="Currently active service alerts affecting this route.",
    )
    recent_anomalies: List[AnomalySummary] = Field(
        default_factory=list,
        description="Recent anomalies for this route, newest first.",
    )
    explanation: str = Field(
        ...,
        description=(
            "Natural-language summary. Template-generated in v1; LLM-written "
            "in v2. Wording may differ — this is the only field that is "
            "allowed to vary between versions."
        ),
    )


# ---------------------------------------------------------------------------
# Error envelope
# ---------------------------------------------------------------------------

class ErrorResponse(BaseModel):
    """Standard error body for 4xx / 5xx responses."""

    model_config = ConfigDict(extra="forbid")

    detail: str = Field(..., description="Human-readable error message.")
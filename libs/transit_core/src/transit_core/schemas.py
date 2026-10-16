"""Record schemas, mirroring docs/uml/03-data-model.puml (the source of truth).

Field names are the DynamoDB attribute / Parquet column names. Times are epoch seconds (int)
unless the UML says ISO 8601 string. Percentages are 0-100, rates are 0-1.
"""

from __future__ import annotations

from dataclasses import dataclass

# StopObservation.schedule_relationship values
SCHEDULED = "SCHEDULED"
SKIPPED = "SKIPPED"
CANCELED = "CANCELED"


@dataclass(frozen=True, slots=True)
class StopObservation:
    """One row per trip x stop (curated Parquet). Delay fields are None for SKIPPED / CANCELED."""

    start_date: str  # service day, YYYYMMDD
    trip_id: str
    route_id: str
    direction_id: int | None
    stop_id: str
    stop_sequence: int
    scheduled_arrival: int
    final_predicted_arrival: int | None
    delay_s: int | None
    schedule_relationship: str
    gtfs_version: str
    weekday: int  # of scheduled_arrival, local time, 0 = Monday
    hour: int  # of scheduled_arrival, local time


@dataclass(slots=True)
class LiveState:
    route_id: str  # PK
    vehicle_id: str  # SK
    trip_id: str
    last_stop_id: str
    delay_s: int | None
    status: str  # IN_TRANSIT, STOPPED
    updated_at: str  # ISO 8601
    ttl: int


@dataclass(slots=True)
class Baseline:
    route_id: str  # PK
    stop_id: str  # SK part
    weekday: int  # SK part
    hour: int  # SK part
    on_time_pct: float | None
    mean_delay_s: float | None
    p50_delay_s: float | None
    p90_delay_s: float | None
    cancel_rate: float | None
    sample_count: int
    window: str  # e.g. "last 28 days"
    computed_at: str  # ISO 8601

    @property
    def sort_key(self) -> str:
        return baseline_sort_key(self.stop_id, self.weekday, self.hour)


def baseline_sort_key(stop_id: str, weekday: int, hour: int) -> str:
    """Baselines SK: stop_id#weekday#hour."""
    return f"{stop_id}#{weekday}#{hour}"


@dataclass(slots=True)
class Anomaly:
    route_id: str  # PK
    detected_at: str  # SK, ISO 8601
    stop_id: str
    observed_delay_s: int
    baseline_delay_s: float
    z_score: float
    ttl: int


@dataclass(slots=True)
class RouteSummary:
    route_id: str  # PK
    reliability_score: float | None
    on_time_pct_7d: float | None
    cancel_rate_7d: float | None
    trend: str  # improving, stable, worsening
    computed_at: str  # ISO 8601


@dataclass(slots=True)
class Alert:
    route_short_name: str  # PK (equals GTFS route_id for STM)
    alert_key: str  # SK: hash(route, dir, stops, start, fr text)
    direction_id: int | None  # mapped from E/W/N/S via directions.txt
    stop_ids: frozenset[str]  # mapped from stop_code
    cause: str | None  # parsed from French text
    header_fr: str | None
    description_fr: str | None
    description_en: str | None
    start: int | None
    end: int | None
    status: str  # active, resolved
    ttl: int


@dataclass(slots=True)
class RequestLog:
    request_id: str  # PK
    version: str  # v1, v2
    endpoint: str
    latency_ms: int
    status_code: int
    llm_calls: int
    tokens_in: int
    tokens_out: int
    cost_usd: float
    created_at: str  # ISO 8601
    ttl: int

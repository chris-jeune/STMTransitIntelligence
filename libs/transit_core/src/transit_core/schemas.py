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
    current_stop_id: str  # stop the bus is at or heading to
    delay_s: int | None  # at the next predicted stop; None without a trip update
    status: str  # IN_TRANSIT, STOPPED
    occupancy_status: str | None
    latitude: float
    longitude: float
    bearing: float | None
    updated_at: str  # ISO 8601, when the position was measured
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
    mad_delay_s: float | None  # median absolute deviation, for the robust z-score
    cancel_rate: float | None
    headway_cv: float | None  # std / mean of actual headways (0 = perfectly regular)
    bunching_pct: float | None  # % of bus pairs closer than 25% of their scheduled gap
    excess_wait_s: float | None  # actual minus scheduled average wait (frequent routes)
    sample_count: int
    window: str  # e.g. "last 56 days"
    computed_at: str  # ISO 8601
    # What a live delay at this cell is judged against (metrics.anomaly_reference): the cell itself when
    # it has >= 30 samples, else the same hour pooled over the day type, else the day type's period.
    anomaly_p50_s: float | None = None
    anomaly_mad_s: float | None = None
    anomaly_sample_count: int | None = None
    anomaly_scope: str | None = None  # cell | day_type_hour | day_type_period; None: too few samples

    @property
    def sort_key(self) -> str:
        return baseline_sort_key(self.stop_id, self.weekday, self.hour)


def baseline_sort_key(stop_id: str, weekday: int, hour: int) -> str:
    """Baselines SK: stop_id#weekday#hour."""
    return f"{stop_id}#{weekday}#{hour}"


@dataclass(slots=True)
class SegmentDelay:
    """Delay propagation: how much delay a route gains (or recovers) between two consecutive stops."""

    route_id: str  # PK
    direction_id: int  # SK part
    from_stop_id: str  # SK part
    to_stop_id: str  # SK part
    weekday: int  # SK part
    hour: int  # SK part
    mean_delay_change_s: float
    p50_delay_change_s: float
    p90_delay_change_s: float
    sample_count: int
    window: str
    computed_at: str

    @property
    def sort_key(self) -> str:
        return f"{self.direction_id}#{self.from_stop_id}#{self.to_stop_id}#{self.weekday}#{self.hour}"


@dataclass(slots=True)
class Crowding:
    route_id: str  # PK
    direction_id: int  # SK part
    weekday: int  # SK part
    hour: int  # SK part
    crowded_pct: float  # % of vehicle observations at STANDING_ROOM_ONLY or worse
    occupancy_pct: dict[str, float]  # % per occupancy_status
    sample_count: int
    window: str
    computed_at: str

    @property
    def sort_key(self) -> str:
        return f"{self.direction_id}#{self.weekday}#{self.hour}"


@dataclass(slots=True)
class PredictionAccuracy:
    """How far STM's own arrival predictions move before the bus arrives."""

    route_id: str  # PK
    horizon: str  # SK: minutes ahead the prediction was made, e.g. "05-10"
    mean_abs_error_s: float
    p90_abs_error_s: float
    bias_s: float  # mean(predicted - final): negative = STM predicted too early
    sample_count: int
    window: str
    computed_at: str


@dataclass(slots=True)
class Anomaly:
    route_id: str  # PK
    detected_at: str  # SK, ISO 8601
    stop_id: str
    observed_delay_s: int
    baseline_delay_s: float  # median the delay was judged against
    z_score: float  # robust z-score, see metrics.anomaly_z_score
    ttl: int
    baseline_scope: str | None = None  # cell | day_type_hour | day_type_period (see Baseline.anomaly_scope)

    @property
    def sort_key(self) -> str:
        """detected_at#stop_id: several stops of a route can be flagged in the same minute."""
        return f"{self.detected_at}#{self.stop_id}"


@dataclass(slots=True)
class RouteSummary:
    route_id: str  # PK
    reliability_score: float | None
    on_time_pct_7d: float | None
    cancel_rate_7d: float | None
    trend: str | None  # improving, stable, worsening; None without enough history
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

"""Parse GTFS-Realtime trip updates and vehicle positions into plain records.

STM specifics (docs/stm-data-analysis.md 3.2): only absolute arrival/departure times are given
(arrival.delay is never present), passed stops are removed from the feed, and CANCELED trips carry
no stop updates.
"""

from __future__ import annotations

from dataclasses import dataclass

from google.transit import gtfs_realtime_pb2

_STOP_REL = gtfs_realtime_pb2.TripUpdate.StopTimeUpdate.ScheduleRelationship
_TRIP_REL = gtfs_realtime_pb2.TripDescriptor.ScheduleRelationship
_VP = gtfs_realtime_pb2.VehiclePosition


@dataclass(frozen=True, slots=True)
class StopTimePrediction:
    trip_id: str
    start_date: str
    route_id: str
    direction_id: int | None
    stop_id: str
    stop_sequence: int
    predicted_arrival: int | None  # arrival.time, else departure.time, else None
    schedule_relationship: str  # SCHEDULED, SKIPPED, NO_DATA
    observed_at: int  # trip_update.timestamp, else feed header timestamp


@dataclass(frozen=True, slots=True)
class TripStatus:
    trip_id: str
    start_date: str
    route_id: str
    direction_id: int | None
    schedule_relationship: str  # SCHEDULED, CANCELED, ADDED, ...
    observed_at: int


@dataclass(slots=True)
class TripUpdatesSnapshot:
    feed_timestamp: int
    trips: list[TripStatus]
    predictions: list[StopTimePrediction]


def parse_trip_updates(raw: bytes) -> TripUpdatesSnapshot:
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(raw)
    header_ts = int(feed.header.timestamp)
    trips: list[TripStatus] = []
    predictions: list[StopTimePrediction] = []

    for entity in feed.entity:
        if not entity.HasField("trip_update"):
            continue
        tu = entity.trip_update
        t = tu.trip
        direction = int(t.direction_id) if t.HasField("direction_id") else None
        observed = int(tu.timestamp) if tu.HasField("timestamp") else header_ts
        trips.append(
            TripStatus(t.trip_id, t.start_date, t.route_id, direction,
                       _TRIP_REL.Name(t.schedule_relationship), observed)
        )
        for stu in tu.stop_time_update:
            if stu.HasField("arrival") and stu.arrival.time:
                predicted = int(stu.arrival.time)
            elif stu.HasField("departure") and stu.departure.time:
                predicted = int(stu.departure.time)
            else:
                predicted = None
            predictions.append(
                StopTimePrediction(t.trip_id, t.start_date, t.route_id, direction, stu.stop_id,
                                   int(stu.stop_sequence), predicted,
                                   _STOP_REL.Name(stu.schedule_relationship), observed)
            )
    return TripUpdatesSnapshot(header_ts, trips, predictions)


@dataclass(frozen=True, slots=True)
class VehiclePosition:
    vehicle_id: str
    trip_id: str
    start_date: str
    route_id: str
    direction_id: int | None
    stop_id: str
    current_stop_sequence: int | None
    current_status: str | None  # IN_TRANSIT_TO, STOPPED_AT, INCOMING_AT
    occupancy_status: str | None  # MANY_SEATS_AVAILABLE, ..., FULL
    latitude: float
    longitude: float
    bearing: float | None
    speed: float | None  # m/s
    timestamp: int  # when the position was measured (can be minutes old)


@dataclass(slots=True)
class VehiclePositionsSnapshot:
    feed_timestamp: int
    vehicles: list[VehiclePosition]


def parse_vehicle_positions(raw: bytes) -> VehiclePositionsSnapshot:
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(raw)
    header_ts = int(feed.header.timestamp)
    vehicles: list[VehiclePosition] = []
    for entity in feed.entity:
        if not entity.HasField("vehicle"):
            continue
        v = entity.vehicle
        t = v.trip
        pos = v.position
        vehicles.append(VehiclePosition(
            vehicle_id=v.vehicle.id or entity.id,
            trip_id=t.trip_id,
            start_date=t.start_date,
            route_id=t.route_id,
            direction_id=int(t.direction_id) if t.HasField("direction_id") else None,
            stop_id=v.stop_id,
            current_stop_sequence=int(v.current_stop_sequence) if v.HasField("current_stop_sequence") else None,
            current_status=_VP.VehicleStopStatus.Name(v.current_status) if v.HasField("current_status") else None,
            occupancy_status=_VP.OccupancyStatus.Name(v.occupancy_status) if v.HasField("occupancy_status") else None,
            latitude=pos.latitude,
            longitude=pos.longitude,
            bearing=pos.bearing if pos.HasField("bearing") else None,
            speed=pos.speed if pos.HasField("speed") else None,
            timestamp=int(v.timestamp) if v.HasField("timestamp") else header_ts,
        ))
    return VehiclePositionsSnapshot(header_ts, vehicles)

"""
Data access layer. Dispatches to mock_data when MOCK_MODE is True,
otherwise hits real DynamoDB via boto3.

Every function returns plain Python dicts (or None / []) — never raises
on a missing item. The tools layer decides how to translate that into
the API-level error shape.
"""

import logging
import os
from typing import Any, Optional

from . import config, mock_data

_log = logging.getLogger("transit_core.db")


if not config.MOCK_MODE:
    try:
        import boto3
        from boto3.dynamodb.conditions import Attr
        from botocore.exceptions import ClientError
    except ImportError as e:
        raise ImportError(
            "boto3 is required when MOCK_MODE=false. "
            "Install it with `pip install boto3`, or set MOCK_MODE=true."
        ) from e

    _dynamodb = boto3.resource("dynamodb")
else:
    _dynamodb = None
    Attr = None
    ClientError = Exception


def _table_name(logical: str) -> str:
    return os.getenv(f"TABLE_{logical.upper()}", logical)


def _get_table(logical: str):
    if config.MOCK_MODE:
        raise RuntimeError("_get_table() must not be called in MOCK_MODE")
    return _dynamodb.Table(_table_name(logical))


def fetch_route_summary(route_id: str) -> Optional[dict[str, Any]]:
    """Get a single RouteSummary item by route_id. Returns None if missing."""
    if config.MOCK_MODE:
        return mock_data.get_route_summary(route_id)

    try:
        resp = _get_table("RouteSummary").get_item(Key={"route_id": route_id})
    except ClientError as e:
        _log.error("RouteSummary get_item failed for %s: %s", route_id, e)
        return None

    return resp.get("Item")


def fetch_recent_anomalies(route_id: str, hours: int = 24) -> list[dict[str, Any]]:
    """Get Anomalies for a route within the last `hours`, newest first."""
    if config.MOCK_MODE:
        return mock_data.get_anomalies(route_id)

    from datetime import datetime, timedelta, timezone

    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    try:
        resp = _get_table("Anomalies").query(
            KeyConditionExpression="route_id = :r",
            ExpressionAttributeValues={":r": route_id},
            ScanIndexForward=False,
            Limit=20,
        )
    except ClientError as e:
        _log.error("Anomalies query failed for %s: %s", route_id, e)
        return []

    items = resp.get("Items", [])
    filtered = [
        i for i in items
        if not i.get("detected_at") or str(i["detected_at"]) > cutoff
    ]
    return filtered[:10]


def fetch_active_alerts(route_id: str) -> list[dict[str, Any]]:
    """
    Get active Alerts for a route.

    NOTE: the Alerts table is keyed by route_short_name, not route_id.
    In MOCK_MODE we assume they are equal. In real mode we do a best-effort
    direct lookup — if your data has route_id != route_short_name, replace
    `route_id` below with a StaticSchedule lookup.
    """
    if config.MOCK_MODE:
        return mock_data.get_alerts(route_id)

    route_short_name = route_id

    try:
        resp = _get_table("Alerts").query(
            KeyConditionExpression="route_short_name = :r",
            ExpressionAttributeValues={":r": route_short_name},
        )
    except ClientError as e:
        _log.error("Alerts query failed for %s: %s", route_id, e)
        return []

    items = resp.get("Items", [])
    return [
        i for i in items
        if str(i.get("status", "active")).lower() == "active"
    ]

# --- the tables the pipeline fills for the newer endpoints -------------------------------------------------

def _query_all(logical: str, route_id: str, sk_prefix: Optional[str] = None) -> list[dict[str, Any]]:
    """Every item of one route's partition (all pages), optionally only sort keys starting with sk_prefix.
    A missing table or a failed call is logged and gives [] (the endpoint then answers 404 or empty)."""
    from boto3.dynamodb.conditions import Key

    cond = Key("route_id").eq(route_id)
    if sk_prefix is not None:
        cond = cond & Key("sk").begins_with(sk_prefix)
    kw: dict[str, Any] = {"KeyConditionExpression": cond}
    items: list[dict[str, Any]] = []
    try:
        table = _get_table(logical)
        while True:
            resp = table.query(**kw)
            items += resp.get("Items", [])
            if "LastEvaluatedKey" not in resp:
                return items
            kw["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    except ClientError as e:
        _log.error("%s query failed for %s: %s", logical, route_id, e)
        return []


def fetch_live_state(route_id: str) -> list[dict[str, Any]]:
    """LiveState items of a route (one per bus). Expired rows are dropped by the tool, not here."""
    if config.MOCK_MODE:
        return mock_data.get_live_state(route_id)
    return _query_all("LiveState", route_id)


def fetch_stop_baselines(route_id: str, stop_id: str) -> list[dict[str, Any]]:
    """Baselines cells of one stop: sort key stop_id#weekday#hour, so one key-range query."""
    if config.MOCK_MODE:
        return mock_data.get_stop_baselines(route_id, stop_id)
    return _query_all("Baselines", route_id, sk_prefix=f"{stop_id}#")


def fetch_segment_delays(route_id: str) -> list[dict[str, Any]]:
    """All SegmentDelays cells of a route (direction#from#to#weekday#hour)."""
    if config.MOCK_MODE:
        return mock_data.get_segment_delays(route_id)
    return _query_all("SegmentDelays", route_id)


def fetch_crowding(route_id: str) -> list[dict[str, Any]]:
    """All Crowding cells of a route (direction#weekday#hour)."""
    if config.MOCK_MODE:
        return mock_data.get_crowding(route_id)
    return _query_all("Crowding", route_id)


def fetch_prediction_accuracy(route_id: str) -> list[dict[str, Any]]:
    """PredictionAccuracy rows of a route, one per horizon."""
    if config.MOCK_MODE:
        return mock_data.get_prediction_accuracy(route_id)
    return _query_all("PredictionAccuracy", route_id)

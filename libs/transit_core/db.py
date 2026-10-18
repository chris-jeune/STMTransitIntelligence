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


# ─── boto3 is only imported when we actually need it ───────────────────
if not config.MOCK_MODE:
    try:
        import boto3
        from boto3.dynamodb.conditions import Attr
        from botocore.exceptions import ClientError
    except ImportError as e:  # pragma: no cover
        raise ImportError(
            "boto3 is required when MOCK_MODE=false. "
            "Install it with `pip install boto3`, or set MOCK_MODE=true."
        ) from e

    _dynamodb = boto3.resource("dynamodb")
else:
    _dynamodb = None
    Attr = None  # type: ignore[assignment]
    ClientError = Exception  # type: ignore[assignment,misc]


# ─── table name resolution (env-overridable for tests) ────────────────
def _table_name(logical: str) -> str:
    return os.getenv(f"TABLE_{logical.upper()}", logical)


def _get_table(logical: str):
    if config.MOCK_MODE:
        raise RuntimeError("_get_table() must not be called in MOCK_MODE")
    return _dynamodb.Table(_table_name(logical))


# ─── public read functions ────────────────────────────────────────────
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
            KeyConditionExpression="route_id = :r AND detected_at > :c",
            ExpressionAttributeValues={":r": route_id, ":c": cutoff},
            ScanIndexForward=False,
            Limit=10,
        )
    except ClientError as e:
        _log.error("Anomalies query failed for %s: %s", route_id, e)
        return []

    return resp.get("Items", [])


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

    route_short_name = route_id  # TODO: join via StaticSchedule if they differ

    try:
        resp = _get_table("Alerts").query(
            KeyConditionExpression="route_short_name = :r",
            FilterExpression=Attr("status").eq("active"),
            ExpressionAttributeValues={":r": route_short_name},
        )
    except ClientError as e:
        _log.error("Alerts query failed for %s: %s", route_id, e)
        return []

    return resp.get("Items", [])
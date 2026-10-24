"""DynamoDB access for the tables in docs/uml/03-data-model.puml.

Records (the schemas.py dataclasses) <-> items. DynamoDB has no float type (Decimal instead),
rejects empty sets and doesn't need explicit NULLs, so None and empty values are left out of the
item and come back as None. Tables whose sort key is composite store it in the attribute `sk`
(e.g. "54908#2#17" for Baselines) next to its parts, which stay readable on their own.

Table names are the UML names with an optional prefix from the TABLE_PREFIX environment variable
(e.g. "dev-Baselines"). The tables themselves are created by the infrastructure; create_tables()
mirrors their key schema for tests and DynamoDB Local.
"""

from __future__ import annotations

import dataclasses
import math
import os
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, TypeVar

from boto3.dynamodb.conditions import Key

from . import schemas as s

R = TypeVar("R")


@dataclass(frozen=True)
class TableSpec:
    name: str
    record: type
    pk: str
    sk: str | None = None  # attribute name of the sort key
    sk_value: Callable[[Any], str] | None = None  # computes `sk` for composite keys
    ttl: bool = False


TABLES: dict[str, TableSpec] = {t.name: t for t in (
    TableSpec("LiveState", s.LiveState, "route_id", "vehicle_id", ttl=True),
    TableSpec("Baselines", s.Baseline, "route_id", "sk", lambda r: r.sort_key),
    TableSpec("SegmentDelays", s.SegmentDelay, "route_id", "sk", lambda r: r.sort_key),
    TableSpec("Crowding", s.Crowding, "route_id", "sk", lambda r: r.sort_key),
    TableSpec("PredictionAccuracy", s.PredictionAccuracy, "route_id", "horizon"),
    TableSpec("Anomalies", s.Anomaly, "route_id", "sk", lambda r: r.sort_key, ttl=True),
    TableSpec("RouteSummary", s.RouteSummary, "route_id"),
    TableSpec("Alerts", s.Alert, "route_short_name", "alert_key", ttl=True),
    TableSpec("RequestLog", s.RequestLog, "request_id", ttl=True),
)}


def table_name(name: str, prefix: str | None = None) -> str:
    return (os.environ.get("TABLE_PREFIX", "") if prefix is None else prefix) + name


# --- record <-> item ----------------------------------------------------------------------------

def _to_dynamo(v: Any) -> Any:
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, float):
        return None if math.isnan(v) or math.isinf(v) else Decimal(str(v))
    if isinstance(v, (set, frozenset)):
        return set(v) or None  # DynamoDB rejects empty sets
    if isinstance(v, dict):
        return {k: c for k, c in ((k, _to_dynamo(x)) for k, x in v.items()) if c is not None}
    if isinstance(v, (list, tuple)):
        return [_to_dynamo(x) for x in v]
    return v


def to_item(record: Any, spec: TableSpec | None = None) -> dict[str, Any]:
    item = {}
    for f in dataclasses.fields(record):
        v = _to_dynamo(getattr(record, f.name))
        if v is not None:
            item[f.name] = v
    if spec is not None and spec.sk_value is not None:
        item["sk"] = spec.sk_value(record)
    return item


def _from_dynamo(v: Any, annotation: str) -> Any:
    if isinstance(v, Decimal):
        return int(v) if "int" in annotation and "float" not in annotation else float(v)
    if isinstance(v, set):
        return frozenset(v)
    if isinstance(v, dict):
        return {k: float(x) if isinstance(x, Decimal) else x for k, x in v.items()}
    return v


def from_item(record: type[R], item: dict[str, Any]) -> R:
    kwargs = {}
    for f in dataclasses.fields(record):
        annotation = str(f.type)
        if f.name in item:
            kwargs[f.name] = _from_dynamo(item[f.name], annotation)
        elif "frozenset" in annotation:
            kwargs[f.name] = frozenset()
        elif "dict" in annotation:
            kwargs[f.name] = {}
        else:
            kwargs[f.name] = None
    return record(**kwargs)


# --- table access -------------------------------------------------------------------------------

class Dynamo:
    """Thin wrapper over a boto3 DynamoDB resource (boto3.resource("dynamodb") by default)."""

    def __init__(self, resource: Any = None, prefix: str | None = None):
        if resource is None:
            import boto3
            resource = boto3.resource("dynamodb")
        self.resource = resource
        self.prefix = prefix

    def _table(self, name: str) -> Any:
        return self.resource.Table(table_name(name, self.prefix))

    def put(self, name: str, records: Iterable[Any]) -> int:
        """Batch-write records (later duplicates of the same key win). Returns the count written."""
        spec = TABLES[name]
        keys = [spec.pk] + ([spec.sk] if spec.sk else [])
        n = 0
        with self._table(name).batch_writer(overwrite_by_pkeys=keys) as batch:
            for r in records:
                batch.put_item(Item=to_item(r, spec))
                n += 1
        return n

    def get(self, name: str, pk: str, sk: str | None = None) -> Any | None:
        spec = TABLES[name]
        key = {spec.pk: pk, **({spec.sk: sk} if spec.sk else {})}
        item = self._table(name).get_item(Key=key).get("Item")
        return from_item(spec.record, item) if item else None

    def query(self, name: str, pk: str, sk_prefix: str | None = None) -> list[Any]:
        """All records of one partition (e.g. one route), optionally where the sort key starts with sk_prefix."""
        spec = TABLES[name]
        condition = Key(spec.pk).eq(pk)
        if sk_prefix is not None:
            condition &= Key(spec.sk).begins_with(sk_prefix)
        table = self._table(name)
        out, kwargs = [], {"KeyConditionExpression": condition}
        while True:
            page = table.query(**kwargs)
            out += [from_item(spec.record, i) for i in page.get("Items", [])]
            if "LastEvaluatedKey" not in page:
                return out
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def scan(self, name: str) -> list[Any]:
        """Every record of a (small) table, e.g. Alerts at speed-layer start-up."""
        spec, table = TABLES[name], self._table(name)
        out, kwargs = [], {}
        while True:
            page = table.scan(**kwargs)
            out += [from_item(spec.record, i) for i in page.get("Items", [])]
            if "LastEvaluatedKey" not in page:
                return out
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def create_tables(self) -> None:
        """Create every table on demand (for tests and DynamoDB Local; production tables come from infra)."""
        client = self.resource.meta.client
        for spec in TABLES.values():
            keys = [(spec.pk, "HASH")] + ([(spec.sk, "RANGE")] if spec.sk else [])
            name = table_name(spec.name, self.prefix)
            client.create_table(
                TableName=name, BillingMode="PAY_PER_REQUEST",
                KeySchema=[{"AttributeName": a, "KeyType": t} for a, t in keys],
                AttributeDefinitions=[{"AttributeName": a, "AttributeType": "S"} for a, _ in keys],
            )
            if spec.ttl:
                client.get_waiter("table_exists").wait(TableName=name)
                client.update_time_to_live(
                    TableName=name, TimeToLiveSpecification={"Enabled": True, "AttributeName": "ttl"})

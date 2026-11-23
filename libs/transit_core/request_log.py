"""
Per-request telemetry → the RequestLog table (one item per API request).

This is the cost-per-request and correctness evidence the course asks for: version, endpoint, latency,
status and, for v2, LLM calls, tokens and model cost. `scripts/canary.py evaluate` reads it.

Both versions install the same middleware, so the logged fields are identical; the response is untouched
(the client still cannot tell which version served it). Nothing is written in MOCK_MODE, and a failed write
is logged, never raised: telemetry must not turn a good answer into a 500.
"""

import logging
import os
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Optional

from . import config

_log = logging.getLogger("transit_core.request_log")

TTL_DAYS = 30
_table = None


def _get_table():
    global _table
    if _table is None:
        import boto3
        _table = boto3.resource("dynamodb").Table(os.getenv("TABLE_REQUESTLOG", "RequestLog"))
    return _table


def log_request(version: str, endpoint: str, latency_ms: int, status_code: int, llm_calls: int = 0,
                tokens_in: int = 0, tokens_out: int = 0, cost_usd: float = 0.0,
                table: Optional[Any] = None) -> Optional[dict[str, Any]]:
    """Write one RequestLog item; returns it (None in MOCK_MODE or when the write failed)."""
    if config.MOCK_MODE and table is None:
        return None
    now = time.time()
    item = {
        "request_id": str(uuid.uuid4()),
        "version": version,
        "endpoint": endpoint,
        "latency_ms": int(latency_ms),
        "status_code": int(status_code),
        "llm_calls": int(llm_calls),
        "tokens_in": int(tokens_in),
        "tokens_out": int(tokens_out),
        "cost_usd": Decimal(str(round(cost_usd, 8))),
        "created_at": datetime.fromtimestamp(now, timezone.utc).isoformat(),
        "ttl": int(now) + TTL_DAYS * 86400,
    }
    try:
        (table or _get_table()).put_item(Item=item)
    except Exception as e:  # botocore ClientError, missing credentials, ...
        _log.error("RequestLog write failed: %s", e)
        return None
    return item


def install(app, version: str) -> None:
    """Add the logging middleware to a FastAPI app. An endpoint can attach agent usage with
    `request.state.usage = {"llm_calls": .., "tokens_in": .., "tokens_out": .., "cost_usd": ..}`."""

    @app.middleware("http")
    async def _request_log(request, call_next):
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = request.scope.get("route")
            usage = getattr(request.state, "usage", None) or {}
            log_request(version, getattr(route, "path", request.url.path),
                        round((time.perf_counter() - start) * 1000), status,
                        **{k: usage[k] for k in ("llm_calls", "tokens_in", "tokens_out", "cost_usd") if k in usage})

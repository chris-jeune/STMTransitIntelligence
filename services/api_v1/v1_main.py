"""
v1 — Deterministic microservice.

Implements the contract in `contracts/schemas.py` by:
  1. Calling transit_core tools against DynamoDB (or mock data).
  2. Building ReliabilityResponse from tool results.
  3. Filling `explanation` from a template (NOT an LLM).

No LLM calls. No agent loop. Same response schema as v2.
"""

import logging
import os
import sys

# Local dev: services/api_v1/v1_main.py -> repo root is two levels up.
# Lambda: v1_main.py sits at zip root next to libs/ and contracts/, which
# are already on sys.path — so this block is a no-op on Lambda.
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if os.path.isdir(os.path.join(_ROOT, "libs")) and _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from fastapi import FastAPI, HTTPException, Path
from mangum import Mangum

from contracts import publish
from contracts.publish import ROUTE_ID_PATTERN
from contracts.schemas import (
    ReliabilityResponse,
    AlertSummary,
    AnomalySummary,
    ErrorResponse,
)
from libs import transit_core
from libs.transit_core import request_log
from libs.transit_core import (
    route_reliability,
    anomalies,
    alerts,
    explanation_template,
)

logging.basicConfig(level=logging.INFO)
_log = logging.getLogger("api_v1")

app = FastAPI(
    title="Transit Reliability Intelligence API",
    version="0.2.0",
    description=(
        "Reliability intelligence for STM bus routes. "
        "Served by v1 (microservice) and v2 (AI agent)."
    ),
)
request_log.install(app, "v1")  # one RequestLog item per request (latency, status)
publish.install(app)  # public URL + API-key scheme in the spec, CORS (same for v1 and v2)


@app.get(
    "/routes/{route_id}/reliability",
    response_model=ReliabilityResponse,
    responses={
        404: {"model": ErrorResponse, "description": "Route not found."},
        500: {"model": ErrorResponse, "description": "Unexpected failure."},
    },
    summary="Get reliability metrics for a route",
)
def get_reliability(route_id: str = Path(pattern=ROUTE_ID_PATTERN)) -> ReliabilityResponse:
    # 1. Metrics — the only call that can 404.
    metrics = route_reliability(route_id)
    if "error" in metrics:
        raise HTTPException(status_code=404, detail=metrics["error"])

    # 2. Alerts and anomalies — always succeed, may be empty lists.
    alerts_block = alerts(route_id)
    anomalies_block = anomalies(route_id)

    alert_list = [AlertSummary(**a) for a in alerts_block["alerts"]]
    anomaly_list = [AnomalySummary(**a) for a in anomalies_block["anomalies"]]

    # 3. Compose the response. Every field comes from tool results,
    #    except `explanation`, which is built by the template.
    return ReliabilityResponse(
        route_id=route_id,
        reliability_score=metrics["reliability_score"],
        on_time_pct_7d=metrics["on_time_pct_7d"],
        cancel_rate_7d=metrics["cancel_rate_7d"],
        trend=metrics["trend"],
        computed_at=metrics["computed_at"],
        active_alerts=alert_list,
        recent_anomalies=anomaly_list,
        explanation=explanation_template(metrics, len(alert_list), len(anomaly_list)),
    )


# Not part of the contract — used only to demo which version served a request.
@app.get("/_whoami", include_in_schema=False)
def whoami():
    return {
        "version": "v1",
        "mock_mode": transit_core.MOCK_MODE,
    }


# AWS Lambda entry point.
handler = Mangum(app, lifespan="off")
"""
v2 — AI agent microservice.

Same contract as v1 (contracts/schemas.py). The only field v2 populates
differently is `explanation`: v1 uses a template, v2 uses an LLM.

Contract rules enforced here:
  * Every numeric field is copied from tool_results — never from LLM text.
  * The response validates against ReliabilityResponse (FastAPI + Pydantic).
  * Per-request telemetry goes to CloudWatch only; the response shape is
    identical to v1 so a client cannot tell which version served the request.

Fault injection is controlled by the FAULT_INJECT env var only. There is no
query parameter for it, so v1 and v2 have byte-identical OpenAPI specs.
"""

import logging
import os
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if os.path.isdir(os.path.join(_ROOT, "libs")) and _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from fastapi import FastAPI, HTTPException, Path, Request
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

from .agent import run_agent, AGENT_MOCK

logging.basicConfig(level=logging.INFO)
_log = logging.getLogger("api_v2")


app = FastAPI(
    title="Transit Reliability Intelligence API",
    version="0.1.0",
    description=(
        "Reliability intelligence for STM bus routes. "
        "Served by v1 (microservice) and v2 (AI agent)."
    ),
)
request_log.install(app, "v2")  # one RequestLog item per request (latency, status, tokens, cost)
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
def get_reliability(request: Request, route_id: str = Path(pattern=ROUTE_ID_PATTERN)) -> ReliabilityResponse:
    # Fault-injection switch (env var only, so the OpenAPI spec stays
    # byte-identical to v1's). Flip to "true" on the Lambda to demo the
    # canary rollback; every request then 500s until you flip it back.
    if os.getenv("FAULT_INJECT", "false").strip().lower() in ("1", "true", "yes", "on"):
        _log.warning("FAULT_INJECT active for route_id=%s — returning 500", route_id)
        raise HTTPException(status_code=500, detail="Simulated v2 failure (canary demo)")

    # ── run the agent ────────────────────────────────────────────────
    agent_out = run_agent(route_id)
    tools = agent_out["tool_results"]
    request.state.usage = agent_out  # llm_calls, tokens_in, tokens_out, cost_usd -> RequestLog

    # ── 1. metrics: source of truth for numeric fields ──────────────
    metrics = tools.get("route_reliability")
    if not metrics or "error" in metrics:
        raise HTTPException(
            status_code=404,
            detail=(
                metrics.get("error", f"No data for route {route_id}")
                if metrics else f"No data for route {route_id}"
            ),
        )

    # ── 2. alerts and anomalies: optional, default to empty lists ────
    alerts_block = tools.get("alerts") or transit_core.alerts(route_id)
    anomalies_block = tools.get("anomalies") or transit_core.anomalies(route_id)

    alert_list = [AlertSummary(**a) for a in alerts_block.get("alerts", [])]
    anomaly_list = [AnomalySummary(**a) for a in anomalies_block.get("anomalies", [])]

    # ── 3. response: numerics from tool results, explanation from LLM ─
    return ReliabilityResponse(
        route_id=route_id,
        reliability_score=metrics["reliability_score"],
        on_time_pct_7d=metrics["on_time_pct_7d"],
        cancel_rate_7d=metrics["cancel_rate_7d"],
        trend=metrics["trend"],
        computed_at=metrics["computed_at"],
        active_alerts=alert_list,
        recent_anomalies=anomaly_list,
        explanation=agent_out["explanation"],
    )


# Not part of the contract — used only to demo which version served a request.
@app.get("/_whoami", include_in_schema=False)
def whoami():
    return {
        "version": "v2",
        "mock_mode": transit_core.MOCK_MODE,
        "agent_mock": AGENT_MOCK,
        "fault_inject": os.getenv("FAULT_INJECT", "false").strip().lower()
                        in ("1", "true", "yes", "on"),
    }


# AWS Lambda entry point.
handler = Mangum(app, lifespan="off")
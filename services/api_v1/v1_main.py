"""
v1 — Deterministic microservice.

Implements the contract (contracts/schemas.py, endpoints in contracts/endpoints.py) by:
  1. Calling the transit_core tools each endpoint needs, against DynamoDB (or mock data).
  2. Building the response from the tool results (contracts.endpoints.build).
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

from fastapi import FastAPI, Request
from mangum import Mangum

from contracts import endpoints, publish
from libs import transit_core
from libs.transit_core import request_log

logging.basicConfig(level=logging.INFO)
_log = logging.getLogger("api_v1")

app = FastAPI(
    title="Transit Reliability Intelligence API",
    version="0.3.0",
    description=(
        "Reliability intelligence for STM bus routes. "
        "Served by v1 (microservice) and v2 (AI agent)."
    ),
)
request_log.install(app, "v1")  # one RequestLog item per request (latency, status)
publish.install(app)  # public URL + API-key scheme in the spec, CORS (same for v1 and v2)


def answer(name: str, route_id: str, stop_id, request: Request):
    """Every tool the endpoint's fields need, then a template explanation (no LLM)."""
    e = endpoints.ENDPOINTS[name]
    results = {e.required: transit_core.call(e.required, route_id, stop_id)}
    if "error" in results[e.required]:
        return results, ""  # 404; the other lookups are not needed
    for tool in e.fills:
        if tool not in results:
            results[tool] = transit_core.call(tool, route_id, stop_id)
    return results, transit_core.explain(name, route_id, results, stop_id)


endpoints.install(app, answer)


# Not part of the contract — used only to demo which version served a request.
@app.get("/_whoami", include_in_schema=False)
def whoami():
    return {
        "version": "v1",
        "mock_mode": transit_core.MOCK_MODE,
    }


# AWS Lambda entry point.
handler = Mangum(app, lifespan="off")
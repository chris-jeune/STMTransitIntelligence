"""
v2 — the LLM agent loop.

The agent is given three tools (route_reliability, anomalies, alerts) and
asked to gather the data needed to answer a reliability question. It
loops until the LLM returns a final answer (no tool calls) or we hit
max_steps.

Contract guarantees enforced here:
  * Numbers in the API response come from tool_results, never from LLM text.
  * The LLM writes only `explanation`, and it is instructed not to state
    numbers (so it can't contradict the fields).
  * Per-request telemetry (llm_calls, tokens_in, tokens_out, cost_usd) is
    logged to CloudWatch via logger.info(json.dumps(...)) — NOT returned
    in the response, otherwise clients could tell v2 from v1.

Set AGENT_MOCK=true to bypass the LLM entirely (local testing without a key).
"""

import json
import logging
import os
from typing import Any

from libs.transit_core import route_reliability, anomalies, alerts

_log = logging.getLogger("api_v2.agent")
_log.setLevel(logging.INFO)


# ─── configuration ─────────────────────────────────────────────────────
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://openrouter.ai/api/v1")
LLM_MODEL    = os.getenv("LLM_MODEL",    "mistralai/mistral-small-3.2-24b-instruct")
AGENT_MOCK   = os.getenv("AGENT_MOCK", "false").strip().lower() in ("1", "true", "yes", "on")
MAX_STEPS    = int(os.getenv("AGENT_MAX_STEPS", "4"))

# Pricing per 1M tokens. Override via env for a different model.
PRICE_IN_PER_M  = float(os.getenv("PRICE_IN_PER_M",  "0.10"))
PRICE_OUT_PER_M = float(os.getenv("PRICE_OUT_PER_M", "0.30"))


# ─── tool registry ─────────────────────────────────────────────────────
TOOL_DEFS = [
    {
        "type": "function",
        "function": {
            "name": "route_reliability",
            "description": "Get reliability metrics (score, on-time %, cancel rate, trend) for a route.",
            "parameters": {
                "type": "object",
                "properties": {"route_id": {"type": "string"}},
                "required": ["route_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "anomalies",
            "description": "Get recent anomalies (delays far from baseline) for a route.",
            "parameters": {
                "type": "object",
                "properties": {"route_id": {"type": "string"}},
                "required": ["route_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "alerts",
            "description": "Get active service alerts affecting a route.",
            "parameters": {
                "type": "object",
                "properties": {"route_id": {"type": "string"}},
                "required": ["route_id"],
            },
        },
    },
]

TOOL_FNS = {
    "route_reliability": route_reliability,
    "anomalies": anomalies,
    "alerts": alerts,
}


# ─── system prompt ─────────────────────────────────────────────────────
SYSTEM_PROMPT = (
    "You are a transit reliability assistant. Use the provided tools to "
    "gather real data about a route, then write a concise 2-3 sentence "
    "explanation for a commuter.\n\n"
    "Rules:\n"
    "- ALWAYS call route_reliability first; it is the primary data source.\n"
    "- Call anomalies and alerts if the reliability data suggests they are relevant.\n"
    "- Do NOT state specific numbers in your explanation. Refer to metrics "
    "qualitatively (e.g., 'on-time performance is strong', 'delays have been "
    "getting worse'). The API caller will attach the numeric values separately.\n"
    "- Keep the explanation under 3 sentences.\n"
)


# ─── mock path ─────────────────────────────────────────────────────────
def _run_mock(route_id: str) -> dict[str, Any]:
    """Bypass the LLM. Useful for local tests without an API key."""
    tool_results = {
        "route_reliability": route_reliability(route_id),
        "anomalies": anomalies(route_id),
        "alerts": alerts(route_id),
    }
    if "error" in tool_results["route_reliability"]:
        explanation = f"No data available for route {route_id}."
    else:
        m = tool_results["route_reliability"]
        explanation = (
            f"Route {route_id} shows a reliability trend that is {m['trend']}. "
            f"See the attached metrics for specific figures."
        )
    return {
        "explanation": explanation,
        "tool_results": tool_results,
        "llm_calls": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "cost_usd": 0.0,
        "mocked": True,
    }


# ─── the real agent ────────────────────────────────────────────────────
def _run_real(route_id: str) -> dict[str, Any]:
    from openai import OpenAI  # imported lazily so mock mode needs no key

    client = OpenAI(base_url=LLM_BASE_URL, api_key=os.environ["LLM_API_KEY"])

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Explain the reliability of route {route_id}."},
    ]
    tool_results: dict[str, dict[str, Any]] = {}
    llm_calls = tokens_in = tokens_out = 0
    explanation: str | None = None

    for step in range(MAX_STEPS):
        resp = client.chat.completions.create(
            model=LLM_MODEL,
            messages=messages,
            tools=TOOL_DEFS,
            tool_choice="auto",
        )
        llm_calls += 1
        tokens_in += resp.usage.prompt_tokens
        tokens_out += resp.usage.completion_tokens
        msg = resp.choices[0].message

        if not msg.tool_calls:
            explanation = msg.content or ""
            break

        # Append the assistant turn (with its tool calls) to the history.
        messages.append(msg)

        for tc in msg.tool_calls:
            fn = TOOL_FNS.get(tc.function.name)
            if fn is None:
                result = {"error": f"unknown tool: {tc.function.name}"}
            else:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                    result = fn(**args)
                except Exception as e:  # noqa: BLE001
                    result = {"error": f"tool failed: {e}"}
            tool_results[tc.function.name] = result
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(result),
            })
    else:
        # Max steps exhausted without a final answer.
        explanation = (
            "The assistant was unable to produce a final answer within "
            "the allotted steps."
        )

    # Guarantee a metrics block even if the LLM skipped route_reliability.
    if "route_reliability" not in tool_results:
        tool_results["route_reliability"] = route_reliability(route_id)

    cost_usd = (tokens_in / 1e6) * PRICE_IN_PER_M + (tokens_out / 1e6) * PRICE_OUT_PER_M

    # Per-request telemetry → CloudWatch (stdout/stderr captured by Lambda).
    _log.info(json.dumps({
        "event": "llm_agent_complete",
        "route_id": route_id,
        "llm_calls": llm_calls,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd": round(cost_usd, 8),
        "model": LLM_MODEL,
    }))

    return {
        "explanation": explanation or "",
        "tool_results": tool_results,
        "llm_calls": llm_calls,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd": round(cost_usd, 8),
        "mocked": False,
    }


# ─── public entry point ────────────────────────────────────────────────
def run_agent(route_id: str) -> dict[str, Any]:
    """
    Run the v2 agent. Returns a dict with:
        explanation   : str (LLM-written, number-free)
        tool_results  : dict of tool_name -> tool response (source of truth for numbers)
        llm_calls, tokens_in, tokens_out, cost_usd : telemetry (for logs only)
        mocked        : bool
    """
    if AGENT_MOCK:
        return _run_mock(route_id)
    return _run_real(route_id)
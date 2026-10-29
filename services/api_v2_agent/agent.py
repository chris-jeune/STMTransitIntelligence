
"""
v2 — the LLM agent loop (local llama-cpp-python backend).

Qwen3-0.6B does not reliably emit OpenAI-format tool calls through
llama-cpp-python, so we skip tool calling and call tools directly.
The LLM writes only the explanation.

Contract guarantees:
  * Numbers come from tool_results, never from LLM text.
  * Telemetry logged to CloudWatch, NOT returned in the response.

Set AGENT_MOCK=true to bypass the LLM entirely.
"""

import json
import logging
import os
import re
from typing import Any

from libs.transit_core import route_reliability, anomalies, alerts


_log = logging.getLogger("api_v2.agent")
_log.setLevel(logging.INFO)


# ─── Configuration ────────────────────────────────────────────────

MODEL_PATH = os.getenv("MODEL_PATH", "/var/task/model.gguf")

AGENT_MOCK = os.getenv(
    "AGENT_MOCK", "false"
).strip().lower() in ("1", "true", "yes", "on")

N_CTX = int(os.getenv("MODEL_N_CTX", "2048"))
N_THREADS = int(os.getenv("MODEL_N_THREADS", "4"))


# ─── System prompt ────────────────────────────────────────────────

SYSTEM_PROMPT = (
    "You are a transit reliability assistant. "
    "Write a concise, commuter-friendly explanation based only "
    "on the provided transit data.\n\n"
    "Rules:\n"
    "- Do not state specific numbers; describe metrics qualitatively.\n"
    "- Keep the explanation to 2-3 sentences.\n"
    "- Do not invent information.\n"
    "- A stable trend does not mean there are no disruptions.\n"
    "- If active alerts exist, acknowledge possible disruptions.\n"
    "- Do not claim cancellations are zero unless the data says so.\n"
    "- Never include internal reasoning or <think> tags.\n"
)


# ─── Lazy-loaded model singleton ──────────────────────────────────

_LLM = None


def _get_llm():
    """Load the model once per warm Lambda container."""
    global _LLM

    if _LLM is None:
        from llama_cpp import Llama

        _LLM = Llama(
            model_path=MODEL_PATH,
            n_ctx=N_CTX,
            n_threads=N_THREADS,
            chat_format="qwen",
            verbose=False,
        )

    return _LLM


# ─── Helper functions ─────────────────────────────────────────────

def _fallback_explanation(
    route_id: str,
    metrics: dict[str, Any],
    tool_results: dict[str, dict[str, Any]],
) -> str:
    """Provide a factual explanation when LLM output is unusable."""

    trend = metrics.get("trend", "unknown")
    alert_count = len(
        tool_results["alerts"].get("alerts", [])
    )

    explanation = (
        f"Route {route_id} has a {trend} reliability trend. "
    )

    if alert_count > 0:
        explanation += (
            "There are active service alerts that may affect "
            "your journey, so check for disruptions before travelling."
        )
    else:
        explanation += (
            "Check current service information before travelling."
        )

    return explanation


def _clean_explanation(
    raw_text: str,
    route_id: str,
    metrics: dict[str, Any],
    tool_results: dict[str, dict[str, Any]],
) -> str:
    """Remove reasoning output and reject incomplete generations."""

    explanation = re.sub(
        r"<think>.*?</think>",
        "",
        raw_text,
        flags=re.DOTALL | re.IGNORECASE,
    ).strip()

    # An unclosed reasoning block indicates an incomplete response.
    if (
        not explanation
        or "<think" in explanation.lower()
        or "</think>" in explanation.lower()
    ):
        return _fallback_explanation(
            route_id,
            metrics,
            tool_results,
        )

    # Avoid returning an obviously unfinished generation.
    if explanation[-1] not in ".!?":
        return _fallback_explanation(
            route_id,
            metrics,
            tool_results,
        )

    return explanation


# ─── Mock agent ────────────────────────────────────────────────────

def _run_mock(route_id: str) -> dict[str, Any]:

    tool_results = {
        "route_reliability": route_reliability(route_id),
        "anomalies": anomalies(route_id),
        "alerts": alerts(route_id),
    }

    metrics = tool_results["route_reliability"]

    if "error" in metrics:
        explanation = f"No data available for route {route_id}."
    else:
        explanation = (
            f"Route {route_id} shows a reliability trend "
            f"that is {metrics['trend']}. "
            "See the attached metrics for specific figures."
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


# ─── Real agent ────────────────────────────────────────────────────

def _run_real(route_id: str) -> dict[str, Any]:

    llm = _get_llm()

    # Tools are called directly, not through the LLM.
    tool_results: dict[str, dict[str, Any]] = {
        "route_reliability": route_reliability(route_id),
        "anomalies": anomalies(route_id),
        "alerts": alerts(route_id),
    }

    metrics = tool_results["route_reliability"]

    if "error" in metrics:
        return {
            "explanation": f"No data available for route {route_id}.",
            "tool_results": tool_results,
            "llm_calls": 0,
            "tokens_in": 0,
            "tokens_out": 0,
            "cost_usd": 0.0,
            "mocked": False,
        }

    # Cancellation rate is stored as a fraction.
    # Multiply by 100 to convert it into a percentage.
    cancellation_pct = metrics["cancel_rate_7d"] * 100

    active_alerts = len(
        tool_results["alerts"].get("alerts", [])
    )

    recent_anomalies = len(
        tool_results["anomalies"].get("anomalies", [])
    )

    user_prompt = (
        f"Route {route_id} reliability data:\n"
        f"- Trend: {metrics['trend']}\n"
        f"- On-time performance: "
        f"{metrics['on_time_pct_7d']:.1f}%\n"
        f"- Cancellation rate: {cancellation_pct:.1f}%\n"
        f"- Active alerts: {active_alerts}\n"
        f"- Recent anomalies: {recent_anomalies}\n\n"
        "Write a 2-3 sentence explanation for a commuter. "
        "Do not state numbers. "
        "Acknowledge active alerts when present. "
        "Do not claim there are no cancellations or disruptions "
        "unless supported by the data.\n\n"
        "/no_think"
    )

    # ─── Generate explanation ─────────────────────────────────────

    resp = llm.create_chat_completion(
        messages=[
            {
                "role": "system",
                "content": SYSTEM_PROMPT,
            },
            {
                "role": "user",
                "content": user_prompt,
            },
        ],
        max_tokens=256,
        temperature=0.1,
    )

    # ─── Extract telemetry ────────────────────────────────────────

    usage = resp.get("usage", {})

    tokens_in = usage.get("prompt_tokens", 0)
    tokens_out = usage.get("completion_tokens", 0)

    # ─── Clean model response ─────────────────────────────────────

    raw_explanation = (
        resp["choices"][0]["message"].get("content") or ""
    )

    explanation = _clean_explanation(
        raw_explanation,
        route_id,
        metrics,
        tool_results,
    )

    # ─── CloudWatch logging ───────────────────────────────────────

    _log.info(json.dumps({
        "event": "llm_agent_complete",
        "route_id": route_id,
        "llm_calls": 1,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd": 0.0,
        "model": "qwen3-0.6b-q4_k_m",
    }))

    # ─── Return agent output ──────────────────────────────────────

    return {
        "explanation": explanation,
        "tool_results": tool_results,
        "llm_calls": 1,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd": 0.0,
        "mocked": False,
    }


# ─── Public entry point ───────────────────────────────────────────

def run_agent(route_id: str) -> dict[str, Any]:

    if AGENT_MOCK:
        return _run_mock(route_id)

    return _run_real(route_id)

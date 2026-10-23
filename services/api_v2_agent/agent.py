"""
v2 — the LLM agent loop (local llama-cpp-python backend).

Qwen3-0.6B does not reliably emit OpenAI-format tool calls through
llama-cpp-python, so we skip tool calling and call tools directly. The
LLM writes only the explanation.

Contract guarantees:
  * Numbers come from tool_results, never from LLM text.
  * Telemetry logged to CloudWatch, NOT returned in the response.

Set AGENT_MOCK=true to bypass the LLM entirely (local testing without a model).
"""

import json
import logging
import os
from typing import Any

from libs.transit_core import route_reliability, anomalies, alerts

_log = logging.getLogger("api_v2.agent")
_log.setLevel(logging.INFO)

# ─── configuration ─────────────────────────────────────────────────────
MODEL_PATH = os.getenv("MODEL_PATH", "/var/task/model.gguf")
AGENT_MOCK = os.getenv("AGENT_MOCK", "false").strip().lower() in ("1", "true", "yes", "on")
N_CTX      = int(os.getenv("MODEL_N_CTX", "2048"))
N_THREADS  = int(os.getenv("MODEL_N_THREADS", "4"))

# ─── system prompt ─────────────────────────────────────────────────────
SYSTEM_PROMPT = (
    "You are a transit reliability assistant. Write a concise 2-3 sentence "
    "explanation for a commuter based on the data provided.\n\n"
    "Rules:\n"
    "- Do NOT state specific numbers. Refer to metrics qualitatively.\n"
    "- Keep the explanation under 3 sentences.\n"
)

# ─── lazy-loaded model singleton ──────────────────────────────────────
_LLM = None

def _get_llm():
    """Load the model once per warm Lambda container."""
    global _LLM
    if _LLM is None:
        from llama_cpp import Llama  # lazy import
        _LLM = Llama(
            model_path=MODEL_PATH,
            n_ctx=N_CTX,
            n_threads=N_THREADS,
            chat_format="qwen",
            verbose=False,
        )
    return _LLM


# ─── mock path ─────────────────────────────────────────────────────────
def _run_mock(route_id: str) -> dict[str, Any]:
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


# ─── real agent (llama-cpp-python, no tool calling) ───────────────────
def _run_real(route_id: str) -> dict[str, Any]:
    llm = _get_llm()

    # Call tools directly — no tool calling through the LLM.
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

    user_prompt = (
        f"Route {route_id} reliability data:\n"
        f"- Trend: {metrics['trend']}\n"
        f"- On-time performance: {metrics['on_time_pct_7d']:.1f}%\n"
        f"- Cancellation rate: {metrics['cancel_rate_7d']:.1f}%\n"
        f"- Active alerts: {len(tool_results['alerts'].get('alerts', []))}\n"
        f"- Recent anomalies: {len(tool_results['anomalies'].get('anomalies', []))}\n\n"
        "Write a 2-3 sentence explanation for a commuter. Do not state numbers."
    )

    resp = llm.create_chat_completion(
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        max_tokens=128,
        temperature=0.1,
    )

    usage = resp.get("usage", {})
    tokens_in = usage.get("prompt_tokens", 0)
    tokens_out = usage.get("completion_tokens", 0)
    explanation = resp["choices"][0]["message"].get("content") or ""

    _log.info(json.dumps({
        "event": "llm_agent_complete",
        "route_id": route_id,
        "llm_calls": 1,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd": 0.0,
        "model": "qwen3-0.6b-q4_k_m",
    }))

    return {
        "explanation": explanation,
        "tool_results": tool_results,
        "llm_calls": 1,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd": 0.0,
        "mocked": False,
    }


# ─── public entry point ────────────────────────────────────────────────
def run_agent(route_id: str) -> dict[str, Any]:
    if AGENT_MOCK:
        return _run_mock(route_id)
    return _run_real(route_id)
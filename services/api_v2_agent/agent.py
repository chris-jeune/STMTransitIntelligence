
"""
v2 — the LLM agent loop (local llama-cpp-python backend, Qwen3-0.6B).

The model decides how to handle each request: at every step it picks the
next tool to call, or finishes with an explanation. Qwen3-0.6B does not emit
OpenAI-format tool calls reliably, so each step is a JSON action whose shape
llama-cpp enforces with a JSON schema (grammar-constrained decoding): the
model can only answer {"action": <one of the remaining tools>} or, once
route_reliability has run, {"action": "finish", "explanation": "..."}.
The model chooses which tools, in which order, and when to stop.

Contract guarantees:
  * Numbers come from tool_results, never from LLM text.
  * Telemetry logged to CloudWatch, NOT returned in the response.

Set AGENT_MOCK=true to bypass the LLM entirely.
"""

import json
import logging
import os
import re
from typing import Any, Callable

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
AGENT_MAX_STEPS = int(os.getenv("AGENT_MAX_STEPS", "4"))


# ─── Tools the model can choose from ──────────────────────────────

TOOLS: dict[str, tuple[str, Callable[[str], dict[str, Any]]]] = {
    "route_reliability": (
        "on-time performance, reliability score, cancellation rate and trend over the last 7 days",
        route_reliability,
    ),
    "anomalies": (
        "unusual delays detected at the route's stops in the last 24 hours",
        anomalies,
    ),
    "alerts": (
        "active STM service alerts (detours, construction, disruptions) on the route",
        alerts,
    ),
}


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
            use_mmap=False,  # one sequential read: Lambda loads image files lazily, random mmap reads stall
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

AGENT_PROMPT = (
    "You are a transit reliability agent for Montreal STM buses. To answer a rider, "
    "call tools one at a time, then finish with a short explanation.\n"
    "Reply with JSON only: {\"action\": \"<tool name>\"} to call a tool, or "
    "{\"action\": \"finish\", \"explanation\": \"...\"} once you know enough.\n"
    "Tools:\n"
    + "".join(f"- {name}: {desc}\n" for name, (desc, _) in TOOLS.items())
    + "Explanation rules: 2-3 sentences for a commuter; no specific numbers; only what the "
    "tool results say; mention possible disruptions when there are active alerts or anomalies."
)


def _band(value: float, high: float, low: float, words: tuple[str, str, str]) -> str:
    return words[0] if value >= high else words[1] if value >= low else words[2]


def _summarize(name: str, result: dict[str, Any]) -> str:
    """A tool result in words for the model's next step: short prompts keep each step fast, and with no
    numbers to repeat, the explanation stays qualitative (the response's numbers come from the tools)."""
    if "error" in result:
        return result["error"]
    if name == "route_reliability":
        on_time = _band(result["on_time_pct_7d"], 90, 75, ("high", "moderate", "low"))
        cancels = _band(result["cancel_rate_7d"], 0.05, 0.01, ("frequent", "occasional", "rare"))
        return f"trend {result['trend']}, on-time performance {on_time}, cancellations {cancels}"
    if name == "alerts":
        items = result.get("alerts", [])
        causes = sorted({str(a.get("cause") or "unspecified").lower() for a in items})
        return f"active alerts: {'yes (' + ', '.join(causes) + ')' if items else 'none'}"
    items = result.get("anomalies", [])
    return f"unusual delays in the last day: {'yes' if items else 'none'}"


def _step_schema(allowed: list[str]) -> dict[str, Any]:
    """The JSON the model may answer with: a remaining tool, or (when allowed) finish WITH an explanation.
    Left optional, the 0.6B model finished with a bare {"action": "finish"} and no explanation."""
    options: list[dict[str, Any]] = []
    tools = [a for a in allowed if a != "finish"]
    if tools:
        options.append({"type": "object", "properties": {"action": {"type": "string", "enum": tools}},
                        "required": ["action"]})
    if "finish" in allowed:
        options.append({"type": "object",
                        "properties": {"action": {"const": "finish"},
                                       "explanation": {"type": "string"}},  # length via max_tokens: llama-cpp
                                                                             # can't load minLength/maxLength grammars
                        "required": ["action", "explanation"]})
    return options[0] if len(options) == 1 else {"anyOf": options}


def _decide(llm, messages: list[dict[str, str]], allowed: list[str]) -> tuple[dict[str, Any], int, int]:
    """One step: the model returns a JSON action restricted to `allowed` (grammar-constrained)."""
    schema = _step_schema(allowed)
    resp = llm.create_chat_completion(
        messages=messages,
        response_format={"type": "json_object", "schema": schema},
        max_tokens=160,
        temperature=0.1,
    )
    usage = resp.get("usage", {})
    text = resp["choices"][0]["message"].get("content") or ""
    try:
        decision = json.loads(text)
    except json.JSONDecodeError:
        decision = {}
    return (decision if isinstance(decision, dict) else {},
            usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))


def _run_real(route_id: str) -> dict[str, Any]:

    llm = _get_llm()
    messages = [
        {"role": "system", "content": AGENT_PROMPT},
        {"role": "user", "content": f"How reliable is STM bus route {route_id} right now? /no_think"},
    ]
    called: dict[str, dict[str, Any]] = {}
    chosen: list[str] = []
    raw_explanation = ""
    llm_calls = tokens_in = tokens_out = 0

    # ─── The model picks the next tool, or finishes ───────────────
    for _ in range(AGENT_MAX_STEPS):
        allowed = [name for name in TOOLS if name not in called]
        if "route_reliability" in called:
            allowed.append("finish")  # the response's numbers come from it
        decision, t_in, t_out = _decide(llm, messages, allowed)
        llm_calls, tokens_in, tokens_out = llm_calls + 1, tokens_in + t_in, tokens_out + t_out

        action = decision.get("action")
        if action not in allowed:
            break
        if action == "finish":
            raw_explanation = str(decision.get("explanation") or "").strip()
            if raw_explanation and raw_explanation[-1] not in ".!?":
                raw_explanation += "."  # complete JSON string, just no final period
            break

        result = TOOLS[action][1](route_id)
        called[action] = result
        chosen.append(action)
        messages.append({"role": "assistant", "content": json.dumps({"action": action})})
        messages.append({"role": "user", "content": f"{action} result: {_summarize(action, result)}"})
        if action == "route_reliability" and "error" in result:
            break  # unknown route: nothing left to decide

    # ─── Guarantees the contract needs, whatever the model chose ──
    if "route_reliability" not in called:
        called["route_reliability"] = route_reliability(route_id)
    tool_results = dict(called)
    for name in ("anomalies", "alerts"):  # the response lists them even if the model didn't ask
        if name not in tool_results:
            tool_results[name] = TOOLS[name][1](route_id)

    metrics = tool_results["route_reliability"]
    if "error" in metrics:
        explanation = f"No data available for route {route_id}."
    else:
        explanation = _clean_explanation(raw_explanation, route_id, metrics, tool_results)

    # ─── CloudWatch logging ───────────────────────────────────────
    _log.info(json.dumps({
        "event": "llm_agent_complete",
        "route_id": route_id,
        "tools_chosen": chosen,
        "finished_by_model": bool(raw_explanation),
        "llm_calls": llm_calls,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd": 0.0,
        "model": "qwen3-0.6b-q4_k_m",
    }))

    return {
        "explanation": explanation,
        "tool_results": tool_results,
        "tools_chosen": chosen,
        "llm_calls": llm_calls,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd": 0.0,
        "mocked": False,
    }


# ─── Load the model during Lambda init ────────────────────────────

if not AGENT_MOCK and os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
    _get_llm()


# ─── Public entry point ───────────────────────────────────────────

def run_agent(route_id: str) -> dict[str, Any]:

    if AGENT_MOCK:
        return _run_mock(route_id)

    return _run_real(route_id)


"""
v2 — the LLM agent loop (local llama-cpp-python backend, Qwen3-0.6B).

The model decides how to handle each request: at every step it picks the
next tool to call, or finishes with an explanation. Qwen3-0.6B does not emit
OpenAI-format tool calls reliably, so each step is a JSON action whose shape
llama-cpp enforces with a JSON schema (grammar-constrained decoding): the
model can only answer {"action": <one of the remaining tools>} or, once the
endpoint's required tool has run, {"action": "finish", "explanation": "..."}.
The model chooses which tools, in which order, and when to stop.

Each endpoint is a task (TASKS): the rider's question, the tools offered and
the one the response cannot do without (contracts/endpoints.py). Whatever the
model chooses, the response's fields are filled from the tools afterwards.

Contract guarantees:
  * Numbers come from tool_results, never from LLM text.
  * Telemetry logged to CloudWatch, NOT returned in the response.

Set AGENT_MOCK=true to bypass the LLM entirely.
"""

import json
import logging
import os
import re
from typing import Any, Optional

from contracts.endpoints import ENDPOINTS
from libs import transit_core
from libs.transit_core import explain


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

TOOLS: dict[str, str] = {
    "route_reliability": "on-time performance, reliability score, cancellation rate and trend over the last 7 days",
    "anomalies": "unusual delays detected at the route's stops in the last 24 hours",
    "alerts": "active STM service alerts (detours, construction, disruptions) on the route",
    "live_status": "the route's buses in service right now and how late they are",
    "stop_reliability": "how punctual and regular the stop is, by weekday and hour",
    "segment_delays": "the stretches between two stops where the route gains the most delay",
    "crowding": "how often the route's buses are standing room only or fuller",
    "prediction_accuracy": "how far STM's arrival predictions are from the actual arrival",
}


class Task:
    """One endpoint as the agent sees it: the question, the tools on offer and the one it must call."""

    def __init__(self, question: str, required: str, offered: tuple[str, ...]):
        self.question, self.required, self.offered = question, required, offered


TASKS: dict[str, Task] = {
    "reliability": Task("How reliable is STM bus route {route} right now?", "route_reliability",
                        ("route_reliability", "anomalies", "alerts", "live_status", "crowding",
                         "prediction_accuracy")),
    "live": Task("Where are the buses of STM route {route} right now, and are they late?", "live_status",
                 ("live_status", "alerts", "anomalies")),
    "stop": Task("How reliable is stop {stop} on STM bus route {route}?", "stop_reliability",
                 ("stop_reliability", "anomalies", "alerts")),
    "segments": Task("Where does STM bus route {route} lose time between stops?", "segment_delays",
                     ("segment_delays", "anomalies", "alerts")),
    "crowding": Task("How crowded are the buses of STM route {route}?", "crowding",
                     ("crowding", "live_status", "alerts")),
    "prediction_accuracy": Task("Can riders trust STM's arrival predictions on bus route {route}?",
                                "prediction_accuracy", ("prediction_accuracy", "live_status", "route_reliability")),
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
    """Provide a factual explanation for the reliability endpoint when LLM output is unusable."""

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


def _fallback(endpoint: str, route_id: str, stop_id: Optional[str], results: dict[str, dict[str, Any]]) -> str:
    """The factual explanation used when the model gives none: the reliability wording above, the shared
    template (libs/transit_core/templates.py) for the other endpoints."""
    if endpoint == "reliability":
        return _fallback_explanation(route_id, results["route_reliability"], results)
    return explain(endpoint, route_id, results, stop_id)


def _clean_explanation(raw_text: str, fallback: str) -> str:
    """Remove reasoning output and reject incomplete generations (then `fallback`)."""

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
        return fallback

    # Avoid returning an obviously unfinished generation.
    if explanation[-1] not in ".!?":
        return fallback

    return explanation


def _no_data(endpoint: str, route_id: str, stop_id: Optional[str]) -> str:
    return (f"No data available for stop {stop_id} on route {route_id}." if endpoint == "stop"
            else f"No data available for route {route_id}.")


def _fill(endpoint: str, called: dict[str, dict[str, Any]], route_id: str,
          stop_id: Optional[str]) -> dict[str, dict[str, Any]]:
    """Add the tools the response needs that the model didn't call (the required one first)."""
    e = ENDPOINTS[endpoint]
    results = dict(called)
    if e.required not in results:
        results[e.required] = transit_core.call(e.required, route_id, stop_id)
    if "error" not in results[e.required]:
        for name in e.fills:
            if name not in results:
                results[name] = transit_core.call(name, route_id, stop_id)
    return results


# ─── Mock agent ────────────────────────────────────────────────────

def _run_mock(route_id: str, endpoint: str = "reliability", stop_id: Optional[str] = None) -> dict[str, Any]:

    tool_results = _fill(endpoint, {}, route_id, stop_id)
    required = tool_results[TASKS[endpoint].required]

    if "error" in required:
        explanation = _no_data(endpoint, route_id, stop_id)
    elif endpoint == "reliability":
        explanation = (
            f"Route {route_id} shows a reliability trend "
            f"that is {required['trend']}. "
            "See the attached metrics for specific figures."
        )
    else:
        explanation = f"Route {route_id}: see the attached figures."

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

def _prompt(task: Task) -> str:
    """The system prompt: the JSON protocol and the task's tools only."""
    return (
        "You are a transit reliability agent for Montreal STM buses. To answer a rider, "
        "call tools one at a time, then finish with a short explanation.\n"
        "Reply with JSON only: {\"action\": \"<tool name>\"} to call a tool, or "
        "{\"action\": \"finish\", \"explanation\": \"...\"} once you know enough.\n"
        "Tools:\n"
        + "".join(f"- {name}: {TOOLS[name]}\n" for name in task.offered)
        + "Explanation rules: 2-3 sentences for a commuter; no specific numbers; only what the "
        "tool results say; mention possible disruptions when there are active alerts or anomalies."
    )


AGENT_PROMPT = _prompt(TASKS["reliability"])


def _band(value: float, high: float, low: float, words: tuple[str, str, str]) -> str:
    return words[0] if value >= high else words[1] if value >= low else words[2]


def _weighted_band(cells: list[dict[str, Any]], field: str, high: float, low: float,
                   words: tuple[str, str, str]) -> str:
    pairs = [(c[field], c["sample_count"]) for c in cells if c.get(field) is not None]
    total = sum(n for _, n in pairs)
    return _band(sum(v * n for v, n in pairs) / total, high, low, words) if total else "unknown"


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
    if name == "anomalies":
        items = result.get("anomalies", [])
        return f"unusual delays in the last day: {'yes' if items else 'none'}"
    if name == "live_status":
        if not result["vehicle_count"]:
            return "buses in service: none"
        late = result["mean_delay_s"]
        state = ("delays unknown" if late is None else
                 _band(-late, -120, -300, ("mostly on time", "a few minutes late", "very late")))
        return f"buses in service: yes, {state}"
    if name == "stop_reliability":
        cells = result["cells"]
        punctual = _weighted_band(cells, "on_time_pct", 90, 75, ("high", "moderate", "low"))
        bunching = _weighted_band(cells, "bunching_pct", 20, 5, ("frequent", "occasional", "rare"))
        return f"stop punctuality {punctual}, bus bunching {bunching}"
    if name == "segment_delays":
        segs = result["segments"]
        worst = segs[0]["mean_delay_change_s"] if segs else 0.0
        return f"largest delay gained between two stops: {_band(worst, 90, 30, ('large', 'moderate', 'small'))}"
    if name == "crowding":
        return f"crowded buses: {_band(result['crowded_pct'], 30, 10, ('frequent', 'occasional', 'rare'))}"
    if name == "prediction_accuracy":
        return ("arrival predictions: "
                + _band(-result["mean_abs_error_s"], -60, -120, ("accurate", "fairly accurate", "often off")))
    return "done"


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


def _run_real(route_id: str, endpoint: str = "reliability", stop_id: Optional[str] = None) -> dict[str, Any]:

    task = TASKS[endpoint]
    llm = _get_llm()
    messages = [
        {"role": "system", "content": _prompt(task)},
        {"role": "user", "content": task.question.format(route=route_id, stop=stop_id) + " /no_think"},
    ]
    called: dict[str, dict[str, Any]] = {}
    chosen: list[str] = []
    raw_explanation = ""
    llm_calls = tokens_in = tokens_out = 0

    # ─── The model picks the next tool, or finishes ───────────────
    # The last two calls are kept for the required tool and the explanation: with 6 tools on offer, Qwen
    # otherwise spent all 4 calls on tools and the template fallback wrote the explanation.
    for step in range(AGENT_MAX_STEPS):
        left = AGENT_MAX_STEPS - step  # calls left, this one included
        allowed = [name for name in task.offered if name not in called]
        if task.required in called:
            allowed.append("finish")  # the response's numbers come from it
            if left == 1:
                allowed = ["finish"]
        elif left <= 2:
            allowed = [task.required]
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

        result = transit_core.call(action, route_id, stop_id)
        called[action] = result
        chosen.append(action)
        messages.append({"role": "assistant", "content": json.dumps({"action": action})})
        messages.append({"role": "user", "content": f"{action} result: {_summarize(action, result)}"})
        if action == task.required and "error" in result:
            break  # unknown route or stop: nothing left to decide

    # ─── Guarantees the contract needs, whatever the model chose ──
    tool_results = _fill(endpoint, called, route_id, stop_id)
    if "error" in tool_results[task.required]:
        explanation = _no_data(endpoint, route_id, stop_id)
    else:
        explanation = _clean_explanation(raw_explanation, _fallback(endpoint, route_id, stop_id, tool_results))

    # ─── CloudWatch logging ───────────────────────────────────────
    _log.info(json.dumps({
        "event": "llm_agent_complete",
        "endpoint": endpoint,
        "route_id": route_id,
        "stop_id": stop_id,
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

def run_agent(route_id: str, endpoint: str = "reliability", stop_id: Optional[str] = None) -> dict[str, Any]:

    if AGENT_MOCK:
        return _run_mock(route_id, endpoint, stop_id)

    return _run_real(route_id, endpoint, stop_id)

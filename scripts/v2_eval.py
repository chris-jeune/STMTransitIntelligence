"""Run the v2 agent with the real model on a few routes and report what it decided and how long it took.

Runs inside the v2 image (model and llama-cpp included) with mock data, in a container sized like the Lambda
(.github/workflows/v2-eval.yml mounts the pull request's agent.py into it). Exits 1 if a request is slower
than the latency budget: API Gateway cuts requests at 29 s.

    MOCK_MODE=true AGENT_MOCK=false python v2_eval.py
"""

import json
import sys
import time

BUDGET_S = 25.0
# (endpoint, route, stop) on mock data: alerts + anomalies on 42, a worsening route 51, an unknown route 999
CASES = (("reliability", "42", None), ("reliability", "51", None), ("reliability", "999", None),
         ("live", "42", None), ("stop", "42", "52431"), ("segments", "42", None), ("crowding", "42", None),
         ("prediction_accuracy", "42", None))

sys.path.insert(0, "/var/task")
from api_v2_agent import agent  # noqa: E402

t0 = time.perf_counter()
agent._get_llm()
print(f"model load: {time.perf_counter() - t0:.1f} s")

slow = []
for endpoint, route, stop in CASES:
    t = time.perf_counter()
    out = agent.run_agent(route, endpoint, stop)
    took = time.perf_counter() - t
    if took > BUDGET_S:
        slow.append(f"{endpoint} {route}")
    print(json.dumps({
        "endpoint": endpoint,
        "route": route,
        "seconds": round(took, 1),
        "tools_chosen": out.get("tools_chosen"),
        "llm_calls": out["llm_calls"],
        "tokens_in": out["tokens_in"],
        "tokens_out": out["tokens_out"],
        "explanation": out["explanation"],
    }))

if slow:
    print(f"over the {BUDGET_S:.0f} s budget: {slow}")
    sys.exit(1)

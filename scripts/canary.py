"""Canary controller for the v1 → v2 strangler facade (infra/aws/cloudformation/transit-api.yaml).

Shifts the API Gateway stage canary, measures v2 against the criteria table (CLAUDE.md), and routes all
traffic back to v1 on any violation. Run the load test (loadtest/locustfile.py) at a fixed rate meanwhile.

  availability  v2 (HTTP 5xx answers + Lambda errors incl. timeouts) / v2 invocations  <= 2%
  latency       v2 Lambda p95 duration over the window                         <= 15 s
  correctness   share of sampled requests where v2's answer passes the schema  >= 95%
                and equals v1's in every field but `explanation` (reliability on every
                sampled route, the other endpoints on the first few)
  cost          v2 compute (duration x memory) + model cost from RequestLog    <= $0.01 per request

    python scripts/canary.py status
    python scripts/canary.py set 10                 # send 10% of requests to v2
    python scripts/canary.py evaluate --minutes 10  # measure the last 10 minutes; exit 1 on a violation
    python scripts/canary.py run                    # 10 -> 25 -> 50 -> 100%, 10 min each, evaluate each step
    python scripts/canary.py rollback               # 0% to v2, stage back on v1
    python scripts/canary.py fault on|off           # v2 answers 500 to everything (rollback demo) / back to normal
    python scripts/canary.py smoke                  # after a deploy: both functions answer, no 5xx (CD runs this)

Correctness invokes both functions directly with the same API Gateway event, so those sample calls also
appear in the Lambda metrics. Live data is refreshed every 5 minutes, so v1 and v2 can see two snapshots a few
seconds apart: live fields are compared only when both answers report the same snapshot time. Latency is the Lambda's own duration (gateway overhead excluded). HTTP 5xx comes
from the Transit/API HTTP5xx metric the apps publish (libs/transit_core/request_log.py): Lambda's Errors alone
misses a 500 the app returns, which is exactly what fault injection does.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # contracts/

API_NAME = "transit-reliability-api"
V1 = os.getenv("V1_FUNCTION", "transit-api-v1")
V2 = os.getenv("V2_FUNCTION", "transit-api-v2")
STAGE = os.getenv("CANARY_STAGE", "prod")
REQUEST_LOG = os.getenv("TABLE_REQUESTLOG", "transit-RequestLog")
APP_METRICS = ("Transit/API", "HTTP5xx")  # = request_log.METRIC_NAMESPACE, METRIC_5XX
STEPS = (10, 25, 50, 100)
LIMITS = {"error_pct": 2.0, "p95_ms": 15000.0, "correct_pct": 95.0, "cost_usd": 0.01}
LAMBDA_GB_S_USD, LAMBDA_REQUEST_USD = 0.0000166667, 0.0000002  # x86, us-east-2
SAMPLE_ROUTES = ("18", "24", "51", "55", "67", "80", "105", "121", "139", "141", "165", "439", "467", "69", "45")
ENDPOINT_ROUTES = 3  # the other endpoints are compared on the first few sampled routes
# Live fields, keyed by the snapshot time that says whether v1 and v2 read the same LiveState data.
LIVE_FIELDS = {"live_updated_at": ("live_vehicle_count", "live_mean_delay_s", "live_updated_at"),
               "updated_at": ("vehicle_count", "mean_delay_s", "updated_at", "vehicles")}


# --- pure parts (tested) -------------------------------------------------------------------------------

def proxy_event(route_id: str, stage: str = STAGE, endpoint: str = "reliability",
                stop_id: str | None = None) -> dict[str, Any]:
    """The REST API proxy event API Gateway sends for a GET on one of the contract's endpoints."""
    from contracts.endpoints import ENDPOINTS
    resource = ENDPOINTS[endpoint].path
    params = {"route_id": route_id} if stop_id is None else {"route_id": route_id, "stop_id": stop_id}
    path = resource.format(**params)
    return {"resource": resource, "path": path, "httpMethod": "GET", "headers": {"accept": "application/json"},
            "multiValueHeaders": {"accept": ["application/json"]}, "queryStringParameters": None,
            "multiValueQueryStringParameters": None, "pathParameters": params, "stageVariables": None,
            "requestContext": {"resourcePath": resource, "httpMethod": "GET", "path": f"/{stage}{path}",
                               "stage": stage, "requestId": str(uuid.uuid4()), "identity": {"sourceIp": "127.0.0.1"}},
            "body": None, "isBase64Encoded": False}


def compare(v1: dict, v2: dict, endpoint: str = "reliability") -> list[str]:
    """Why v2's (status, body) is not an acceptable answer for this request; empty if it is. Every field
    must be equal except `explanation`, the one field the versions may word differently, and the live
    fields when the two answers were built from different LiveState snapshots."""
    from contracts.endpoints import ENDPOINTS
    problems = []
    if v1["status"] != v2["status"]:
        return [f"status {v2['status']} vs v1 {v1['status']}"]
    if v2["status"] == 200:
        try:
            ENDPOINTS[endpoint].model.model_validate(v2["body"])
        except Exception as e:  # pydantic.ValidationError
            problems.append(f"schema: {str(e).splitlines()[0]}")
    skip = {"explanation"}
    for stamp, fields in LIVE_FIELDS.items():
        if stamp in v1["body"] and stamp in v2["body"] and v1["body"][stamp] != v2["body"][stamp]:
            skip |= set(fields)  # refreshed between the two calls: not comparable
    a, b = ({k: v for k, v in x["body"].items() if k not in skip} for x in (v1, v2))
    problems += [f"{k}: {b.get(k)!r} vs v1 {a.get(k)!r}" for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]
    return problems


@dataclass
class Measured:
    invocations: int
    errors: int
    p95_ms: float | None
    correct: int
    sampled: int
    cost_per_request: float | None

    def rows(self) -> list[tuple[str, str, str, bool]]:
        """(metric, measured, threshold, passes). No v2 traffic in the window fails availability: a step
        that measured nothing has proven nothing."""
        # HTTP5xx is stamped when a request ends, Invocations when it starts: at the window's edges the 5xx count
        # can exceed the invocations it belongs to, so failures are capped at the requests counted.
        err = 100.0 * min(self.errors, self.invocations) / self.invocations if self.invocations else None
        ok = 100.0 * self.correct / self.sampled if self.sampled else None
        return [
            ("availability", "no v2 requests" if err is None else f"{err:.2f}% of {self.invocations}",
             f"<= {LIMITS['error_pct']:g}%", err is not None and err <= LIMITS["error_pct"]),
            ("p95 latency", "n/a" if self.p95_ms is None else f"{self.p95_ms:.0f} ms",
             f"<= {LIMITS['p95_ms']:.0f} ms", self.p95_ms is not None and self.p95_ms <= LIMITS["p95_ms"]),
            ("correctness", "n/a" if ok is None else f"{ok:.1f}% of {self.sampled}",
             f">= {LIMITS['correct_pct']:g}%", ok is not None and ok >= LIMITS["correct_pct"]),
            ("cost", "n/a" if self.cost_per_request is None else f"${self.cost_per_request:.5f}/request",
             f"<= ${LIMITS['cost_usd']}", self.cost_per_request is not None and self.cost_per_request <= LIMITS["cost_usd"]),
        ]

    def passes(self) -> bool:
        return all(r[3] for r in self.rows())


def compute_cost(avg_duration_ms: float | None, memory_mb: int, model_cost_usd: float) -> float | None:
    if avg_duration_ms is None:
        return None
    return avg_duration_ms / 1000 * memory_mb / 1024 * LAMBDA_GB_S_USD + LAMBDA_REQUEST_USD + model_cost_usd


# --- AWS side ------------------------------------------------------------------------------------------

def _clients():
    import boto3
    return boto3.client("apigateway"), boto3.client("cloudwatch"), boto3.client("lambda"), boto3.resource("dynamodb")


def api_id(apigw) -> str:
    for page in apigw.get_paginator("get_rest_apis").paginate():
        for api in page["items"]:
            if api["name"] == API_NAME:
                return api["id"]
    raise SystemExit(f"REST API {API_NAME} not found: deploy infra/aws/cloudformation/transit-api.yaml first")


def set_percent(apigw, rest_id: str, percent: float) -> None:
    apigw.update_stage(restApiId=rest_id, stageName=STAGE, patchOperations=[
        {"op": "replace", "path": "/canarySettings/percentTraffic", "value": str(percent)}])
    print(f"canary: {percent:g}% of requests to v2")


def set_primary(apigw, rest_id: str, function: str) -> None:
    apigw.update_stage(restApiId=rest_id, stageName=STAGE, patchOperations=[
        {"op": "replace", "path": "/variables/lambdaName", "value": function}])
    print(f"stage now serves {function}")


def rollback(apigw, rest_id: str) -> None:
    set_primary(apigw, rest_id, V1)
    set_percent(apigw, rest_id, 0)


def invoke(lam, function: str, route_id: str, endpoint: str = "reliability", stop_id: str | None = None) -> dict:
    event = proxy_event(route_id, endpoint=endpoint, stop_id=stop_id)
    out = json.loads(lam.invoke(FunctionName=function, Payload=json.dumps(event))["Payload"].read())
    if "statusCode" not in out:  # unhandled exception or timeout
        return {"status": 502, "body": {"error": out.get("errorMessage", "invoke failed")}}
    return {"status": out["statusCode"], "body": json.loads(out.get("body") or "{}")}


def measure(minutes: int, routes: list[str]) -> Measured:
    _, cw, lam, ddb = _clients()
    end = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    start = end - timedelta(minutes=minutes)
    period = minutes * 60

    def q(qid, name, stat, namespace="AWS/Lambda", dim=("FunctionName", V2)):
        return {"Id": qid, "MetricStat": {"Metric": {"Namespace": namespace, "MetricName": name,
                "Dimensions": [{"Name": dim[0], "Value": dim[1]}]}, "Period": period, "Stat": stat}}
    res = cw.get_metric_data(StartTime=start, EndTime=end, MetricDataQueries=[
        q("inv", "Invocations", "Sum"), q("err", "Errors", "Sum"), q("p95", "Duration", "p95"),
        q("avg", "Duration", "Average"),
        q("s5xx", APP_METRICS[1], "Sum", namespace=APP_METRICS[0], dim=("Version", "v2"))])["MetricDataResults"]
    val = {r["Id"]: (sum(r["Values"]) if r["Id"] in ("inv", "err", "s5xx") else (r["Values"][0] if r["Values"] else None))
           for r in res}

    model_cost, logged = 0.0, 0
    try:  # RequestLog is small (TTL); a scan of the window is cheap
        from boto3.dynamodb.conditions import Attr
        table, kw = ddb.Table(REQUEST_LOG), {"FilterExpression": Attr("version").eq("v2") & Attr("created_at").gte(start.isoformat())}
        while True:
            page = table.scan(**kw)
            for item in page["Items"]:
                model_cost, logged = model_cost + float(item.get("cost_usd", 0)), logged + 1
            if "LastEvaluatedKey" not in page:
                break
            kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    except Exception as e:
        print(f"RequestLog not read ({e}); model cost counted as $0")
    memory = lam.get_function_configuration(FunctionName=V2)["MemorySize"]

    correct = sampled = 0
    for route, endpoint, stop_id in samples(lam, routes):
        problems = compare(invoke(lam, V1, route, endpoint, stop_id), invoke(lam, V2, route, endpoint, stop_id), endpoint)
        correct, sampled = correct + (not problems), sampled + 1
        if problems:
            print(f"  {endpoint} route {route}{' stop ' + stop_id if stop_id else ''}: " + "; ".join(problems[:3]))
    return Measured(int(val["inv"]), int(val["err"] + val.get("s5xx", 0)), val["p95"], correct, sampled,
                    compute_cost(val["avg"], memory, model_cost / logged if logged else 0.0))


def samples(lam, routes: list[str]) -> list[tuple[str, str, str | None]]:
    """(route, endpoint, stop) requests to compare: reliability on every route, the other endpoints on the
    first ENDPOINT_ROUTES routes, and the stop endpoint on the first stop of v1's worst segment there."""
    out = [(r, "reliability", None) for r in routes]
    for r in routes[:ENDPOINT_ROUTES]:
        out += [(r, e, None) for e in ("live", "segments", "crowding", "prediction_accuracy")]
        seg = invoke(lam, V1, r, "segments")
        if seg["status"] == 200 and seg["body"].get("segments"):
            out.append((r, "stop", seg["body"]["segments"][0]["from_stop_id"]))
    return out


def report(m: Measured) -> bool:
    width = max(len(r[1]) for r in m.rows())
    for metric, got, limit, ok in m.rows():
        print(f"  {metric:<13} {got:<{width}}  {limit:<14} {'pass' if ok else 'FAIL'}")
    return m.passes()


def promote(apigw, rest_id: str, minutes: int, routes: list[str], measure_fn=measure, sleep=time.sleep) -> bool:
    """10 -> 25 -> 50% with a measured hold at each step, then everything to v2. False = rolled back."""
    for step in STEPS:
        if step == 100:
            set_primary(apigw, rest_id, V2)
            set_percent(apigw, rest_id, 0)
            print("promoted: all traffic on v2")
            return True
        set_percent(apigw, rest_id, step)
        print(f"holding {minutes} min at {step}% (keep the load test running)")
        sleep(minutes * 60)
        if not report(measure_fn(minutes, routes)):
            rollback(apigw, rest_id)
            print(f"violation at {step}%: rolled back, all traffic on v1")
            return False
    return True


def smoke(lam, routes: list[str]) -> bool:
    """Both versions answer every route, and every endpoint on the first route, without a server error
    (404 for a route or stop without data is fine)."""
    calls = [(r, "reliability", None) for r in routes]
    calls += [(routes[0], e, None) for e in ("live", "segments", "crowding", "prediction_accuracy")]
    calls.append((routes[0], "stop", "00000"))  # an unknown stop: 404, but it runs the whole stop path
    ok = True
    for function in (V1, V2):
        statuses = [_invoke_after_cold_start(lam, function, r, e, s) for r, e, s in calls]
        print(f"  {function}: {statuses}")
        ok &= all(s < 500 for s in statuses)
    return ok


COLD_START_TRIES = 4  # a new v2 image needs about two invocations to load the model (10 s init limit, 29 s cut)


def _invoke_after_cold_start(lam, function: str, route_id: str, endpoint: str, stop_id: str | None) -> int:
    """Status of one call, retried while the invocation itself fails (502: init or timeout cut). A 5xx the
    app returns is not retried: that is a real failure."""
    for attempt in range(1, COLD_START_TRIES + 1):
        status = invoke(lam, function, route_id, endpoint, stop_id)["status"]
        if status != 502 or attempt == COLD_START_TRIES:
            return status
        print(f"  {function} {endpoint} {route_id}: invocation failed (cold start?), retry {attempt}")
    return status


def set_fault(lam, on: bool) -> None:
    """Flip v2's FAULT_INJECT, keeping its other variables (Lambda replaces the whole map). The next deploy
    resets it to the stack's FaultInject parameter."""
    env = lam.get_function_configuration(FunctionName=V2).get("Environment", {}).get("Variables", {})
    env["FAULT_INJECT"] = "true" if on else "false"
    lam.update_function_configuration(FunctionName=V2, Environment={"Variables": env})
    lam.get_waiter("function_updated_v2").wait(FunctionName=V2)
    print(f"{V2}: FAULT_INJECT={env['FAULT_INJECT']}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    s = sub.add_parser("set")
    s.add_argument("percent", type=float)
    sub.add_parser("rollback")
    f = sub.add_parser("fault")
    f.add_argument("state", choices=["on", "off"])
    sm = sub.add_parser("smoke")
    sm.add_argument("--routes", default="51,999", help="routes to call on both functions")
    for name in ("evaluate", "run"):
        e = sub.add_parser(name)
        e.add_argument("--minutes", type=int, default=10, help="window per step (default 10)")
        e.add_argument("--routes", default=",".join(SAMPLE_ROUTES), help="routes to compare v1 and v2 on")
    args = p.parse_args()
    if args.cmd == "smoke":
        sys.exit(0 if smoke(_clients()[2], args.routes.split(",")) else 1)
    if args.cmd == "fault":
        set_fault(_clients()[2], args.state == "on")
        return
    apigw = _clients()[0]
    rest_id = api_id(apigw)

    if args.cmd == "status":
        st = apigw.get_stage(restApiId=rest_id, stageName=STAGE)
        print(f"stage {STAGE}: primary {st['variables'].get('lambdaName')}, "
              f"canary {st.get('canarySettings', {}).get('percentTraffic', 0)}% to "
              f"{st.get('canarySettings', {}).get('stageVariableOverrides', {}).get('lambdaName')}")
    elif args.cmd == "set":
        set_percent(apigw, rest_id, args.percent)
    elif args.cmd == "rollback":
        rollback(apigw, rest_id)
    elif args.cmd == "evaluate":
        sys.exit(0 if report(measure(args.minutes, args.routes.split(","))) else 1)
    else:
        sys.exit(0 if promote(apigw, rest_id, args.minutes, args.routes.split(",")) else 1)


if __name__ == "__main__":
    main()

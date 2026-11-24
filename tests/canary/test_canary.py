import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import canary  # noqa: E402

GOOD = {"route_id": "51", "reliability_score": 0.82, "on_time_pct_7d": 81.5, "cancel_rate_7d": 0.01,
        "trend": "stable", "computed_at": "2026-11-23T07:00:00Z", "active_alerts": [], "recent_anomalies": [],
        "explanation": "Route 51 is mostly on time."}


def test_proxy_event_is_a_rest_api_get():
    e = canary.proxy_event("51", stage="prod")
    assert e["httpMethod"] == "GET" and e["path"] == "/routes/51/reliability"
    assert e["pathParameters"] == {"route_id": "51"} and e["requestContext"]["stage"] == "prod"


def test_same_answer_with_other_wording_is_correct():
    v2 = dict(GOOD, explanation="Expect a reliable trip on the 51.")
    assert canary.compare({"status": 200, "body": GOOD}, {"status": 200, "body": v2}) == []


def test_a_different_number_or_status_is_wrong():
    v2 = dict(GOOD, on_time_pct_7d=80.0)
    assert canary.compare({"status": 200, "body": GOOD}, {"status": 200, "body": v2}) == ["on_time_pct_7d: 80.0 vs v1 81.5"]
    assert canary.compare({"status": 200, "body": GOOD}, {"status": 500, "body": {}}) == ["status 500 vs v1 200"]


def test_v2_body_must_pass_the_schema():
    v2 = dict(GOOD, reliability_score=1.7)
    bad = canary.compare({"status": 200, "body": dict(GOOD, reliability_score=1.7)}, {"status": 200, "body": v2})
    assert len(bad) == 1 and bad[0].startswith("schema:")


def test_both_404_is_correct():
    nf = {"status": 404, "body": {"detail": "No data for route 999"}}
    assert canary.compare(nf, dict(nf)) == []


def test_criteria():
    ok = canary.Measured(invocations=600, errors=6, p95_ms=4200, correct=15, sampled=15, cost_per_request=0.0004)
    assert ok.passes() and [r[3] for r in ok.rows()] == [True, True, True, True]
    slow = canary.Measured(600, 6, 15100, 15, 15, 0.0004)
    assert [r[0] for r in slow.rows() if not r[3]] == ["p95 latency"]
    erring = canary.Measured(600, 13, 900, 14, 15, 0.0004)  # 2.2% errors, 93% correct
    assert [r[0] for r in erring.rows() if not r[3]] == ["availability", "correctness"]
    idle = canary.Measured(0, 0, None, 15, 15, None)
    broken = canary.Measured(54, 56, 12, 0, 15, 0.00001)  # rollback demo: more 5xx than invocations in the window
    assert broken.rows()[0][1] == "100.00% of 54" and not broken.rows()[0][3]
    assert not idle.passes()


def test_cost_per_request():
    # 2 s at 3008 MB: 2 x 2.9375 GB-s x $0.0000166667 + $0.0000002 + $0.001 of model tokens
    assert abs(canary.compute_cost(2000, 3008, 0.001) - (2 * 3008 / 1024 * 0.0000166667 + 0.0000002 + 0.001)) < 1e-12
    assert canary.compute_cost(None, 512, 0) is None


class FakeGateway:
    """Records the stage the way API Gateway would after each update_stage patch."""

    def __init__(self):
        self.stage = {"lambdaName": canary.V1, "percent": 0.0}
        self.history = []

    def update_stage(self, restApiId, stageName, patchOperations):
        for op in patchOperations:
            if op["path"] == "/canarySettings/percentTraffic":
                self.stage["percent"] = float(op["value"])
            elif op["path"] == "/variables/lambdaName":
                self.stage["lambdaName"] = op["value"]
        self.history.append(dict(self.stage))


GREEN = canary.Measured(600, 0, 900, 15, 15, 0.0002)
FAULTY = canary.Measured(600, 600, 900, 0, 15, 0.0002)  # FAULT_INJECT=true: every v2 request 500s


def test_full_promotion_moves_every_request_to_v2():
    gw, holds = FakeGateway(), []
    assert canary.promote(gw, "api", 10, ["51"], measure_fn=lambda m, r: GREEN, sleep=holds.append)
    assert [h["percent"] for h in gw.history[:3]] == [10, 25, 50] and holds == [600, 600, 600]
    assert gw.stage == {"lambdaName": canary.V2, "percent": 0.0}


def test_a_violation_rolls_everything_back_to_v1():
    gw, results = FakeGateway(), iter([GREEN, FAULTY])
    assert not canary.promote(gw, "api", 10, ["51"], measure_fn=lambda m, r: next(results), sleep=lambda s: None)
    assert [h["percent"] for h in gw.history[:2]] == [10, 25]  # passed 10%, failed at 25%
    assert gw.stage == {"lambdaName": canary.V1, "percent": 0.0}


class FakeLambda:
    def __init__(self, statuses=None):
        self.env = {"MOCK_MODE": "false", "TABLE_ALERTS": "transit-Alerts", "FAULT_INJECT": "false"}
        self.statuses = statuses or {}

    def get_function_configuration(self, FunctionName):
        return {"Environment": {"Variables": dict(self.env)}}

    def update_function_configuration(self, FunctionName, Environment):
        self.env = Environment["Variables"]

    def get_waiter(self, name):
        return type("W", (), {"wait": lambda self, **k: None})()


def test_fault_switch_keeps_the_other_variables():
    lam = FakeLambda()
    canary.set_fault(lam, True)
    assert lam.env == {"MOCK_MODE": "false", "TABLE_ALERTS": "transit-Alerts", "FAULT_INJECT": "true"}
    canary.set_fault(lam, False)
    assert lam.env["FAULT_INJECT"] == "false" and lam.env["TABLE_ALERTS"] == "transit-Alerts"


def test_smoke_accepts_404_but_not_5xx(monkeypatch):
    answers = {(canary.V1, "51"): 200, (canary.V1, "999"): 404, (canary.V2, "51"): 200, (canary.V2, "999"): 404}
    monkeypatch.setattr(canary, "invoke", lambda lam, f, r: {"status": answers[(f, r)], "body": {}})
    assert canary.smoke(None, ["51", "999"])
    answers[(canary.V2, "51")] = 502
    assert not canary.smoke(None, ["51", "999"])

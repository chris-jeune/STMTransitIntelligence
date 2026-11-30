import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import canary  # noqa: E402

GOOD = {"route_id": "51", "reliability_score": 0.82, "on_time_pct_7d": 81.5, "cancel_rate_7d": 0.01,
        "trend": "stable", "computed_at": "2026-11-23T07:00:00Z", "active_alerts": [], "recent_anomalies": [],
        "live_vehicle_count": 4, "live_mean_delay_s": 75.0, "live_updated_at": "2026-11-30T15:02:10Z",
        "crowded_pct": 12.5, "prediction_error_s": 44.0, "explanation": "Route 51 is mostly on time."}


def test_proxy_event_is_a_rest_api_get():
    e = canary.proxy_event("51", stage="prod")
    assert e["httpMethod"] == "GET" and e["path"] == "/routes/51/reliability"
    assert e["pathParameters"] == {"route_id": "51"} and e["requestContext"]["stage"] == "prod"


def test_proxy_event_for_the_stop_endpoint():
    e = canary.proxy_event("51", endpoint="stop", stop_id="51022")
    assert e["path"] == "/routes/51/stops/51022/reliability"
    assert e["resource"] == "/routes/{route_id}/stops/{stop_id}/reliability"
    assert e["pathParameters"] == {"route_id": "51", "stop_id": "51022"}


def test_live_fields_are_compared_only_on_the_same_snapshot():
    refreshed = dict(GOOD, live_vehicle_count=6, live_mean_delay_s=20.0, live_updated_at="2026-11-30T15:07:10Z")
    assert canary.compare({"status": 200, "body": GOOD}, {"status": 200, "body": refreshed}) == []
    same_snapshot = dict(GOOD, live_vehicle_count=6)
    assert canary.compare({"status": 200, "body": GOOD}, {"status": 200, "body": same_snapshot}) == [
        "live_vehicle_count: 6 vs v1 4"]
    refreshed_but_wrong = dict(refreshed, on_time_pct_7d=10.0)  # the other numbers still have to match
    assert canary.compare({"status": 200, "body": GOOD}, {"status": 200, "body": refreshed_but_wrong}) == [
        "on_time_pct_7d: 10.0 vs v1 81.5"]


def test_other_endpoints_are_checked_against_their_own_schema():
    body = {"route_id": "51", "mean_abs_error_s": 44.0, "window": "last 56 days", "computed_at": "x",
            "horizons": [], "explanation": "ok"}
    assert canary.compare({"status": 200, "body": body}, {"status": 200, "body": body}, "prediction_accuracy") == []
    bad = canary.compare({"status": 200, "body": body}, {"status": 200, "body": dict(body, mean_abs_error_s=-1)},
                         "prediction_accuracy")
    assert bad[0].startswith("schema:")


def test_samples_cover_every_endpoint_on_the_first_routes(monkeypatch):
    seg = {"status": 200, "body": {"segments": [{"from_stop_id": "51010"}]}}
    monkeypatch.setattr(canary, "invoke", lambda lam, f, r, e="reliability", s=None: seg)
    out = canary.samples(None, ["51", "18", "24", "55"])
    assert [x for x in out if x[1] == "reliability"] == [(r, "reliability", None) for r in ("51", "18", "24", "55")]
    assert {x[1] for x in out if x[0] == "51"} == {"reliability", "live", "segments", "crowding",
                                                  "prediction_accuracy", "stop"}
    assert ("51", "stop", "51010") in out and not [x for x in out if x[0] == "55" and x[1] != "reliability"]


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
    seen = []

    def invoke(lam, f, r, e="reliability", s=None):
        seen.append((f, r, e))
        return {"status": answers[(f, r)], "body": {}}
    monkeypatch.setattr(canary, "invoke", invoke)
    assert canary.smoke(None, ["51", "999"])
    assert {e for f, r, e in seen if f == canary.V2} == {"reliability", "live", "segments", "crowding",
                                                        "prediction_accuracy", "stop"}
    answers[(canary.V2, "51")] = 502
    assert not canary.smoke(None, ["51", "999"])


def test_smoke_waits_out_a_cold_start_but_not_an_app_error(monkeypatch):
    replies = {canary.V1: [], canary.V2: [502, 502]}  # a new v2 image: two failed invocations, then fine

    def invoke(lam, f, r, e="reliability", s=None):
        return {"status": replies[f].pop(0) if replies[f] else 200, "body": {}}
    monkeypatch.setattr(canary, "invoke", invoke)
    assert canary.smoke(None, ["51"])
    calls = []

    def app_error(lam, f, r, e="reliability", s=None):
        calls.append(f)
        return {"status": 500 if f == canary.V2 else 200, "body": {}}
    monkeypatch.setattr(canary, "invoke", app_error)
    assert not canary.smoke(None, ["51"])
    assert calls.count(canary.V2) == 6  # one call per endpoint, no retry on a 500 the app returned


def test_the_canary_runs_without_fastapi():
    """CD's smoke step installs only boto3 and pydantic: the endpoint list must import without FastAPI."""
    import subprocess
    code = ("import sys; sys.modules['fastapi'] = None; sys.path[:0] = ['.', 'scripts']; import canary; "
            "print(canary.proxy_event('51', endpoint='stop', stop_id='1')['path'])")
    root = Path(__file__).resolve().parents[2]
    out = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "/routes/51/stops/1/reliability"

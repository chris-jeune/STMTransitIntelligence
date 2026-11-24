import boto3
import pytest
from fastapi.testclient import TestClient
from moto import mock_aws

from libs.transit_core import request_log


@pytest.fixture
def logged(monkeypatch):
    calls = []
    monkeypatch.setattr(request_log, "log_request", lambda *a, **k: calls.append((a, k)))
    return calls


def test_v1_logs_each_request_with_the_route_template(logged):
    from services.api_v1.v1_main import app
    c = TestClient(app)
    assert c.get("/routes/42/reliability").status_code == 200
    assert c.get("/routes/999/reliability").status_code == 404
    (a1, k1), (a2, _) = logged
    assert a1[0] == "v1" and a1[1] == "/routes/{route_id}/reliability" and a1[3] == 200 and k1 == {}
    assert a2[3] == 404 and a1[2] >= 0


def test_v2_logs_agent_usage(logged):
    from services.api_v2_agent.v2_main import app
    r = TestClient(app).get("/routes/42/reliability")
    assert r.status_code == 200 and "llm_calls" not in r.json()  # telemetry never reaches the client
    (a, k), = logged
    assert a[0] == "v2" and a[3] == 200
    assert k == {"llm_calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0}  # mocked agent


def test_log_request_writes_an_item(monkeypatch):
    for key, value in {"AWS_ACCESS_KEY_ID": "t", "AWS_SECRET_ACCESS_KEY": "t", "AWS_DEFAULT_REGION": "us-east-2"}.items():
        monkeypatch.setenv(key, value)
    with mock_aws():
        table = boto3.resource("dynamodb").create_table(
            TableName="transit-RequestLog", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "request_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "request_id", "AttributeType": "S"}])
        item = request_log.log_request("v2", "/routes/{route_id}/reliability", 1234, 200, 2, 900, 120, 0.00031,
                                       table=table)
        stored = table.get_item(Key={"request_id": item["request_id"]})["Item"]
        assert stored["version"] == "v2" and stored["tokens_in"] == 900 and float(stored["cost_usd"]) == 0.00031
        assert stored["ttl"] - int(float(stored["ttl"])) == 0


def test_a_failed_write_never_raises():
    class Broken:
        def put_item(self, **_):
            raise RuntimeError("no credentials")
    assert request_log.log_request("v1", "/x", 5, 200, table=Broken()) is None


def test_emf_line_counts_5xx_by_version():
    import json
    rec = json.loads(request_log.emf_line("v2", 500, now_ms=1))
    spec = rec["_aws"]["CloudWatchMetrics"][0]
    assert spec["Namespace"] == request_log.METRIC_NAMESPACE and spec["Dimensions"] == [["Version"]]
    assert {m["Name"] for m in spec["Metrics"]} == {"Requests", request_log.METRIC_5XX}
    assert (rec["Version"], rec["Requests"], rec[request_log.METRIC_5XX]) == ("v2", 1, 1)
    assert json.loads(request_log.emf_line("v1", 404))[request_log.METRIC_5XX] == 0


def test_fault_injection_is_counted_as_5xx_in_lambda(monkeypatch, capsys, logged):
    """The rollback demo's 500 must reach the availability metric even though the function succeeds."""
    import json
    from services.api_v2_agent.v2_main import app
    monkeypatch.setenv("FAULT_INJECT", "true")
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "transit-api-v2")
    assert TestClient(app).get("/routes/42/reliability").status_code == 500
    lines = [json.loads(l) for l in capsys.readouterr().out.splitlines() if l.startswith('{"_aws"')]
    assert [(r["Version"], r[request_log.METRIC_5XX]) for r in lines] == [("v2", 1)]


def test_no_metric_line_outside_lambda(monkeypatch, capsys, logged):
    from services.api_v1.v1_main import app
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    TestClient(app).get("/routes/42/reliability")
    assert '"_aws"' not in capsys.readouterr().out

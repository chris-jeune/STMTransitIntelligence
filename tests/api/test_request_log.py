import os
import sys
from pathlib import Path

os.environ.setdefault("MOCK_MODE", "true")
os.environ["AGENT_MOCK"] = "true"  # v2 without the local model
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import boto3  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from moto import mock_aws  # noqa: E402

from libs.transit_core import request_log  # noqa: E402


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

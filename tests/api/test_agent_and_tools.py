"""Unit tests for the v2 agent's helpers and the transit_core shim used by both APIs (tools, template, DynamoDB
access). The DynamoDB tests run the real-mode code against moto."""

from decimal import Decimal

import boto3
import pytest
from moto import mock_aws

from libs.transit_core import config, db, templates, tools
from services.api_v2_agent import agent

METRICS = {"route_id": "42", "reliability_score": 0.87, "on_time_pct_7d": 91.2, "cancel_rate_7d": 0.03,
           "trend": "improving", "computed_at": "2026-10-17T12:00:00Z"}
WITH_ALERT = {"alerts": {"alerts": [{"alert_key": "a"}]}, "anomalies": {"anomalies": []}}
NO_ALERT = {"alerts": {"alerts": []}, "anomalies": {"anomalies": []}}


# --- agent: cleaning the model's text -----------------------------------------------------------------

def test_think_blocks_are_removed():
    out = agent._clean_explanation("<think>reasoning</think>Route 42 runs well.", "42", METRICS, NO_ALERT)
    assert out == "Route 42 runs well."


@pytest.mark.parametrize("raw", ["", "<think>never closed", "Route 42 is mostly", "</think> stray"])
def test_unusable_output_falls_back_to_facts(raw):
    out = agent._clean_explanation(raw, "42", METRICS, WITH_ALERT)
    assert out.startswith("Route 42 has a improving reliability trend.") and "active service alerts" in out


def test_fallback_without_alerts():
    assert agent._fallback_explanation("51", dict(METRICS, trend="worsening"), NO_ALERT) == (
        "Route 51 has a worsening reliability trend. Check current service information before travelling.")


def allowed_actions(schema):
    options = schema.get("anyOf", [schema])
    names = []
    for o in options:
        action = o["properties"]["action"]
        names += action.get("enum", [action.get("const")])
    return names


class FakeLLM:
    """Answers each step with the next scripted JSON action and records what the agent offered it."""

    def __init__(self, *actions):
        self.actions, self.calls = list(actions), []

    def create_chat_completion(self, messages, response_format=None, **kw):
        allowed = allowed_actions(response_format["schema"])
        self.calls.append({"messages": [dict(m) for m in messages], "allowed": allowed})
        text = self.actions.pop(0) if self.actions else '{"action": "finish"}'
        return {"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 100, "completion_tokens": 10}}


def run(monkeypatch, route, *actions):
    llm = FakeLLM(*actions)
    monkeypatch.setattr(agent, "_get_llm", lambda: llm)
    return agent._run_real(route), llm


def test_the_model_chooses_the_tools_and_when_to_stop(monkeypatch):
    out, llm = run(monkeypatch, "42", '{"action": "route_reliability"}', '{"action": "alerts"}',
                   '{"action": "finish", "explanation": "Route 42 mostly runs on time, but expect a detour."}')
    assert out["tools_chosen"] == ["route_reliability", "alerts"]
    assert (out["llm_calls"], out["tokens_in"], out["tokens_out"]) == (3, 300, 30)
    assert out["explanation"] == "Route 42 mostly runs on time, but expect a detour."
    assert out["tool_results"]["route_reliability"]["on_time_pct_7d"] == 91.2  # numbers come from the tool
    assert out["tool_results"]["anomalies"]["anomalies"]  # not chosen, still filled for the contract
    # the model saw each tool's result before choosing the next step
    assert llm.calls[1]["messages"][-1]["content"] == (
        "route_reliability result: trend improving, on-time performance high, cancellations occasional")
    assert llm.calls[2]["messages"][-1]["content"] == "alerts result: active alerts: yes (construction)"


def test_finish_is_offered_only_after_route_reliability(monkeypatch):
    _, llm = run(monkeypatch, "42", '{"action": "anomalies"}', '{"action": "route_reliability"}',
                 '{"action": "finish", "explanation": "Fine."}')
    assert [c["allowed"] for c in llm.calls] == [
        ["route_reliability", "anomalies", "alerts"],
        ["route_reliability", "alerts"],
        ["alerts", "finish"],
    ]


def test_steps_are_capped(monkeypatch):
    monkeypatch.setattr(agent, "AGENT_MAX_STEPS", 2)
    out, llm = run(monkeypatch, "51", '{"action": "alerts"}', '{"action": "anomalies"}', '{"action": "route_reliability"}')
    assert out["llm_calls"] == 2 and out["tools_chosen"] == ["alerts", "anomalies"]
    assert out["tool_results"]["route_reliability"]["trend"] == "worsening"  # fetched by the guardrail
    assert out["explanation"].startswith("Route 51 has a worsening reliability trend.")  # fallback


def test_unusable_model_output_falls_back(monkeypatch):
    out, _ = run(monkeypatch, "42", "not json at all")
    assert out["llm_calls"] == 1 and out["tools_chosen"] == []
    assert out["explanation"].startswith("Route 42 has a improving reliability trend.")


def test_unknown_route_stops_after_the_model_asks_for_it(monkeypatch):
    out, llm = run(monkeypatch, "999", '{"action": "route_reliability"}', '{"action": "alerts"}')
    assert out["llm_calls"] == 1 and len(llm.calls) == 1
    assert "error" in out["tool_results"]["route_reliability"]
    assert out["explanation"] == "No data available for route 999."


def test_the_prompt_lists_every_tool_and_disables_thinking(monkeypatch):
    _, llm = run(monkeypatch, "42", '{"action": "route_reliability"}', '{"action": "finish", "explanation": "Ok."}')
    system, user = llm.calls[0]["messages"][:2]
    assert all(name in system["content"] for name in agent.TOOLS)
    assert user["content"].endswith("/no_think")


# --- shim: tools and template -------------------------------------------------------------------------

def test_reliability_score_in_percent_is_normalised(monkeypatch):
    monkeypatch.setattr(tools, "fetch_route_summary", lambda r: dict(METRICS, reliability_score=Decimal("87")))
    assert tools.route_reliability("42")["reliability_score"] == 0.87


def test_missing_trend_defaults_to_stable(monkeypatch):
    s = {k: v for k, v in METRICS.items() if k != "trend"}
    monkeypatch.setattr(tools, "fetch_route_summary", lambda r: s)
    assert tools.route_reliability("42")["trend"] == "stable"


def test_tools_fill_defaults_for_sparse_items(monkeypatch):
    monkeypatch.setattr(tools, "fetch_active_alerts", lambda r: [{"alert_key": "k", "start": Decimal("5")}])
    monkeypatch.setattr(tools, "fetch_recent_anomalies", lambda r, hours: [{"z_score": Decimal("4.2")}])
    a = tools.alerts("42")["alerts"][0]
    assert (a["start"], a["end"], a["status"], a["cause"]) == (5, 0, "active", "")
    assert tools.anomalies("42")["anomalies"][0] == {"detected_at": "", "stop_id": "", "observed_delay_s": 0.0,
                                                     "baseline_delay_s": 0.0, "z_score": 4.2}


@pytest.mark.parametrize("alerts,anomalies,tail", [
    (0, 0, "The trend is stable."),
    (2, 1, "1 recent anomaly detected. 2 active service alerts."),
    (1, 3, "3 recent anomalies detected. 1 active service alert."),
])
def test_template_counts(alerts, anomalies, tail):
    assert templates.explanation_template(dict(METRICS, trend="stable"), alerts, anomalies).endswith(tail)


# --- shim: DynamoDB access in real mode (moto) --------------------------------------------------------

@pytest.fixture
def real_db(monkeypatch):
    for k, v in {"AWS_ACCESS_KEY_ID": "t", "AWS_SECRET_ACCESS_KEY": "t", "AWS_DEFAULT_REGION": "us-east-2",
                 "TABLE_ROUTESUMMARY": "transit-RouteSummary", "TABLE_ANOMALIES": "transit-Anomalies",
                 "TABLE_ALERTS": "transit-Alerts"}.items():
        monkeypatch.setenv(k, v)
    with mock_aws():
        from botocore.exceptions import ClientError
        res = boto3.resource("dynamodb")
        for name, hk, sk in (("transit-RouteSummary", "route_id", None), ("transit-Anomalies", "route_id", "sk"),
                             ("transit-Alerts", "route_short_name", "alert_key")):
            keys = [{"AttributeName": hk, "KeyType": "HASH"}] + ([{"AttributeName": sk, "KeyType": "RANGE"}] if sk else [])
            res.create_table(TableName=name, BillingMode="PAY_PER_REQUEST", KeySchema=keys,
                             AttributeDefinitions=[{"AttributeName": k["AttributeName"], "AttributeType": "S"} for k in keys])
        monkeypatch.setattr(config, "MOCK_MODE", False)
        monkeypatch.setattr(db, "_dynamodb", res)
        monkeypatch.setattr(db, "ClientError", ClientError)
        yield res


def test_route_summary_from_the_prefixed_table(real_db):
    real_db.Table("transit-RouteSummary").put_item(Item={**METRICS, "reliability_score": Decimal("0.87"),
                                                         "on_time_pct_7d": Decimal("91.2"), "cancel_rate_7d": Decimal("0.03")})
    assert tools.route_reliability("42")["on_time_pct_7d"] == 91.2
    assert tools.route_reliability("13") == {"error": "No RouteSummary for route_id=13"}


def test_only_active_alerts_and_recent_anomalies(real_db):
    from datetime import datetime, timedelta, timezone
    alerts = real_db.Table("transit-Alerts")
    alerts.put_item(Item={"route_short_name": "42", "alert_key": "a", "status": "active"})
    alerts.put_item(Item={"route_short_name": "42", "alert_key": "b", "status": "resolved"})
    assert [a["alert_key"] for a in db.fetch_active_alerts("42")] == ["a"]
    now = datetime.now(timezone.utc)
    an = real_db.Table("transit-Anomalies")
    for hours_ago in (1, 30):
        t = (now - timedelta(hours=hours_ago)).isoformat()
        an.put_item(Item={"route_id": "42", "sk": f"{t}#5", "detected_at": t, "z_score": Decimal("4")})
    assert len(db.fetch_recent_anomalies("42", hours=24)) == 1


def test_a_missing_table_degrades_to_empty(real_db, monkeypatch):
    monkeypatch.setenv("TABLE_ALERTS", "no-such-table")
    assert db.fetch_active_alerts("42") == []


def test_the_model_never_sees_numbers():
    import re
    for name, result in (("route_reliability", tools.route_reliability("51")), ("alerts", tools.alerts("42")),
                         ("anomalies", tools.anomalies("42"))):
        assert not re.search(r"\d", agent._summarize(name, result)), name


def test_an_explanation_without_final_period_is_kept(monkeypatch):
    out, _ = run(monkeypatch, "42", '{"action": "route_reliability"}',
                 '{"action": "finish", "explanation": "Route 42 is mostly on time"}')
    assert out["explanation"] == "Route 42 is mostly on time."


def test_finish_requires_an_explanation_in_the_schema():
    schema = agent._step_schema(["alerts", "finish"])
    tool, finish = schema["anyOf"]
    assert tool["properties"]["action"]["enum"] == ["alerts"] and tool["required"] == ["action"]
    assert finish["required"] == ["action", "explanation"]
    assert finish["properties"]["explanation"] == {"type": "string"}  # no length rules: they break llama-cpp's grammar
    assert "anyOf" not in agent._step_schema(["route_reliability", "alerts"])  # before route_reliability: tools only
    assert agent._step_schema(["finish"])["properties"]["action"] == {"const": "finish"}

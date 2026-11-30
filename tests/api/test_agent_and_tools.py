"""Unit tests for the v2 agent's helpers and the transit_core shim used by both APIs (tools, template, DynamoDB
access). The DynamoDB tests run the real-mode code against moto."""

from decimal import Decimal

import boto3
import pytest
from moto import mock_aws

from libs import transit_core
from libs.transit_core import config, db, templates, tools
from services.api_v2_agent import agent

METRICS = {"route_id": "42", "reliability_score": 0.87, "on_time_pct_7d": 91.2, "cancel_rate_7d": 0.03,
           "trend": "improving", "computed_at": "2026-10-17T12:00:00Z"}
WITH_ALERT = {"alerts": {"alerts": [{"alert_key": "a"}]}, "anomalies": {"anomalies": []}}
NO_ALERT = {"alerts": {"alerts": []}, "anomalies": {"anomalies": []}}


# --- agent: cleaning the model's text -----------------------------------------------------------------

def test_think_blocks_are_removed():
    out = agent._clean_explanation("<think>reasoning</think>Route 42 runs well.", "fallback")
    assert out == "Route 42 runs well."


@pytest.mark.parametrize("raw", ["", "<think>never closed", "Route 42 is mostly", "</think> stray"])
def test_unusable_output_falls_back_to_facts(raw):
    fallback = agent._fallback("reliability", "42", None, dict(WITH_ALERT, route_reliability=METRICS))
    out = agent._clean_explanation(raw, fallback)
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
    rest = ["live_status", "crowding", "prediction_accuracy"]
    assert [c["allowed"] for c in llm.calls] == [
        ["route_reliability", "anomalies", "alerts"] + rest,
        ["route_reliability", "alerts"] + rest,
        ["alerts"] + rest + ["finish"],
    ]


def test_the_last_call_can_only_finish_once_the_required_tool_ran(monkeypatch):
    out, llm = run(monkeypatch, "42", '{"action": "live_status"}', '{"action": "crowding"}',
                   '{"action": "route_reliability"}',
                   '{"action": "finish", "explanation": "Route 42 runs well, but buses get full at peak."}')
    assert llm.calls[-1]["allowed"] == ["finish"] and out["llm_calls"] == 4
    assert out["explanation"] == "Route 42 runs well, but buses get full at peak."


def test_the_last_two_calls_are_kept_for_the_required_tool_and_finish(monkeypatch):
    # what the real model did on route 42: two optional tools first, the required one only when forced
    out, llm = run(monkeypatch, "42", '{"action": "live_status"}', '{"action": "crowding"}',
                   '{"action": "route_reliability"}', '{"action": "finish", "explanation": "Route 42 is fine."}')
    assert [c["allowed"] for c in llm.calls[2:]] == [["route_reliability"], ["finish"]]
    assert out["tools_chosen"] == ["live_status", "crowding", "route_reliability"]
    assert out["explanation"] == "Route 42 is fine."


def test_steps_are_capped(monkeypatch):
    monkeypatch.setattr(agent, "AGENT_MAX_STEPS", 2)
    out, llm = run(monkeypatch, "51", '{"action": "alerts"}', '{"action": "anomalies"}')
    assert llm.calls[0]["allowed"] == ["route_reliability"]  # two calls left: the required tool first
    assert out["llm_calls"] == 1 and out["tools_chosen"] == []  # "alerts" was not allowed: stop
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
    assert all(name in system["content"] for name in agent.TASKS["reliability"].offered)
    assert "stop_reliability" not in system["content"]  # only the task's own tools are offered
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
                         ("anomalies", tools.anomalies("42")), ("live_status", tools.live_status("42")),
                         ("live_status", tools.live_status("51")),
                         ("stop_reliability", tools.stop_reliability("42", "52431")),
                         ("segment_delays", tools.segment_delays("42")), ("crowding", tools.crowding("42")),
                         ("prediction_accuracy", tools.prediction_accuracy("42"))):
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


# --- the newer tables: tools, agent tasks, DynamoDB reads ---------------------------------------------

def test_live_status_drops_expired_rows_and_averages_known_delays():
    live = tools.live_status("42")
    assert [v["vehicle_id"] for v in live["vehicles"]] == ["39108", "40231", "41777"]  # 38001 is past its ttl
    assert (live["vehicle_count"], live["mean_delay_s"], live["updated_at"]) == (3, 150.0, "2026-10-17T12:04:30Z")
    assert tools.live_status("51") == {"vehicles": [], "vehicle_count": 0, "mean_delay_s": None, "updated_at": None}


def test_segments_are_weighted_over_cells_and_worst_first():
    segs = tools.segment_delays("42")["segments"]
    # 52418 -> 52431: (45 x 40 + 75 x 60) / 100 = 63
    assert [(s["from_stop_id"], s["mean_delay_change_s"], s["sample_count"]) for s in segs] == [
        ("52418", 63.0, 100), ("52402", 12.0, 50), ("52431", -8.0, 30)]
    assert segs[0]["p90_delay_change_s"] == 156.0  # (120 x 40 + 180 x 60) / 100


def test_route_wide_crowding_and_prediction_error_are_sample_weighted():
    assert tools.crowding("42")["crowded_pct"] == 29.0  # (35 x 80 + 5 x 20) / 100
    assert tools.prediction_accuracy("42")["mean_abs_error_s"] == 48.0  # (38 x 300 + 78 x 100) / 400
    assert [h["horizon"] for h in tools.prediction_accuracy("42")["horizons"]] == ["00-05", "05-10"]


def test_stop_cells_are_ordered_and_unknown_stops_are_errors():
    cells = tools.stop_reliability("42", "52431")["cells"]
    assert [(c["weekday"], c["hour"]) for c in cells] == [(0, 8), (0, 17), (5, 10)]
    assert tools.stop_reliability("42", "1") == {"error": "No Baselines for stop_id=1 on route_id=42"}


@pytest.mark.parametrize("endpoint", list(agent.TASKS))
def test_every_task_requires_its_endpoint_tool_and_offers_only_known_tools(endpoint):
    from contracts.endpoints import ENDPOINTS
    task = agent.TASKS[endpoint]
    assert task.required == ENDPOINTS[endpoint].required and task.required in task.offered
    assert set(task.offered) <= set(agent.TOOLS) and set(agent.TOOLS) == set(transit_core.TOOLS)


def test_the_model_chooses_tools_on_a_new_endpoint(monkeypatch):
    llm = FakeLLM('{"action": "alerts"}', '{"action": "crowding"}',
                  '{"action": "finish", "explanation": "Buses on route 42 are often full at peak times."}')
    monkeypatch.setattr(agent, "_get_llm", lambda: llm)
    out = agent._run_real("42", "crowding")
    assert out["tools_chosen"] == ["alerts", "crowding"]
    assert [c["allowed"] for c in llm.calls] == [["crowding", "live_status", "alerts"],
                                                 ["crowding", "live_status"], ["live_status", "finish"]]
    assert "crowded buses: occasional" in llm.calls[2]["messages"][-1]["content"]
    assert out["tool_results"]["crowding"]["crowded_pct"] == 29.0
    assert out["explanation"] == "Buses on route 42 are often full at peak times."


def test_the_stop_task_passes_the_stop_and_falls_back_to_the_template(monkeypatch):
    llm = FakeLLM('{"action": "stop_reliability"}', "garbage")
    monkeypatch.setattr(agent, "_get_llm", lambda: llm)
    out = agent._run_real("42", "stop", "52431")
    assert "stop 52431" in llm.calls[0]["messages"][1]["content"]
    assert out["explanation"] == templates.explain("stop", "42", out["tool_results"], "52431")
    missing = agent._run_real("42", "stop", "1")
    assert missing["explanation"] == "No data available for stop 1 on route 42."


@pytest.fixture
def new_tables(real_db, monkeypatch):
    specs = {"LiveState": "vehicle_id", "Baselines": "sk", "SegmentDelays": "sk", "Crowding": "sk",
             "PredictionAccuracy": "horizon"}
    for name, sk in specs.items():
        monkeypatch.setenv(f"TABLE_{name.upper()}", f"transit-{name}")
        keys = [{"AttributeName": "route_id", "KeyType": "HASH"}, {"AttributeName": sk, "KeyType": "RANGE"}]
        real_db.create_table(TableName=f"transit-{name}", BillingMode="PAY_PER_REQUEST", KeySchema=keys,
                             AttributeDefinitions=[{"AttributeName": k["AttributeName"], "AttributeType": "S"} for k in keys])
    return real_db


def test_stop_baselines_are_read_by_sort_key_prefix(new_tables):
    t = new_tables.Table("transit-Baselines")
    for sk in ("52431#0#8", "52431#1#8", "524310#0#8"):  # the last one is another stop
        stop, wd, hr = sk.split("#")
        t.put_item(Item={"route_id": "42", "sk": sk, "stop_id": stop, "weekday": int(wd), "hour": int(hr),
                         "on_time_pct": Decimal("80.5"), "sample_count": 40, "window": "last 56 days",
                         "computed_at": "2026-11-30T07:30:00Z"})
    cells = tools.stop_reliability("42", "52431")["cells"]
    assert [(c["weekday"], c["on_time_pct"]) for c in cells] == [(0, 80.5), (1, 80.5)]


def test_large_partitions_are_read_page_by_page(new_tables):
    t = new_tables.Table("transit-SegmentDelays")
    pad = "x" * 3000  # ~3 KB items: 400 of them exceed one 1 MB query page
    with t.batch_writer() as b:
        for i in range(400):
            b.put_item(Item={"route_id": "42", "sk": f"0#{i:04d}#{i + 1:04d}#0#8", "direction_id": 0,
                             "from_stop_id": f"{i:04d}", "to_stop_id": f"{i + 1:04d}", "weekday": 0, "hour": 8,
                             "mean_delay_change_s": Decimal(i), "p90_delay_change_s": Decimal(i), "sample_count": 1,
                             "window": "last 56 days", "computed_at": "2026-11-30T07:30:00Z", "pad": pad})
    assert len(db.fetch_segment_delays("42")) == 400
    assert tools.segment_delays("42")["segments"][0]["from_stop_id"] == "0399"


def test_expired_live_rows_are_ignored(new_tables):
    import time
    t = new_tables.Table("transit-LiveState")
    base = {"route_id": "42", "trip_id": "t", "current_stop_id": "1", "status": "STOPPED_AT",
            "latitude": Decimal("45.5"), "longitude": Decimal("-73.6"), "updated_at": "2026-11-30T12:00:00Z"}
    t.put_item(Item={**base, "vehicle_id": "fresh", "delay_s": 90, "ttl": int(time.time()) + 300})
    t.put_item(Item={**base, "vehicle_id": "stale", "delay_s": 900, "ttl": int(time.time()) - 60})
    live = tools.live_status("42")
    assert [v["vehicle_id"] for v in live["vehicles"]] == ["fresh"] and live["mean_delay_s"] == 90.0

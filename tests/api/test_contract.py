"""The guide checks of services/api_v1/V1_TESTING.md and services/api_v2_agent/V2_TESTING.md (tests 2.1–2.7),
automated on mock data. The parity tests are the assignment's core rule: a client cannot tell v1 from v2."""

import pytest

FIELDS = ["active_alerts", "cancel_rate_7d", "computed_at", "explanation", "on_time_pct_7d",
          "recent_anomalies", "reliability_score", "route_id", "trend"]


# --- 2.1 to 2.3: responses ------------------------------------------------------------------------------

@pytest.mark.parametrize("client", ["v1", "v2"])
def test_known_route_full_payload(client, request):
    r = request.getfixturevalue(client).get("/routes/42/reliability")
    assert r.status_code == 200
    body = r.json()
    assert sorted(body) == FIELDS
    assert (body["route_id"], body["reliability_score"], body["on_time_pct_7d"], body["cancel_rate_7d"],
            body["trend"], body["computed_at"]) == ("42", 0.87, 91.2, 0.03, "improving", "2026-10-17T12:00:00Z")
    assert [a["cause"] for a in body["active_alerts"]] == ["CONSTRUCTION"]
    assert body["active_alerts"][0]["status"] == "active"
    assert [a["z_score"] for a in body["recent_anomalies"]] == [3.8, 2.9]


def test_v1_explanation_is_the_template(v1):
    assert v1.get("/routes/42/reliability").json()["explanation"] == (
        "Route 42 is 91.2% on time over the last 7 days, with a reliability score of 0.87. "
        "The trend is improving. 2 recent anomalies detected. 1 active service alert.")
    assert v1.get("/routes/51/reliability").json()["explanation"].endswith(
        "The trend is getting worse. 1 recent anomaly detected.")


@pytest.mark.parametrize("client", ["v1", "v2"])
def test_unknown_route_is_a_404_envelope(client, request):
    r = request.getfixturevalue(client).get("/routes/999/reliability")
    assert r.status_code == 404 and r.json() == {"detail": "No RouteSummary for route_id=999"}


@pytest.mark.parametrize("client", ["v1", "v2"])
def test_worsening_route_with_no_alerts(client, request):
    body = request.getfixturevalue(client).get("/routes/51/reliability").json()
    assert (body["trend"], body["on_time_pct_7d"], body["active_alerts"], len(body["recent_anomalies"])) == (
        "worsening", 71.4, [], 1)


# --- 2.4, 2.5: OpenAPI and version identity -----------------------------------------------------------

@pytest.mark.xfail(strict=True, reason="V1_TESTING.md 2.4 expects all nine fields required, but active_alerts and "
                                        "recent_anomalies use default_factory=list, so OpenAPI lists only seven; "
                                        "both versions still always send them. Contract decision for Jeff.")
@pytest.mark.parametrize("client", ["v1", "v2"])
def test_openapi_requires_all_nine_fields(client, request):
    spec = request.getfixturevalue(client).get("/openapi.json").json()
    assert sorted(spec["components"]["schemas"]["ReliabilityResponse"]["required"]) == FIELDS


@pytest.mark.parametrize("client", ["v1", "v2"])
def test_openapi_lists_every_field_and_hides_whoami(client, request):
    spec = request.getfixturevalue(client).get("/openapi.json").json()
    assert sorted(spec["components"]["schemas"]["ReliabilityResponse"]["properties"]) == FIELDS
    assert "/_whoami" not in spec["paths"]  # demo-only endpoint stays out of the contract


def test_whoami(v1, v2):
    assert v1.get("/_whoami").json() == {"version": "v1", "mock_mode": True}
    assert v2.get("/_whoami").json() == {"version": "v2", "mock_mode": True, "agent_mock": True, "fault_inject": False}


# --- 2.6: fault injection -----------------------------------------------------------------------------

def test_fault_injection_is_env_only_and_reversible(v2, monkeypatch):
    monkeypatch.setenv("FAULT_INJECT", "true")
    r = v2.get("/routes/42/reliability")
    assert r.status_code == 500 and r.json() == {"detail": "Simulated v2 failure (canary demo)"}
    assert v2.get("/_whoami").json()["fault_inject"] is True
    monkeypatch.delenv("FAULT_INJECT")
    assert v2.get("/routes/42/reliability").status_code == 200


@pytest.mark.parametrize("value", ["1", "yes", "ON", " true "])
def test_fault_injection_accepts_the_usual_true_spellings(v2, monkeypatch, value):
    monkeypatch.setenv("FAULT_INJECT", value)
    assert v2.get("/routes/51/reliability").status_code == 500


# --- 2.7: parity --------------------------------------------------------------------------------------

@pytest.mark.parametrize("route", ["42", "51", "999"])
def test_v1_and_v2_answer_alike(v1, v2, route):
    a, b = v1.get(f"/routes/{route}/reliability"), v2.get(f"/routes/{route}/reliability")
    assert a.status_code == b.status_code
    assert set(a.json()) == set(b.json())
    assert {k: v for k, v in a.json().items() if k != "explanation"} == \
           {k: v for k, v in b.json().items() if k != "explanation"}
    assert a.headers["content-type"] == b.headers["content-type"]


def test_openapi_specs_are_identical(v1, v2):
    s1, s2 = v1.get("/openapi.json").json(), v2.get("/openapi.json").json()
    assert s1 == s2  # paths, parameters, schemas, info: nothing tells the versions apart


def test_committed_contract_matches_the_apps(v1):
    """contracts/openapi.yaml is generated by scripts/generate_openapi.py; it must not drift from the code."""
    import yaml
    from pathlib import Path
    committed = yaml.safe_load((Path(__file__).resolve().parents[2] / "contracts" / "openapi.yaml").read_text(encoding="utf-8"))
    generated = v1.get("/openapi.json").json()
    assert committed["paths"] == generated["paths"]
    assert committed["components"] == generated["components"]


# --- publishing: public URL, API key, CORS, route_id format --------------------------------------------

def test_spec_names_the_public_url_and_the_api_key(v1):
    from contracts import publish
    spec = v1.get("/openapi.json").json()
    assert spec["servers"][0]["url"] == publish.SERVER_URL
    assert spec["components"]["securitySchemes"]["apiKey"] == {"type": "apiKey", "in": "header", "name": "x-api-key"}
    assert spec["security"] == [{"apiKey": []}]


@pytest.mark.parametrize("client", ["v1", "v2"])
def test_cross_origin_gets_are_allowed(client, request):
    r = request.getfixturevalue(client).get("/routes/42/reliability", headers={"Origin": "https://app.swaggerhub.com"})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "*"


@pytest.mark.parametrize("client", ["v1", "v2"])
@pytest.mark.parametrize("bad", ["1234567", "51-E", "a_b"])
def test_malformed_route_ids_are_rejected_before_any_lookup(client, bad, request):
    r = request.getfixturevalue(client).get(f"/routes/{bad}/reliability")
    assert r.status_code == 422

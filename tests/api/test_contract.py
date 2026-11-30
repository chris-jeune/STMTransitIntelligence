"""The guide checks of services/api_v1/V1_TESTING.md and services/api_v2_agent/V2_TESTING.md (tests 2.1–2.7),
automated on mock data. The parity tests are the assignment's core rule: a client cannot tell v1 from v2."""

import pytest

FIELDS = ["active_alerts", "cancel_rate_7d", "computed_at", "crowded_pct", "explanation", "live_mean_delay_s",
          "live_updated_at", "live_vehicle_count", "on_time_pct_7d", "prediction_error_s", "recent_anomalies",
          "reliability_score", "route_id", "trend"]
PATHS = ["/routes/42/reliability", "/routes/51/reliability", "/routes/999/reliability", "/routes/42/live",
         "/routes/51/live", "/routes/42/stops/52431/reliability", "/routes/42/stops/1/reliability",
         "/routes/42/segments", "/routes/999/segments", "/routes/42/crowding", "/routes/51/crowding",
         "/routes/42/prediction-accuracy", "/routes/51/prediction-accuracy"]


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
    assert (body["live_vehicle_count"], body["live_mean_delay_s"], body["live_updated_at"], body["crowded_pct"],
            body["prediction_error_s"]) == (3, 150.0, "2026-10-17T12:04:30Z", 29.0, 48.0)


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
    # no bus in service and no crowding data: the fields are there, with null values
    assert (body["live_vehicle_count"], body["live_mean_delay_s"], body["crowded_pct"]) == (0, None, None)


# --- 2.4, 2.5: OpenAPI and version identity -----------------------------------------------------------

@pytest.mark.parametrize("client", ["v1", "v2"])
def test_openapi_requires_every_field_of_every_response(client, request):
    schemas = request.getfixturevalue(client).get("/openapi.json").json()["components"]["schemas"]
    assert sorted(schemas["ReliabilityResponse"]["required"]) == FIELDS
    from contracts.endpoints import ENDPOINTS
    nested = ("LiveVehicle", "StopBaseline", "SegmentSummary", "CrowdingCell", "PredictionHorizon")
    for name in [e.model.__name__ for e in ENDPOINTS.values()] + list(nested):
        schema = schemas[name]  # null is allowed where there is no data, but the field is always sent
        assert sorted(schema["required"]) == sorted(schema["properties"]), name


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

@pytest.mark.parametrize("path", PATHS)
def test_v1_and_v2_answer_alike(v1, v2, path):
    a, b = v1.get(path), v2.get(path)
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
@pytest.mark.parametrize("tail", ["reliability", "live", "segments", "crowding", "prediction-accuracy",
                                  "stops/52431/reliability"])
def test_malformed_route_ids_are_rejected_before_any_lookup(client, bad, tail, request):
    r = request.getfixturevalue(client).get(f"/routes/{bad}/{tail}")
    assert r.status_code == 422


@pytest.mark.parametrize("client", ["v1", "v2"])
@pytest.mark.parametrize("bad", ["12345678901", "52-431"])
def test_malformed_stop_ids_are_rejected(client, bad, request):
    assert request.getfixturevalue(client).get(f"/routes/42/stops/{bad}/reliability").status_code == 422


# --- the newer endpoints ------------------------------------------------------------------------------

def test_the_spec_lists_the_six_endpoints(v1):
    from contracts.endpoints import ENDPOINTS
    assert sorted(v1.get("/openapi.json").json()["paths"]) == sorted(e.path for e in ENDPOINTS.values())


@pytest.mark.parametrize("client", ["v1", "v2"])
def test_live_answers_even_without_buses(client, request):
    c = request.getfixturevalue(client)
    body = c.get("/routes/42/live").json()
    assert (body["vehicle_count"], body["mean_delay_s"], len(body["vehicles"])) == (3, 150.0, 3)
    assert body["vehicles"][0]["vehicle_id"] == "39108" and body["vehicles"][0]["bearing"] is None
    empty = c.get("/routes/51/live")
    assert empty.status_code == 200 and empty.json()["vehicles"] == []


@pytest.mark.parametrize("client", ["v1", "v2"])
@pytest.mark.parametrize("path,detail", [
    ("/routes/42/stops/1/reliability", "No Baselines for stop_id=1 on route_id=42"),
    ("/routes/999/segments", "No SegmentDelays for route_id=999"),
    ("/routes/51/crowding", "No Crowding for route_id=51"),
    ("/routes/999/prediction-accuracy", "No PredictionAccuracy for route_id=999"),
])
def test_endpoints_without_data_are_404_envelopes(client, path, detail, request):
    r = request.getfixturevalue(client).get(path)
    assert r.status_code == 404 and r.json() == {"detail": detail}


def test_v1_explanations_are_templates(v1):
    assert v1.get("/routes/42/live").json()["explanation"] == (
        "3 buses are in service on route 42. On average they are 2 min 30 s late.")
    assert v1.get("/routes/51/live").json()["explanation"] == "No bus of route 51 is in service right now."
    assert v1.get("/routes/42/segments").json()["explanation"] == (
        "Route 42 gains the most delay between stops 52418 and 52431: 1 min 3 s on average.")
    assert v1.get("/routes/42/stops/52431/reliability").json()["explanation"].endswith(
        "It is least punctual on Monday at 17:00 (64.0% on time).")
    assert v1.get("/routes/42/crowding").json()["explanation"] == (
        "On route 42, 29.0% of bus observations are standing room only or fuller.")
    assert v1.get("/routes/42/prediction-accuracy").json()["explanation"] == (
        "STM's arrival predictions for route 42 are off by 48 s on average.")


@pytest.mark.parametrize("path", ["/routes/42/live", "/routes/42/segments", "/routes/42/stops/52431/reliability"])
def test_fault_injection_covers_every_endpoint(v2, monkeypatch, path):
    monkeypatch.setenv("FAULT_INJECT", "true")
    assert v2.get(path).status_code == 500

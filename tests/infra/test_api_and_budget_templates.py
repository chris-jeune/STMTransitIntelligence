"""The canary facade and the cost guard rails, checked at the level that matters for the demo: v1 by default,
v2 only through the canary, alarms at the criteria-table limits, every budget alert reaching the team."""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import canary  # noqa: E402
from cfn import load  # noqa: E402

API = load("transit-api.yaml")
R = API["Resources"]


def of_type(template, kind):
    return {k: v for k, v in template["Resources"].items() if v["Type"] == kind}


def test_stage_serves_v1_and_the_canary_overrides_to_v2():
    stage = R["Stage"]["Properties"]
    assert stage["Variables"] == {"lambdaName": {"Ref": "V1FunctionName"}}
    canary_setting = stage["CanarySetting"]
    assert canary_setting["StageVariableOverrides"] == {"lambdaName": {"Ref": "V2FunctionName"}}
    assert canary_setting["PercentTraffic"] == {"Ref": "CanaryPercent"} and API["Parameters"]["CanaryPercent"]["Default"] == 0
    assert canary_setting["UseStageCache"] is False


def test_names_match_the_canary_script():
    assert R["Api"]["Properties"]["Name"] == canary.API_NAME
    assert API["Parameters"]["V1FunctionName"]["Default"] == canary.V1
    assert API["Parameters"]["V2FunctionName"]["Default"] == canary.V2
    assert API["Parameters"]["StageName"]["Default"] == canary.STAGE


def test_integration_picks_the_function_from_the_stage_variable():
    method = R["ReliabilityMethod"]["Properties"]
    integration = method["Integration"]
    assert integration["Type"] == "AWS_PROXY" and integration["IntegrationHttpMethod"] == "POST"
    assert "function:${!stageVariables.lambdaName}/invocations" in integration["Uri"]["Fn::Sub"]  # escaped for Sub
    assert method["HttpMethod"] == "GET"


def _gateway_paths():
    """{full path: resource id} for every gateway resource that has a GET method."""
    resources = {k: v["Properties"] for k, v in of_type(API, "AWS::ApiGateway::Resource").items()}

    def path(rid):
        node, parts = resources[rid], []
        while True:
            parts.insert(0, node["PathPart"])
            parent = node["ParentId"]
            if parent == {"Fn::GetAtt": ["Api", "RootResourceId"]}:
                return "/" + "/".join(parts)
            node = resources[parent["Ref"]]
    methods = of_type(API, "AWS::ApiGateway::Method").values()
    return {path(m["Properties"]["ResourceId"]["Ref"]): m["Properties"] for m in methods
            if m["Properties"]["HttpMethod"] == "GET"}


def test_only_the_contract_routes_are_exposed():
    # a catch-all would let clients reach /_whoami, which names the version that answered
    from contracts.endpoints import ENDPOINTS
    gets = _gateway_paths()
    assert sorted(gets) == sorted(e.path for e in ENDPOINTS.values())
    for path, method in gets.items():
        params = {p.strip("{}") for p in path.split("/") if p.startswith("{")}
        assert method["RequestParameters"] == {f"method.request.path.{p}": True for p in params}, path
        assert method["Integration"] == R["ReliabilityMethod"]["Properties"]["Integration"], path
    preflights = [m for m in of_type(API, "AWS::ApiGateway::Method").values()
                  if m["Properties"]["HttpMethod"] == "OPTIONS"]
    assert len(preflights) == len(gets)


def test_the_gateway_may_invoke_both_versions():
    permissions = of_type(API, "AWS::Lambda::Permission").values()
    assert sorted(p["Properties"]["FunctionName"]["Ref"] for p in permissions) == ["V1FunctionName", "V2FunctionName"]
    assert all(p["Properties"]["Principal"] == "apigateway.amazonaws.com" for p in permissions)


def test_alarms_use_the_criteria_table_limits():
    err, lat = R["V2ErrorRateAlarm"]["Properties"], R["V2LatencyAlarm"]["Properties"]
    assert err["Threshold"] == canary.LIMITS["error_pct"] and err["ComparisonOperator"] == "GreaterThanThreshold"
    assert lat["Threshold"] == canary.LIMITS["p95_ms"] and lat["ExtendedStatistic"] == "p95"
    stats = {m["Id"]: m["MetricStat"]["Metric"] for m in err["Metrics"] if "MetricStat" in m}
    assert {m["MetricName"] for m in stats.values()} == {"Errors", "Invocations", "HTTP5xx"}
    lam = [m for m in stats.values() if m["Namespace"] == "AWS/Lambda"]
    assert all(m["Dimensions"][0]["Value"] == {"Ref": "V2FunctionName"} for m in lam)
    # the 5xx the app returns, published by request_log; the alarm and canary.py count it with the same names
    from libs.transit_core import request_log
    app = stats["s5xx"]
    assert (app["Namespace"], app["MetricName"]) == (request_log.METRIC_NAMESPACE, request_log.METRIC_5XX) == canary.APP_METRICS
    assert app["Dimensions"] == [{"Name": "Version", "Value": "v2"}]
    assert "(err + s5xx)" in next(m["Expression"] for m in err["Metrics"] if "Expression" in m)
    assert lat["Dimensions"][0]["Value"] == {"Ref": "V2FunctionName"}


def test_dashboard_body_is_valid_json_with_v1_and_v2():
    body, values = R["Dashboard"]["Properties"]["DashboardBody"]["Fn::Sub"]
    filled = re.sub(r"\$\{([^}!]+)\}", lambda m: "x" if m.group(1) in values or "::" in m.group(1) else m.group(0), body)
    widgets = json.loads(filled)["widgets"]
    assert len(widgets) == 6
    names = {w["properties"].get("title") for w in widgets}
    assert {"Requests per minute", "Error % (5xx + timeouts)", "p95 latency (ms)", "Canary alarms"} <= names
    assert set(re.findall(r"\$\{([^}]+)\}", body)) - set(values) == {"AWS::Region", "StageName"}


def test_every_budget_alert_reaches_the_whole_team():
    budget = load("transit-budget.yaml")
    budgets = of_type(budget, "AWS::Budgets::Budget")
    assert {b["Properties"]["Budget"]["TimeUnit"] for b in budgets.values()} == {"MONTHLY", "DAILY"}
    thresholds = []
    for b in budgets.values():
        for n in b["Properties"]["NotificationsWithSubscribers"]:
            subs = n["Subscribers"]
            assert subs[0] == {"SubscriptionType": "EMAIL", "Address": {"Ref": "Email1"}}
            assert [s["Fn::If"][0] for s in subs[1:]] == ["HasEmail2", "HasEmail3"]
            thresholds.append((b["Properties"]["Budget"]["TimeUnit"], n["Notification"]["NotificationType"],
                               n["Notification"]["Threshold"]))
    assert sorted(thresholds) == [("DAILY", "ACTUAL", 100), ("MONTHLY", "ACTUAL", 50), ("MONTHLY", "ACTUAL", 80),
                                  ("MONTHLY", "ACTUAL", 100), ("MONTHLY", "FORECASTED", 100)]
    anomaly = budget["Resources"]["AnomalySubscription"]["Properties"]
    assert len(anomaly["Subscribers"]) == 3 and json.loads(anomaly["ThresholdExpression"]["Fn::Sub"].replace(
        "${AnomalyThresholdUsd}", "3"))["Dimensions"]["Values"] == ["3"]


def test_data_bucket_keeps_raw_2_days_and_curated_63():
    bucket = load("transit-shared.yaml")["Resources"]["DataBucket"]["Properties"]
    rules = {r["Id"]: r for r in bucket["LifecycleConfiguration"]["Rules"]}
    assert (rules["raw-2-days"]["Prefix"], rules["raw-2-days"]["ExpirationInDays"]) == ("raw/", 2)
    assert (rules["curated-63-days"]["Prefix"], rules["curated-63-days"]["ExpirationInDays"]) == ("curated/", 63)
    assert all(r["Status"] == "Enabled" for r in rules.values())
    assert not any(r.get("Prefix", "").startswith("static") for r in rules.values())  # GTFS versions kept forever


def test_tables_cannot_be_deleted():
    tables = {v["Properties"]["TableName"]: v["Properties"]
              for v in load("transit-shared.yaml")["Resources"].values() if v["Type"] == "AWS::DynamoDB::Table"}
    assert len(tables) == 9 and all(t["DeletionProtectionEnabled"] is True for t in tables.values())
    # no point-in-time recovery: it is billed per GB-month, and the project stays on free features
    assert not any("PointInTimeRecoverySpecification" in t for t in tables.values())


def test_bucket_refuses_insecure_transport():
    policy = load("transit-shared.yaml")["Resources"]["DataBucketPolicy"]["Properties"]["PolicyDocument"]
    deny = policy["Statement"][0]
    assert deny["Effect"] == "Deny" and deny["Action"] == "s3:*" and deny["Principal"] == "*"
    assert deny["Condition"] == {"Bool": {"aws:SecureTransport": "false"}}
    assert len(deny["Resource"]) == 2  # the bucket and every object in it


def test_dependabot_covers_every_pinned_ecosystem():
    import yaml
    from pathlib import Path
    cfg = yaml.safe_load((Path(__file__).resolve().parents[2] / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    assert {u["package-ecosystem"] for u in cfg["updates"]} == {"pip", "docker", "github-actions"}
    docker = next(u for u in cfg["updates"] if u["package-ecosystem"] == "docker")
    assert set(docker["directories"]) == {"/services/poller", "/spark", "/services/api_v2_agent"}


def test_ecr_keeps_three_images_per_repository():
    repos = [r for r in load("transit-ecr.yaml")["Resources"].values() if r["Type"] == "AWS::ECR::Repository"]
    assert len(repos) == 4
    for r in repos:
        rule = json.loads(r["Properties"]["LifecyclePolicy"]["LifecyclePolicyText"])["rules"][0]
        assert rule["selection"]["countType"] == "imageCountMoreThan" and rule["selection"]["countNumber"] == 3


def test_ec2_deploy_prunes_unused_images():
    import yaml
    from pathlib import Path
    wf = yaml.safe_load((Path(__file__).resolve().parents[2] / ".github" / "workflows" / "deploy-images.yml").read_text(encoding="utf-8"))
    script = " ".join(step.get("run", "") for step in wf["jobs"]["update-server"]["steps"])
    assert script.index("docker compose up -d") < script.index("docker image prune -af")


def test_dependabot_only_patches_python_and_images():
    import yaml
    from pathlib import Path
    cfg = yaml.safe_load((Path(__file__).resolve().parents[2] / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    for u in cfg["updates"]:
        if u["package-ecosystem"] in ("pip", "docker"):
            assert set(u["ignore"][0]["update-types"]) == {"version-update:semver-major", "version-update:semver-minor"}


def test_the_route_needs_an_api_key_but_the_preflight_does_not():
    get, options = R["ReliabilityMethod"]["Properties"], R["ReliabilityPreflight"]["Properties"]
    assert get["HttpMethod"] == "GET" and get["ApiKeyRequired"] is True
    assert options["HttpMethod"] == "OPTIONS" and not options.get("ApiKeyRequired")
    assert options["Integration"]["Type"] == "MOCK"  # answered by the gateway: no Lambda, no cost
    headers = options["Integration"]["IntegrationResponses"][0]["ResponseParameters"]
    assert headers["method.response.header.Access-Control-Allow-Headers"] == "'x-api-key,content-type'"


def test_gateway_errors_carry_cors_headers():
    for name, kind in (("Cors4xx", "DEFAULT_4XX"), ("Cors5xx", "DEFAULT_5XX")):
        props = R[name]["Properties"]
        assert props["ResponseType"] == kind
        assert props["ResponseParameters"]["gatewayresponse.header.Access-Control-Allow-Origin"] == "'*'"


def test_usage_plan_limits_the_key():
    plan = R["UsagePlan"]["Properties"]
    assert plan["Throttle"] == {"RateLimit": 10, "BurstLimit": 20}
    assert plan["Quota"] == {"Limit": 20000, "Period": "DAY"}
    assert plan["ApiStages"] == [{"ApiId": {"Ref": "Api"}, "Stage": {"Ref": "StageName"}}]
    link = R["UsagePlanKey"]["Properties"]
    assert link["KeyId"] == {"Ref": "ApiKey"} and link["UsagePlanId"] == {"Ref": "UsagePlan"}
    assert "Value" not in R["ApiKey"]["Properties"]  # generated by API Gateway, never in the repo


def test_a_new_deployment_carries_the_method_changes_to_the_stage():
    deployment = R["DeploymentEndpoints"]
    assert set(deployment["DependsOn"]) >= set(of_type(API, "AWS::ApiGateway::Method"))
    stage = R["Stage"]["Properties"]
    assert stage["DeploymentId"] == stage["CanarySetting"]["DeploymentId"] == {"Ref": "DeploymentEndpoints"}
    assert "Deployment" not in R and "DeploymentApiKey" not in R  # an old deployment would keep the old methods


def test_both_functions_may_read_every_table_the_api_serves():
    lambdas = load("transit-lambdas.yaml")["Resources"]
    tables = {"RouteSummary", "Anomalies", "Alerts", "LiveState", "Baselines", "SegmentDelays", "Crowding",
              "PredictionAccuracy"}
    for v in ("V1", "V2"):
        statement = lambdas[f"{v}Role"]["Properties"]["Policies"][0]["PolicyDocument"]["Statement"][0]
        assert statement["Action"] == ["dynamodb:GetItem", "dynamodb:Query"]
        assert {r["Fn::Sub"].rsplit("}", 1)[1] for r in statement["Resource"]} == tables
        env = lambdas[f"{v}Function"]["Properties"]["Environment"]["Variables"]
        assert {k for k in env if k.startswith("TABLE_")} == {f"TABLE_{t.upper()}" for t in tables | {"RequestLog"}}


def test_v2_concurrency_is_capped():
    lambdas = load("transit-lambdas.yaml")["Resources"]
    assert lambdas["V2Function"]["Properties"]["ReservedConcurrentExecutions"] == 20
    assert "ReservedConcurrentExecutions" not in lambdas["V1Function"]["Properties"]


def test_load_test_sends_the_key():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[2] / "loadtest" / "locustfile.py").read_text(encoding="utf-8")
    assert 'os.environ["API_KEY"]' in source and 'headers["x-api-key"] = API_KEY' in source

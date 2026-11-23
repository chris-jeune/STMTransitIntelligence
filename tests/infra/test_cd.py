"""Continuous deployment of the API: the Lambda stack, the deploy role and the workflow. The security
properties matter most: GitHub's keys reach IAM only through the reviewed templates, and a deploy never
moves canary traffic."""

import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import canary  # noqa: E402
from cfn import load  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
LAMBDAS = load("transit-lambdas.yaml")
CD = load("transit-cd.yaml")
API = load("transit-api.yaml")
WORKFLOW = yaml.safe_load((ROOT / ".github" / "workflows" / "deploy-api.yml").read_text(encoding="utf-8"))


def fn(name):
    return LAMBDAS["Resources"][name]["Properties"]


def statements(policy_doc):
    return policy_doc["Statement"]


def test_function_names_agree_everywhere():
    assert fn("V1Function")["FunctionName"] == canary.V1 == API["Parameters"]["V1FunctionName"]["Default"]
    assert fn("V2Function")["FunctionName"] == canary.V2 == API["Parameters"]["V2FunctionName"]["Default"]


def test_versions_are_tagged_and_separate():
    for name, version in (("V1Function", "v1"), ("V2Function", "v2")):
        assert {"Key": "version", "Value": version} in fn(name)["Tags"]
    assert fn("V1Function")["Role"] != fn("V2Function")["Role"]
    assert fn("V2Function")["Timeout"] <= 29  # API Gateway's integration limit
    assert fn("V1Function")["Runtime"] == "python3.12" and fn("V1Function")["Handler"] == "v1_main.handler"


def test_functions_read_the_prefixed_tables_and_only_write_request_log():
    for role in ("V1Role", "V2Role"):
        stmts = statements(LAMBDAS["Resources"][role]["Properties"]["Policies"][0]["PolicyDocument"])
        actions = {a for s in stmts for a in ([s["Action"]] if isinstance(s["Action"], str) else s["Action"])}
        assert actions == {"dynamodb:GetItem", "dynamodb:Query", "dynamodb:PutItem", "logs:CreateLogStream",
                           "logs:PutLogEvents"}
        put = next(s for s in stmts if s["Action"] == "dynamodb:PutItem")
        assert put["Resource"]["Fn::Sub"].endswith("table/${TablePrefix}RequestLog")
    for name in ("V1Function", "V2Function"):
        env = fn(name)["Environment"]["Variables"]
        assert env["MOCK_MODE"] == "false" and env["TABLE_REQUESTLOG"] == {"Fn::Sub": "${TablePrefix}RequestLog"}
    assert fn("V2Function")["Environment"]["Variables"]["FAULT_INJECT"] == {"Ref": "FaultInject"}
    assert LAMBDAS["Parameters"]["FaultInject"]["Default"] == "false"


def test_github_keys_reach_iam_only_through_the_deploy_role():
    policy = CD["Resources"]["GithubDeployPolicy"]
    assert policy["Type"] == "AWS::IAM::ManagedPolicy"  # inline user policies share a 2,048-byte limit
    stmts = statements(policy["Properties"]["PolicyDocument"])
    iam = [s for s in stmts if any(str(a).startswith("iam:") for a in ([s["Action"]] if isinstance(s["Action"], str) else s["Action"]))]
    assert len(iam) == 1 and iam[0]["Action"] == "iam:PassRole"
    assert iam[0]["Resource"] == {"Fn::GetAtt": ["CfnDeployRole", "Arn"]}
    assert iam[0]["Condition"] == {"StringEquals": {"iam:PassedToService": "cloudformation.amazonaws.com"}}
    stacks = next(s for s in stmts if s["Sid"] == "ApiStacks")["Resource"]
    assert sorted(re.search(r"stack/([^/]+)/", r["Fn::Sub"]).group(1) for r in stacks) == ["transit-api", "transit-lambdas"]


def test_deploy_role_manages_only_transit_api_roles_and_functions():
    stmts = {s["Sid"]: s for s in statements(CD["Resources"]["CfnDeployRole"]["Properties"]["Policies"][0]["PolicyDocument"])}
    assert stmts["FunctionRoles"]["Resource"]["Fn::Sub"].endswith(":role/transit-api-*")
    assert stmts["Functions"]["Resource"]["Fn::Sub"].endswith(":function:transit-api-*")
    assert stmts["PassFunctionRolesToLambda"]["Condition"] == {"StringEquals": {"iam:PassedToService": "lambda.amazonaws.com"}}
    assert "iam:AttachRolePolicy" not in stmts["FunctionRoles"]["Action"]  # inline policies only, no managed admin


def test_workflow_deploys_through_the_role_after_tests_and_never_moves_traffic():
    jobs = WORKFLOW["jobs"]
    assert jobs["build-v1"]["needs"] == "test" and jobs["build-v2"]["needs"] == "test"
    assert jobs["deploy"]["needs"] == ["build-v1", "build-v2"]
    deploy_runs = " ".join(step.get("run", "") for step in jobs["deploy"]["steps"])
    assert deploy_runs.count("aws cloudformation deploy") == 2 and deploy_runs.count('--role-arn "$ROLE"') == 2
    assert "CanaryPercent" not in deploy_runs and "canary.py smoke" in deploy_runs
    assert WORKFLOW[True]["push"]["branches"] == ["main"]  # YAML reads the key `on` as True


def test_v1_zip_uses_linux_wheels_of_its_own_dependencies():
    build = " ".join(step.get("run", "") for step in WORKFLOW["jobs"]["build-v1"]["steps"])
    assert "--platform manylinux2014_x86_64" in build and "--only-binary=:all:" in build
    assert "-r services/api_v1/requirements.txt" in build and "requirements-dev" not in build


def test_v1_runtime_pins_match_the_dev_requirements():
    def pins(path):
        return {line.split("==")[0]: line.split("==")[1] for line in
                (raw.split("#")[0].strip() for raw in (ROOT / path).read_text(encoding="utf-8").splitlines())
                if "==" in line}
    runtime, dev = pins("services/api_v1/requirements.txt"), pins("requirements-dev.txt")
    assert runtime and all(dev.get(name) == version for name, version in runtime.items())


def test_v2_build_gets_the_model_from_s3_or_the_current_image():
    steps = WORKFLOW["jobs"]["build-v2"]["steps"]
    get = next(s for s in steps if s.get("id") == "model")["run"]
    assert "aws s3 cp" in get and "docker create" in get and "/var/task/model.gguf" in get
    ecr = next(i for i, s in enumerate(steps) if s.get("id") == "ecr")
    assert ecr < next(i for i, s in enumerate(steps) if s.get("id") == "model")  # logged in before pulling


def test_v2_eval_runs_the_pr_agent_in_a_lambda_sized_container():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "v2-eval.yml").read_text(encoding="utf-8"))
    run = " ".join(s.get("run", "") for s in wf["jobs"]["eval"]["steps"])
    assert "--cpus 1.7" in run and "--memory 3008m" in run and "MOCK_MODE=true" in run
    assert "docker cp" in run and "/var/task/model.gguf" in run  # model from the deployed image
    build = next(s for s in wf["jobs"]["eval"]["steps"] if str(s.get("uses", "")).startswith("docker/build-push-action"))
    assert build["with"]["push"] is False and build["with"]["tags"] == "transit-api-v2:pr"  # the PR's own image
    assert "services/api_v2_agent/**" in wf[True]["pull_request"]["paths"]


def test_a_new_v2_image_is_tested_before_it_is_pushed():
    steps = WORKFLOW["jobs"]["build-v2"]["steps"]
    build = next(i for i, st in enumerate(steps) if str(st.get("uses", "")).startswith("docker/build-push-action"))
    assert steps[build]["with"]["push"] is False and steps[build]["with"]["load"] is True
    test = next(i for i, st in enumerate(steps) if "v2_eval.py" in st.get("run", ""))
    push = next(i for i, st in enumerate(steps) if st.get("id") == "push")
    assert build < test < push and "docker push" in steps[push]["run"]
    assert 'transit-api-v2:latest"' in steps[push]["run"]  # the model's only home stays current
    assert "--cpus 1.7" in steps[test]["run"] and "--memory 3008m" in steps[test]["run"]


def test_llama_cpp_is_built_for_any_lambda_cpu():
    dockerfile = (ROOT / "services" / "api_v2_agent" / "Dockerfile").read_text(encoding="utf-8")
    cmake = next(line for line in dockerfile.splitlines() if line.startswith("ENV CMAKE_ARGS="))
    assert "-DGGML_NATIVE=OFF" in cmake and "-DGGML_AVX2=ON" in cmake

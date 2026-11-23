"""compose.yaml (local / manual EC2) and the compose file the EC2 template writes (transit-streaming.yaml) must
run the same pipeline. Drift between them is how the October 2026 S3 stream (~$25/day) could come back."""

import re
import textwrap
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def _embedded_compose() -> dict:
    text = (ROOT / "infra" / "aws" / "cloudformation" / "transit-streaming.yaml").read_text(encoding="utf-8")
    block = text.split("<<'COMPOSE'\n", 1)[1].split("\n          COMPOSE", 1)[0]
    return yaml.safe_load(textwrap.dedent(block))


REPO = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))["services"]
EC2 = _embedded_compose()["services"]


def _norm(cmd: list[str]) -> list[str]:
    """Bucket names differ (fixed name vs ${DataBucketName}); everything else must match."""
    return [re.sub(r"stm-transit-\d+|\$\{DataBucketName\}", "<bucket>", str(c)) for c in cmd]


def test_same_services():
    assert set(REPO) == set(EC2) == {"poller", "spark-streaming", "batch-schedule", "spark-batch", "static-gtfs"}


@pytest.mark.parametrize("name", ["spark-streaming", "batch-schedule", "spark-batch", "static-gtfs"])
def test_same_commands(name):
    assert _norm(REPO[name]["command"]) == _norm(EC2[name]["command"])


@pytest.mark.parametrize("services", [REPO, EC2], ids=["compose.yaml", "transit-streaming.yaml"])
def test_stream_reads_the_poller_local_copy_never_s3(services):
    env, cmd = services["poller"]["environment"], services["spark-streaming"]["command"]
    assert env["SINK"] == "both"
    raw, checkpoint = cmd[cmd.index("--raw") + 1], cmd[cmd.index("--checkpoint") + 1]
    assert raw == env["LOCAL_DIR"] and not raw.startswith("s3")
    assert not checkpoint.startswith("s3") and checkpoint.startswith("/opt/stm/")


@pytest.mark.parametrize("services", [REPO, EC2], ids=["compose.yaml", "transit-streaming.yaml"])
def test_state_lives_on_the_shared_volume(services):
    for name in ("poller", "spark-streaming", "batch-schedule"):
        assert "/opt/stm:/opt/stm" in services[name]["volumes"], name
        assert services[name]["restart"] == "unless-stopped"
    cmd = services["batch-schedule"]["command"]
    assert cmd[cmd.index("--state") + 1].startswith("/opt/stm/")
    assert services["poller"]["environment"]["STATE_PATH"].startswith("/opt/stm/")


def test_one_off_jobs_only_run_on_demand():
    for services in (REPO, EC2):
        assert services["spark-batch"]["profiles"] == ["jobs"] and services["static-gtfs"]["profiles"] == ["jobs"]

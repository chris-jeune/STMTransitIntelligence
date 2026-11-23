"""v1 and v2 run on mock data here: MOCK_MODE (transit_core shim) and AGENT_MOCK (v2) are read at import,
so they are set before either app is imported. FAULT_INJECT is read per request (tests set it)."""

import os
import sys
from pathlib import Path

os.environ["MOCK_MODE"] = "true"
os.environ["AGENT_MOCK"] = "true"
os.environ.pop("FAULT_INJECT", None)
ROOT = str(Path(__file__).resolve().parents[2])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(scope="session")
def v1():
    from services.api_v1.v1_main import app
    return TestClient(app)


@pytest.fixture(scope="session")
def v2():
    from services.api_v2_agent.v2_main import app
    return TestClient(app)

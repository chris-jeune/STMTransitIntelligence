#!/usr/bin/env python3
"""
Contract-drift guard and OpenAPI artifact generator.

What it does:
  1. Imports both FastAPI apps (v1 and v2).
  2. Extracts each app's OpenAPI spec via fastapi.openapi.utils.get_openapi().
  3. Asserts that every response schema and every endpoint's 200 response
     (contracts/endpoints.py) are byte-identical between v1 and v2.
  4. Writes the generated spec to contracts/openapi.yaml.

If the assertion fails, the script exits 1 — do NOT deploy.

Usage (from repo root):
    python scripts/generate_openapi.py

Requires pyyaml (in requirements-dev.txt).
"""

import json
import sys
from pathlib import Path

# Make repo root importable so `services`, `libs`, `contracts` resolve.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.openapi.utils import get_openapi

from services.api_v1.v1_main import app as v1_app
from services.api_v2_agent.v2_main import app as v2_app


from contracts.endpoints import ENDPOINTS

RELIABILITY_PATH = "/routes/{route_id}/reliability"
PATHS = tuple(e.path for e in ENDPOINTS.values())
SHARED_SCHEMAS = ("ReliabilityResponse", "AlertSummary", "AnomalySummary", "LiveResponse", "LiveVehicle",
                  "StopReliabilityResponse", "StopBaseline", "SegmentDelaysResponse", "SegmentSummary",
                  "CrowdingResponse", "CrowdingCell", "PredictionAccuracyResponse", "PredictionHorizon")


def build_spec(app) -> dict:
    from contracts.publish import extend  # the server URL and API-key scheme the apps also serve
    return extend(get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
    ))


def _fail(msg: str) -> None:
    print(f"FAIL: {msg}", file=sys.stderr)
    sys.exit(1)


def _diff(label: str, a, b) -> None:
    """Print a readable diff and exit."""
    print(f"\n--- {label} DRIFT DETECTED ---", file=sys.stderr)
    print("--- v1 ---", file=sys.stderr)
    print(json.dumps(a, indent=2, sort_keys=True), file=sys.stderr)
    print("--- v2 ---", file=sys.stderr)
    print(json.dumps(b, indent=2, sort_keys=True), file=sys.stderr)
    sys.exit(1)


def check_info(v1_spec: dict, v2_spec: dict) -> None:
    if v1_spec["info"] != v2_spec["info"]:
        _diff("info block", v1_spec["info"], v2_spec["info"])
    print(f"PASS: info block identical — {v1_spec['info']['title']} {v1_spec['info']['version']}")


def check_components(v1_spec: dict, v2_spec: dict) -> None:
    v1_schemas = v1_spec.get("components", {}).get("schemas", {})
    v2_schemas = v2_spec.get("components", {}).get("schemas", {})

    for name in SHARED_SCHEMAS:
        if name not in v1_schemas:
            _fail(f"v1 spec missing schema: {name}")
        if name not in v2_schemas:
            _fail(f"v2 spec missing schema: {name}")
        if v1_schemas[name] != v2_schemas[name]:
            _diff(f"schema {name}", v1_schemas[name], v2_schemas[name])
    print(f"PASS: {len(SHARED_SCHEMAS)} shared schemas identical across versions")


def check_path_response(v1_spec: dict, v2_spec: dict) -> None:
    for path in PATHS:
        try:
            v1_resp = v1_spec["paths"][path]["get"]["responses"]["200"]
            v2_resp = v2_spec["paths"][path]["get"]["responses"]["200"]
        except KeyError as e:
            _fail(f"missing path or 200 response: {e}")

        if v1_resp != v2_resp:
            _diff(f"200 response of {path}", v1_resp, v2_resp)
    print(f"PASS: 200 response schema identical for {len(PATHS)} endpoints")


def check_operation_warnings(v1_spec: dict, v2_spec: dict) -> None:
    """
    Non-fatal: warn about differences in operation metadata that don't
    affect the response contract. The `fault_inject` query param on v2
    is expected to differ.
    """
    v1_op = v1_spec["paths"][RELIABILITY_PATH]["get"]
    v2_op = v2_spec["paths"][RELIABILITY_PATH]["get"]

    v1_params = v1_op.get("parameters", [])
    v2_params = v2_op.get("parameters", [])
    if v1_params != v2_params:
        v1_names = [p.get("name") for p in v1_params]
        v2_names = [p.get("name") for p in v2_params]
        print(
            f"WARN: operation parameters differ between v1 and v2 "
            f"(v1: {v1_names}, v2: {v2_names}).\n"
            f"      The `fault_inject` param on v2 is intentional, but it IS "
            f"visible in the OpenAPI spec — a savvy client could use this to "
            f"distinguish the versions. Documented for the team lead."
        )


def check_error_envelope(v1_spec: dict, v2_spec: dict) -> None:
    """Both versions must advertise the same error response shape."""
    for spec, label in ((v1_spec, "v1"), (v2_spec, "v2")):
        for path in PATHS:
            responses = spec["paths"][path]["get"]["responses"]
            for code in ("404", "500"):
                if code not in responses:
                    _fail(f"{label} {path} missing {code} response")
    print("PASS: 404 and 500 error envelopes present on both versions")


def write_yaml(spec: dict, path: Path) -> None:
    try:
        import yaml
    except ImportError:
        _fail("pyyaml not installed. Run: pip install pyyaml")
    with path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(
            spec,
            f,
            sort_keys=False,
            default_flow_style=False,
            allow_unicode=True,
        )


def main() -> None:
    print(f"Repo root: {ROOT}")
    print(f"v1: {v1_app.title} v{v1_app.version}")
    print(f"v2: {v2_app.title} v{v2_app.version}")
    print()

    v1_spec = build_spec(v1_app)
    v2_spec = build_spec(v2_app)

    check_info(v1_spec, v2_spec)
    check_components(v1_spec, v2_spec)
    check_path_response(v1_spec, v2_spec)
    check_error_envelope(v1_spec, v2_spec)
    check_operation_warnings(v1_spec, v2_spec)

    output = ROOT / "contracts" / "openapi.yaml"
    write_yaml(v1_spec, output)

    schemas = sorted(v1_spec.get("components", {}).get("schemas", {}).keys())
    paths = sorted(v1_spec.get("paths", {}).keys())

    print()
    print("=" * 60)
    print(f"Wrote {output}")
    print(f"  Paths in spec  : {paths}")
    print(f"  Schemas        : {schemas}")
    print("=" * 60)
    print("Contract verified. Safe to deploy.")


if __name__ == "__main__":
    main()
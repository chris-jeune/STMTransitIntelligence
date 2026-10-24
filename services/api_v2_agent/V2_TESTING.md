# v2 — Test Guide

Test procedures for the v2 AI agent microservice. Self-contained: a
tester with a fresh clone can run every check below without asking
anyone for help.

**Service:** `services/api_v2_agent/v2_main.py`
**Agent loop:** `services/api_v2_agent/agent.py`
**Contract:** `contracts/schemas.py` (`ReliabilityResponse`) — **same as v1**
**Default mode:** `MOCK_MODE=true` (fake DynamoDB data) + `AGENT_MOCK=false` (real LLM)

---

## 0. Prerequisites

- Python 3.11+ (3.14 works if pydantic >= 2.13)
- The repo cloned locally
- A virtual environment at the repo root
- **For the real-LLM tests (2.8 only):** an OpenRouter API key

### Create and activate a venv (one-time)

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell refuses to run the activation script:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

You'll know it worked when your prompt starts with `(.venv)`.

### Install dependencies

```powershell
pip install -r requirements-dev.txt
```

`requirements-dev.txt` must include `openai>=1.50.0` — v2 needs it. If
import fails later with `ModuleNotFoundError: No module named 'openai'`,
install manually:

```powershell
pip install "openai>=1.50.0"
```

### Understand the three flags

v2 has **three independent** environment switches, which is the biggest
gotcha:

| Flag | Controls | Default | For local testing |
|---|---|---|---|
| `MOCK_MODE` | DynamoDB layer (fake data vs real tables) | `true` | keep `true` |
| `AGENT_MOCK` | LLM layer (canned explanation vs live LLM) | `false` | set `true` |
| `FAULT_INJECT` | Forces 500 on every request (canary demo) | `false` | leave `false` except for Test 2.6 |

- `MOCK_MODE=true, AGENT_MOCK=true, FAULT_INJECT=false` — fully offline. No AWS, no LLM key. **Start here.**
- `MOCK_MODE=true, AGENT_MOCK=false` — mock data but real LLM. Needs `LLM_API_KEY`.
- `MOCK_MODE=false, AGENT_MOCK=false` — production. Needs AWS + LLM key.
- `FAULT_INJECT=true` — every request returns 500, regardless of other flags.

Tests 2.1–2.7 use **mock data + mock agent** (no key). Test 2.8 exercises
the real LLM path.

### Confirm imports work

From the repo root:

```powershell
python -c "from services.api_v2_agent.agent import run_agent, AGENT_MOCK; print('AGENT_MOCK =', AGENT_MOCK)"
```

Expected: `AGENT_MOCK = False`

---

## 1. Start the dev server (mock agent — no key needed)

In one terminal, from the repo root, **leave this running**:

```powershell
$env:AGENT_MOCK="true"
python -m uvicorn services.api_v2_agent.v2_main:app --port 8001 --reload
```

Expected boot output:

```
INFO:     Uvicorn running on http://127.0.0.1:8001 (Press CTRL+C to quit)
INFO:     Started reloader process [...] using WatchFiles
⚠️  transit_core is in MOCK_MODE — returning fake data. ...
INFO:     Application startup complete.
```

Open a **second terminal tab** for the tests below.

**Windows note:** use `curl.exe` (with the `.exe`) in PowerShell. Plain
`curl` is an alias for `Invoke-WebRequest` and produces different output.
On macOS/Linux, plain `curl` is fine.

**Reading JSON:** pipe to `python -m json.tool` to pretty-print.

**Optional — run v1 alongside for comparison:** in a third tab:

```powershell
python -m uvicorn services.api_v1.v1_main:app --port 8000 --reload
```

Then you can diff v1 (port 8000) vs v2 (port 8001) responses directly
(see Test 2.7).

---

## 2. Test cases

Run from the repo root, in any order, once the server is up. Each case
lists: the command, expected status code, and what to look for.

### Test 2.1 — Known route returns full payload (200)

**Command:**
```powershell
curl.exe -s http://localhost:8001/routes/42/reliability | python -m json.tool
```

**Expected status:** 200

**Expected body — check every field:**

| Field | Expected value |
|---|---|
| `route_id` | `"42"` |
| `reliability_score` | `0.87` |
| `on_time_pct_7d` | `91.2` |
| `cancel_rate_7d` | `0.03` |
| `trend` | `"improving"` |
| `computed_at` | `"2026-10-17T12:00:00Z"` |
| `active_alerts` | list with **exactly 1** item |
| `recent_anomalies` | list with **exactly 2** items |
| `explanation` | **Different wording than v1** — mock agent produces *"Route 42 shows a reliability trend that is improving. See the attached metrics for specific figures."* |

**Contract rule:** every numeric field must be **identical to v1's
response** for the same route (both come from `route_reliability` via
`mock_data.py`). Only `explanation` differs.

### Test 2.2 — Unknown route returns 404

**Status check:**
```powershell
curl.exe -s -o NUL -w "%{http_code}`n" http://localhost:8001/routes/999/reliability
```

**Expected status:** `404`

**Body check:**
```powershell
curl.exe -s http://localhost:8001/routes/999/reliability
```

**Expected body:** `{"detail":"No RouteSummary for route_id=999"}`

Body must be the `ErrorResponse` envelope — a single `detail` string.

### Test 2.3 — Worsening-trend route (empty alerts)

**Command:**
```powershell
curl.exe -s http://localhost:8001/routes/51/reliability | python -m json.tool
```

**Expected status:** 200

**What to check:**
- `trend` = `"worsening"`
- `on_time_pct_7d` = `71.4`
- `active_alerts` is an **empty list** `[]`
- `recent_anomalies` has **exactly 1** item

Tests the empty-list branches. With `AGENT_MOCK=true`, the explanation
is still the canned mock text (not influenced by route data) — that's
expected. With a real LLM (Test 2.8), the explanation would mention the
worsening trend qualitatively.

### Test 2.4 — Contract fields present in OpenAPI

**Command:**
```powershell
curl.exe -s http://localhost:8001/openapi.json | python -c "import json,sys; print(sorted(json.load(sys.stdin)['components']['schemas']['ReliabilityResponse']['required']))"
```

**Expected output:**

```
['active_alerts', 'cancel_rate_7d', 'computed_at', 'explanation', 'on_time_pct_7d', 'recent_anomalies', 'reliability_score', 'route_id', 'trend']
```

**Identical to v1's list.** If any field is missing or a new one
appeared, the contract has drifted — file a bug.

### Test 2.5 — Version identity for canary demo

**Command:**
```powershell
curl.exe -s http://localhost:8001/_whoami
```

**Expected output:**
```json
{"version":"v2","mock_mode":true,"agent_mock":true,"fault_inject":false}
```

**Purpose:** `_whoami` is intentionally **not part of the contract**
(excluded via `include_in_schema=False`). It exists only so the canary
demo can prove which version served a request. A real client should
never hit this endpoint.

`agent_mock` tells you whether explanations are canned or LLM-written;
`fault_inject` tells you whether the failure switch is currently active.
Both are useful during the canary demo.

### Test 2.6 — Fault injection returns 500 (env var only)

Fault injection is now controlled **exclusively** by the `FAULT_INJECT`
env var — there is no query parameter. This keeps v1 and v2's OpenAPI
specs byte-identical.

**Setup — stop the current server (Ctrl+C), then restart with the flag:**

```powershell
$env:AGENT_MOCK="true"; $env:FAULT_INJECT="true"
python -m uvicorn services.api_v2_agent.v2_main:app --port 8001
```

(Note: drop `--reload` for this test — you want the env var frozen at
startup.)

**Status check:**
```powershell
curl.exe -s -o NUL -w "%{http_code}`n" http://localhost:8001/routes/42/reliability
```

**Expected status:** `500`

**Body check:**
```powershell
curl.exe -s http://localhost:8001/routes/42/reliability
```

**Expected body:** `{"detail":"Simulated v2 failure (canary demo)"}`

**Confirm `_whoami` reflects the state:**

```powershell
curl.exe -s http://localhost:8001/_whoami
```

Expected: `{"version":"v2","mock_mode":true,"agent_mock":true,"fault_inject":true}`

**Cleanup — stop the server, then restart normally:**

```powershell
# Ctrl+C to stop
Remove-Item Env:FAULT_INJECT
$env:AGENT_MOCK="true"
python -m uvicorn services.api_v2_agent.v2_main:app --port 8001 --reload
```

`curl.exe -s -o NUL -w "%{http_code}`n" http://localhost:8001/routes/42/reliability`
should now return `200` again.

**This is the canary demo switch.** In production, flipping
`FAULT_INJECT=true` on the Lambda (via `aws lambda update-function-configuration`
or the AWS console) triggers the same behavior across every request,
letting you demo a fleet-wide failure and roll back at the API Gateway
level without editing code.

### Test 2.7 — Contract parity: v1 and v2 return identical schemas

This is the **most important test** in the guide. It proves the whole
point of the assignment — a client cannot tell v1 from v2 by response
shape.

**Setup:** both servers running:
- v1 on port 8000
- v2 on port 8001 (with `AGENT_MOCK=true`, `FAULT_INJECT` unset)

**Command — diff the JSON key sets for `/routes/42/reliability`:**

```powershell
python -c "
import json, urllib.request
v1 = json.load(urllib.request.urlopen('http://localhost:8000/routes/42/reliability'))
v2 = json.load(urllib.request.urlopen('http://localhost:8001/routes/42/reliability'))
assert set(v1.keys()) == set(v2.keys()), f'field mismatch: {set(v1.keys()) ^ set(v2.keys())}'
print('PASS: identical field sets:', sorted(v1.keys()))
for k in v1:
    if k == 'explanation':
        print(f'  explanation differs (expected): v1={v1[k][:40]!r}... v2={v2[k][:40]!r}...')
    else:
        assert v1[k] == v2[k], f'numeric field {k} differs: v1={v1[k]} v2={v2[k]}'
print('PASS: all non-explanation fields byte-identical')
"
```

**Expected output:**

```
PASS: identical field sets: ['active_alerts', 'cancel_rate_7d', 'computed_at', 'explanation', 'on_time_pct_7d', 'recent_anomalies', 'reliability_score', 'route_id', 'trend']
  explanation differs (expected): v1='Route 42 is 91.2% on time over the l'... v2='Route 42 shows a reliability trend th'...
PASS: all non-explanation fields byte-identical
```

**Also verify the OpenAPI specs are byte-identical** (this is the fix
from removing `fault_inject`):

```powershell
python -c "
import json, urllib.request
v1 = json.load(urllib.request.urlopen('http://localhost:8000/openapi.json'))
v2 = json.load(urllib.request.urlopen('http://localhost:8001/openapi.json'))
s1, s2 = set(v1['components']['schemas']), set(v2['components']['schemas'])
assert s1 == s2, f'schema set differs: v1={s1} v2={s2}'
print('PASS: schema sets identical:', sorted(s1))
for name in s1:
    assert v1['components']['schemas'][name] == v2['components']['schemas'][name], f'schema {name} differs'
print('PASS: all schemas byte-identical between v1 and v2')
"
```

**Expected output:**

```
PASS: schema sets identical: ['AlertSummary', 'AnomalySummary', 'ErrorResponse', 'HTTPValidationError', 'ReliabilityResponse']
PASS: all schemas byte-identical between v1 and v2
```

**If either test fails**, the contract is broken. Do **not** proceed
with deployment.

### Test 2.8 — Real LLM path (optional, requires API key)

Only run this if you have `LLM_API_KEY`. This exercises the actual
tool-calling loop end-to-end.

**Setup:** stop the mock server, restart with the real agent:

```powershell
$env:AGENT_MOCK="false"
$env:LLM_API_KEY="sk-or-v1-..."
python -m uvicorn services.api_v2_agent.v2_main:app --port 8001 --reload
```

**Command:**
```powershell
curl.exe -s http://localhost:8001/routes/42/reliability | python -m json.tool
```

**What to verify:**

1. **All numeric fields match the mock run exactly** — `reliability_score: 0.87`, `on_time_pct_7d: 91.2`, etc. If they differ, the LLM hallucinated values into the response — a contract violation, file a bug.

2. **`explanation` is LLM-written prose, not the canned mock text.** It should be 1–3 sentences, qualitative, and **must not contain numeric figures** (the system prompt forbids it).

3. **Server log contains a telemetry line.** Look in the uvicorn terminal for:

   ```json
   {"event": "llm_agent_complete", "route_id": "42", "llm_calls": 2, "tokens_in": 1234, "tokens_out": 89, "cost_usd": 0.000151, "model": "mistralai/mistral-small-3.2-24b-instruct"}
   ```

   `llm_calls` should be **2 or more** (at least one to request a tool, one to produce the final answer). `cost_usd` should be > 0. This confirms the real loop ran.

4. **Telemetry is NOT in the response.** The JSON body from `curl` must not contain `llm_calls`, `tokens_in`, `tokens_out`, or `cost_usd`. Those go to CloudWatch only, so a client can't distinguish v1 from v2 by response content.

**If `llm_calls` is 0 in the log**, `AGENT_MOCK` is still `true`. Check `$env:AGENT_MOCK`.

**If the request hangs or times out**, your `AGENT_MAX_STEPS` may be too high. Default is 4. Lower it:

```powershell
$env:AGENT_MAX_STEPS="3"
```

**Cleanup after the test:**

```powershell
Remove-Item Env:AGENT_MOCK
Remove-Item Env:LLM_API_KEY
Remove-Item Env:AGENT_MAX_STEPS -ErrorAction SilentlyContinue
```

---

## 3. Expected results — quick table

| Test | Check | Status | Pass criteria |
|---|---|---|---|
| 2.1 | `/routes/42/reliability` | 200 | all 9 fields, 1 alert, 2 anomalies |
| 2.2 | `/routes/999/reliability` | 404 | `{"detail": "..."}` envelope |
| 2.3 | `/routes/51/reliability` | 200 | trend `worsening`, `active_alerts == []` |
| 2.4 | `/openapi.json` | 200 | 9 required fields in schema (identical to v1) |
| 2.5 | `/_whoami` | 200 | `{"version":"v2",...}` |
| 2.6 | `FAULT_INJECT=true` restart | 500 | `{"detail":"Simulated v2 failure..."}` |
| 2.7 | v1 vs v2 diff | — | identical field sets, identical numerics, identical schemas, differing explanation |
| 2.8 | real LLM run | 200 | numerics match mock, explanation is prose, log has telemetry |

**Tests 2.1–2.7 must all pass for v2 to be considered deployable.**
Test 2.8 is a smoke test — if it fails, the code has a bug in the LLM
path, but everything else (contract, mock path, fault injection) still
works and can be deployed.

---

## 4. Troubleshooting

### `ModuleNotFoundError: No module named 'openai'`

```powershell
pip install "openai>=1.50.0"
```

`openai` is a v2-only dependency. If `requirements-dev.txt` doesn't
include it, add it (see the v2 setup instructions).

### `ModuleNotFoundError: No module named 'services.api_v2'`

Your folder is `api_v2_agent`, not `api_v2`. Use:

```powershell
python -m uvicorn services.api_v2_agent.v2_main:app --port 8001 --reload
```

Every command in this guide uses `api_v2_agent` — copy-paste as written.

### Server starts but `/routes/42` returns 404

Check the startup log for the ⚠️ `MOCK_MODE` warning line. If absent,
`MOCK_MODE` is `false` and the server is trying to reach real DynamoDB
(which has no data in a fresh setup). Unset any `$env:MOCK_MODE` you
may have set, and ensure `libs/transit_core/config.py` defaults to `"true"`.

### 500 on every request with `AGENT_MOCK=false` and no key set

You forgot to set `LLM_API_KEY`:

```powershell
$env:LLM_API_KEY="sk-or-v1-..."
```

Or switch back to mock mode:

```powershell
$env:AGENT_MOCK="true"
```

### 500 on every request and `_whoami` shows `"fault_inject": true`

You have `FAULT_INJECT=true` set in your environment. Unset it:

```powershell
Remove-Item Env:FAULT_INJECT
```

Then restart the server.

### `llm_calls: 0` in the log even though the explanation looks LLM-written

This can happen in one narrow case: `AGENT_MOCK=true` but the mock path
was somehow bypassed. Check `_whoami`:

```powershell
curl.exe -s http://localhost:8001/_whoami
```

If `"agent_mock": true`, you're in mock mode. If `false`, you're hitting
the real LLM. Either way the explanation differs from v1 — the
distinguisher is `llm_calls` in the log.

### Real LLM run hangs / times out after ~30 seconds

The uvicorn dev server doesn't time out, but Lambda + API Gateway will
(30s hard limit). Lower `AGENT_MAX_STEPS` to 3 and retry:

```powershell
$env:AGENT_MAX_STEPS="3"
```

### The `explanation` field contains numbers even with `AGENT_MOCK=false`

The system prompt forbids numbers, but LLMs occasionally slip. This is a
**soft** violation — the numbers in `reliability_score`, `on_time_pct_7d`,
etc. are still authoritative (they come from tool results), and the
explanation's numbers are just prose the client can ignore. If you want
to harden against it, add a post-processing regex in `v2_main.py` that
strips digits from `explanation`. Not required for the assignment, but
worth noting if a demo audience is picky.

### `--reload` says "no watchfiles module"

```powershell
pip install watchfiles
```

Or drop `--reload` and restart manually on code changes.

### `MOCK_MODE=true python ...` fails in PowerShell

PowerShell doesn't understand the Unix `VAR=value cmd` prefix. Use:

```powershell
python ...                          # default IS mock mode
$env:MOCK_MODE="true"; python ...   # explicit, sticks for session
Remove-Item Env:MOCK_MODE           # unset afterwards
```

Same for `AGENT_MOCK`, `LLM_API_KEY`, `FAULT_INJECT`.

---

## 5. What "passing" means for the assignment

Every check confirms a specific promise of the v2 spec:

- **2.1** — v2 populates every field from `tool_results`, with `explanation` as the only LLM-generated field.
- **2.2** — errors use the `ErrorResponse` envelope, not raw exception dumps or stack traces.
- **2.3** — the empty-list branches for `active_alerts` and `recent_anomalies` work.
- **2.4** — the Pydantic models make it into the generated OpenAPI spec, and are identical to v1's.
- **2.5** — `_whoami` proves version identity during the canary demo without leaking into the contract.
- **2.6** — the fault-injection switch (env var only) reliably produces 500, enabling the canary rollback demo without breaking the contract.
- **2.7** — **the core contract guarantee**: v1 and v2 responses are indistinguishable to a client, except for the `explanation` field's wording. Also verifies the OpenAPI schemas are byte-identical.
- **2.8** — the real LLM agent loop actually runs, produces a valid explanation, and logs telemetry without leaking it into the response.

When 2.1–2.7 pass, v2 is ready to be deployed alongside v1. Test 2.8
should pass too if you have a key, but a failure there is a "not yet
ready for production" signal, not a "not ready for the assignment"
signal — the mock path demonstrates the full architecture and contract.
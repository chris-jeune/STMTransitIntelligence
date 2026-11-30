# v1 — Test Guide

Test procedures for the v1 deterministic microservice. Self-contained:
a tester with a fresh clone can run every check below without asking
anyone for help.

**Service:** `services/api_v1/v1_main.py`
**Contract:** `contracts/schemas.py` (`ReliabilityResponse`)
**Default mode:** `MOCK_MODE=true` (fake data, no AWS calls)

---

## 0. Prerequisites

- Python 3.11+ (3.14 works if pydantic >= 2.13)
- The repo cloned locally
- A virtual environment at the repo root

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

If `pip install` fails on `pydantic-core` building from source,
check that `requirements-dev.txt` pins `pydantic>=2.13.0`.

If `uvicorn` is missing afterwards:

```powershell
pip install uvicorn==0.32.0
```

(Pure-Python uvicorn. Drops `--reload` but runs fine.)

### Confirm imports work

From the repo root:

```powershell
python -c "from services.api_v1.v1_main import app; print(app.title, '|', app.version)"
```

Expected:

```
⚠️  transit_core is in MOCK_MODE — returning fake data. ...
Transit Reliability Intelligence API | 0.3.0
```

The ⚠️ line is expected in mock mode. If absent, `MOCK_MODE` is off —
see Troubleshooting.

---

## 1. Start the dev server

From the repo root, **leave this running in one terminal**:

```powershell
python -m uvicorn services.api_v1.v1_main:app --port 8000 --reload
```

Expected boot output:

```
INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
INFO:     Started reloader process [...] using WatchFiles
⚠️  transit_core is in MOCK_MODE — returning fake data. ...
INFO:     Application startup complete.
```

Open a **second terminal tab** for the tests below.

**Windows note:** use `curl.exe` (with the `.exe`) in PowerShell. Plain
`curl` is an alias for `Invoke-WebRequest` and produces different output.
On macOS/Linux, plain `curl` is fine.

**Reading JSON:** pipe to `python -m json.tool` to pretty-print.

---

## 2. Test cases

Run from the repo root, in any order, once the server is up.

### Test 2.1 — Known route returns full payload (200)

**Command:**
```powershell
curl.exe -s http://localhost:8000/routes/42/reliability | python -m json.tool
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
| `active_alerts[0].cause` | `"CONSTRUCTION"` |
| `active_alerts[0].status` | `"active"` |
| `recent_anomalies` | list with **exactly 2** items |
| `recent_anomalies[0].z_score` | `3.8` |
| `recent_anomalies[1].z_score` | `2.9` |
| `explanation` | *"Route 42 is 91.2% on time over the last 7 days, with a reliability score of 0.87. The trend is improving. 2 recent anomalies detected. 1 active service alert."* |

**Contract rule:** the response must contain **all nine fields**. If
any field is missing, the contract is broken — file a bug.

### Test 2.2 — Unknown route returns 404

**Status check:**
```powershell
curl.exe -s -o NUL -w "%{http_code}`n" http://localhost:8000/routes/999/reliability
```

**Expected status:** `404`

**Body check:**
```powershell
curl.exe -s http://localhost:8000/routes/999/reliability
```

**Expected body:** `{"detail":"No RouteSummary for route_id=999"}`

Body must be the `ErrorResponse` envelope — a single `detail` string.

### Test 2.3 — Worsening-trend route (empty alerts)

**Command:**
```powershell
curl.exe -s http://localhost:8000/routes/51/reliability | python -m json.tool
```

**Expected status:** 200

**What to check:**
- `trend` = `"worsening"`
- `on_time_pct_7d` = `71.4`
- `active_alerts` is an **empty list** `[]`
- `recent_anomalies` has **exactly 1** item
- `explanation` ends with *"... The trend is getting worse. 1 recent anomaly detected."*
  (note singular "anomaly", no "active alert" clause)

Exercises the template's zero-alerts branch.

### Test 2.4 — Contract fields present in OpenAPI

**Command:**
```powershell
curl.exe -s http://localhost:8000/openapi.json | python -c "import json,sys; print(sorted(json.load(sys.stdin)['components']['schemas']['ReliabilityResponse']['required']))"
```

**Expected output:**

```
['active_alerts', 'cancel_rate_7d', 'computed_at', 'explanation', 'on_time_pct_7d', 'recent_anomalies', 'reliability_score', 'route_id', 'trend']
```

All nine fields must be listed.

### Test 2.5 — Version identity for canary demo

**Command:**
```powershell
curl.exe -s http://localhost:8000/_whoami
```

**Expected output:** `{"version":"v1","mock_mode":true}`

**Purpose:** this endpoint is intentionally **not part of the contract**
(excluded via `include_in_schema=False`). It exists only so the canary
demo can prove which version served a request. A real client should
never hit this endpoint.

### Test 2.6 — Auto-reload (optional)

**Command (with server running):** edit `libs/transit_core/mock_data.py`,
change route `42`'s `reliability_score` from `0.87` to `0.99`, save.

**Expected:** uvicorn watcher detects the change, reloads, and
`curl.exe -s http://localhost:8000/routes/42/reliability` returns
`0.99`. Revert afterwards.

Skip if you installed pure-Python uvicorn without `watchfiles` —
`--reload` won't be available.

---

## 3. Expected results — quick table

| Test | Check | Status | Pass criteria |
|---|---|---|---|
| 2.1 | `/routes/42/reliability` | 200 | all 9 fields, 1 alert, 2 anomalies |
| 2.2 | `/routes/999/reliability` | 404 | `{"detail": "..."}` envelope |
| 2.3 | `/routes/51/reliability` | 200 | trend `worsening`, `active_alerts == []` |
| 2.4 | `/openapi.json` | 200 | 9 required fields in schema |
| 2.5 | `/_whoami` | 200 | `{"version":"v1",...}` |
| 2.6 | edit mock → curl | 200 | new value visible after reload |

**All six pass = v1 is ready for integration with v2.**

---

## 4. Troubleshooting

### `ModuleNotFoundError: No module named 'uvicorn'`

```powershell
pip install uvicorn==0.32.0
```

`[standard]` extras can fail on Python 3.14 (missing C wheels).
Pure-Python uvicorn works fine for testing.

### `ModuleNotFoundError: No module named 'services'` or `'contracts'`

You're not in the repo root. `cd` to the folder containing `services/`,
`libs/`, `contracts/` before running the import check or uvicorn.

### Server starts but `/routes/42` returns 404

The startup log **must** contain the ⚠️ `MOCK_MODE` line. If absent,
`MOCK_MODE` is `false` and the server is trying to reach real DynamoDB
— which has no data. Either:

- Ensure you're not setting `MOCK_MODE=false` in your environment
  (PowerShell: `$env:MOCK_MODE` should be empty or `"true"`).
- Or in `libs/transit_core/config.py`, confirm the default is `"true"`.

### 500 Internal Server Error on any route

Usually a Pydantic validation error — a fixture field has the wrong
type. Read the uvicorn log; Pydantic will name the offending field
and the expected type.

### `--reload` says "no watchfiles module"

Either install it (`pip install watchfiles`) or drop `--reload`.
Without reload, changes require a manual restart.

### `MOCK_MODE=true python ...` fails in PowerShell

PowerShell doesn't understand the Unix `VAR=value cmd` prefix. Use:

```powershell
python ...                          # default IS mock mode
$env:MOCK_MODE="true"; python ...   # explicit, sticks for session
Remove-Item Env:MOCK_MODE           # unset afterwards
```

---

## 5. What "passing" means for the assignment

Every check confirms a specific promise of the contract:

- **2.1** — v1 populates every field from tool results, with `explanation`
  as the only template-generated field.
- **2.2** — errors use the `ErrorResponse` envelope, not raw exception dumps.
- **2.3** — the response handles edge cases (empty lists, singular vs.
  plural in the template) gracefully.
- **2.4** — `contracts/schemas.py` models actually make it into the
  generated OpenAPI spec, so the contract is enforced, not aspirational.
- **2.5** — `_whoami` gives you a way to prove which version served a
  request during the canary demo, without leaking that info into the
  contract itself.

When all six pass, v1 can be handed to whoever owns v2 to verify that
v2 returns the exact same schema.
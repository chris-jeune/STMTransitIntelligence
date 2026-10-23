# Session: v1/v2 services, contract, and AWS setup

| | |
|---|---|
| **Date** | 2026-10-17 |
| **Team member** | Jeff |
| **Tool** | Claude (desktop, chat) |
| **Model** | Claude Sonnet 4.5 |
| **AI capabilities used** | Read pasted files and diagrams, generate Python code, shell commands, git commands, AWS CLI commands. No web access, no direct repo access, no AWS calls |
| **Prompts** | Ongoing chat session (not saved per-prompt) |
| **Session link** | No shareable link |

## Goal

Build the serving layer for the Transit Reliability Intelligence project: a shared
contract (`openapi.yaml` + Pydantic schemas), a deterministic v1 FastAPI service,
an AI-agent v2 FastAPI service, and deploy both to AWS Lambda + DynamoDB per the
provided deployment diagram.

## Inputs given to the AI

- The project's PlantUML diagrams: data model, component diagram, deployment
  diagram, and two sequence diagrams (ingestion, API request through canary).
- The assignment description for v1, v2, and the contract.
- The existing `contracts/openapi.yaml` stub (metadata only, no paths).
- Directory structure: `contracts/`, `libs/transit_core/`, `services/api_v1/`,
  `services/api_v2_agent/`, `scripts/`.
- AWS environment details (IAM user `serverless-deploy`, account ID, region
  mismatch discovery).

## What happened

| Topic | Outcome |
|---|---|
| Contract design | `contracts/schemas.py` with nine-field `ReliabilityResponse`, plus `AlertSummary`, `AnomalySummary`, `ErrorResponse`. Both services import from here. |
| Shared library | `libs/transit_core/` with `config.py` (`MOCK_MODE`), `mock_data.py` (routes 42, 51 fixtures), `db.py` (DynamoDB + mock dispatch), `tools.py` (three functions), `templates.py` (v1 explanation). |
| v1 service | `services/api_v1/v1_main.py` — FastAPI + Mangum, deterministic, template explanation. `/_whoami` returns `version: v1`. |
| v2 service | `services/api_v2_agent/v2_main.py` + `agent.py` — FastAPI + Mangum, LLM tool-calling loop. Numerics always from `tool_results`, never from LLM text. `AGENT_MOCK` bypasses LLM for local testing. `FAULT_INJECT` env var for canary demo. |
| Contract drift guard | `scripts/generate_openapi.py` — asserts v1 and v2 schemas are byte-identical, writes `contracts/openapi.yaml`. |
| Test guides | `V1_TESTING.md` (6 tests) and `V2_TESTING.md` (8 tests, including contract-parity test 2.7). |
| Local testing | Both services verified running with `MOCK_MODE=true` and `AGENT_MOCK=true`. Contract parity confirmed: v1 and v2 responses differ only in `explanation`. |
| OpenAPI generation | First run warned that `fault_inject` query param leaked version identity. Fixed by removing the query param and using `FAULT_INJECT` env var only. Second run: 5 shared schemas, byte-identical between versions. |
| Git | Created branch `contract-service-update` off `main`, committed 25 files (2478 insertions), pushed to origin. |
| AWS setup | IAM user `serverless-deploy` with `AdministratorAccess`, AWS CLI v2 configured, DynamoDB tables created in `us-east-2` (not `ca-central-1` as originally assumed). |

## Problems hit and fixed

| # | Problem | Fix |
|---|---|---|
| 7 | `generate_openai.py` typo (should be openapi) | Renamed with `git mv` |
| 8 | First `dynamodb:CreateTable` failed with SCP `p-jcen50e1` | Not actually an SCP problem — region was `ca-central-1` instead of `us-east-2`. After creating tables in `us-east-2`, tables exist successfully |
| 9 | `fault_inject` query param leaked version identity in OpenAPI spec | Removed param; `FAULT_INJECT` env var only |
| 10 | `git check-ignore` only matched `Bot.txt`, not `Update.md` | `Update.md` was already tracked; `git rm --cached -f` untracked it |

## Human verification

| What | How it was verified | By |
|---|---|---|
| v1 service locally | `python -m uvicorn services.api_v1.v1_main:app --port 8000`, all 6 tests passed | User |
| v2 service locally | `python -m uvicorn services.api_v2_agent.v2_main:app --port 8001`, all tests passed with `AGENT_MOCK=true` | User |
| Contract parity | `python scripts/generate_openapi.py` — 5 shared schemas, byte-identical | User |
| Git commit | `git commit 7f37b43` — 25 files changed, 2478 insertions | User |
| AWS credentials | `aws sts get-caller-identity` returned expected account ID | User |
| DynamoDB tables | `aws dynamodb list-tables --region us-east-2` returned all 3 tables | User |

## Corrections and pushback

- AI initially recommended `ca-central-1` as the region. Actual project region is `us-east-2`. User corrected this. All references in `serverless.yml` files still need to be updated to `us-east-2`.
- AI initially claimed API Gateway canary cannot split traffic between two different Lambda functions. This was partly correct (stage-level canary needs the same function via aliases) but overstated — a stage variable referencing a different Lambda is achievable. Diagram's intent is achievable with custom configuration or a router Lambda.
- AI initially suggested `serverless@latest` which installs v4 (requires dashboard login). User's project needs v3 (no login). Corrected to `npm install -g serverless@3`.
- AI conflated `PlantUML Integration` and `PlantUML4IDEA` plugin names. The plugin ID is `plantuml4idea` and the marketplace display name varies.

## Open decisions

| Decision | Options | Owner |
|---|---|---|
| v2 LLM backend | OpenRouter (hosted, 50 req/day free) vs local llama-cpp-python in container Lambda | Team |
| Canary mechanism | Router Lambda / ALB weighted targets / Route53 weighted / document-only | Team |
| Lambda deployment format for v2 | Zip (250 MB limit) vs container image (10 GB limit, needed for local model) | Team (depends on LLM choice) |

## Outputs

**Files created (25 in commit 7f37b43):**
- `contracts/__init__.py`, `contracts/schemas.py`, `contracts/openapi.yaml`
- `libs/__init__.py`, `libs/transit_core/{__init__,config,mock_data,db,tools,templates}.py`
- `services/__init__.py`
- `services/api_v1/{__init__.py,v1_main.py,serverless.yml,build.sh,V1_TESTING.md}`
- `services/api_v2_agent/{__init__.py,v2_main.py,agent.py,serverless.yml,build.sh,V2_TESTING.md}`
- `scripts/generate_openapi.py`
- `requirements-dev.txt`, `.gitignore` (modified)

**AWS resources created:**
- 3 DynamoDB tables in `us-east-2`: `RouteSummary`, `Anomalies`, `Alerts`
- IAM user `serverless-deploy` (AdministratorAccess)

**Still to do:**
- Update `serverless.yml` region default from `ca-central-1` to `us-east-2` in both services
- Decide v2 LLM backend (blocks `agent.py` and v2 `serverless.yml` finalization)
- Deploy v1 via `serverless deploy`
- Deploy v2 (deploy method depends on LLM decision)
- Seed DynamoDB with test data
- Test both live endpoints
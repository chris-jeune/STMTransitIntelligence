# Session: new AWS project, CD, canary facade, v2 tool choice, rollback demo

| | |
|---|---|
| **Date** | 2026-11-23 15:41 UTC to 2026-11-30 (most of the work Nov 23–24) |
| **Team member** | Christian |
| **Tool** | Claude Code, desktop app (Code tab), local clone on Windows 11 |
| **Model** | `claude-opus-5-5` (see [`../models.md`](../models.md)) |
| **AI capabilities used** | File edits in the repo, shell (git, gh, project `.venv`, Locust), AWS CLI / boto3 under the `stm2` login profile (second project 727843826233; the AWS MCP server timed out in this session), GitHub Actions runs through `gh`, Claude artifacts (report sections), the `docx` skill and a PlantUML jar for the final report. No web search |
| **Prompts** | [`../prompts/2026-11-23_new-aws-project-cd-canary.md`](../prompts/2026-11-23_new-aws-project-cd-canary.md) (P1–P70; only prompts that produced a file in the repo or brought technical content are kept) |
| **Session link** | Local Claude Code session (no shareable link) |

## Goal

The first project was closed when its credits ran out (only its DynamoDB data was exported). Rebuild on the
new project, close the course requirements that were still open (CD, canary facade, v2 that really chooses
its tools, cost per request) and run one promotion and one rollback for D4.

## Inputs given to the AI

The repository (main after Anuli's #7), the updated course project description (PDF, P7), the team's report
draft (`.docx`, P54), the new AWS project through Christian's `aws login --profile stm2`. Christian put the
new STM key in SSM himself; the AI never handled key values (the API key is read into a shell variable and
never printed).

## What happened

### Phase A: state of the project and offline work (P1–P7)

| Prompt | What happened | Resulting decision or file |
|---|---|---|
| P1 | Status after the shutdown: #6 and #7 merged, #8 open, nothing deployed; `data/` holds ~4.5 h of raw data (not 24 h as first said) and 5 curated hours. | CLAUDE.md status |
| P4 (P3's plan) | **Batch scheduler**: static loader daily 09:00 UTC, `curate` at :05 for every hour not yet curated (up to 47 back), `aggregate` Mondays 07:00 UTC, one job at a time, state in `/opt/stm/schedule_state.json`, retry after 15 min. | `spark/batch/batch_schedule.py`, `batch-schedule` service (PR #9) |
| P5 | Work extended to Jeff's and Anuli's areas, one branch per owner: **canary facade** (REST API stage canary: a stage variable sends traffic to v1, the canary overrides it to v2), dashboard, alarms, budget stack (monthly + daily budget + anomaly monitor), `scripts/canary.py` (`set`, `rollback`, `status`, `evaluate`, `run`), Locust load test; **RequestLog** item per request from a shared middleware. | PRs #10, #11 |
| P6 | Unit tests on all three branches: v1/v2 guide checks automated, agent and tools with a fake model, templates, promotion loop with a fake API Gateway, compose parity (so the $25/day S3 stream can't come back). 195 passed + 2 strict xfail for a real contract gap. | `tests/api/`, `tests/canary/`, `tests/infra/`, `tests/pipeline/test_compose_files.py` |
| P7 | Requirements checklist against the PDF. Found: v2 ran its tools in a fixed order (fails requirement 4), the gateway forwarded `/_whoami` (a client could tell versions apart). | Gateway exposes only `GET /routes/{route_id}/reliability` |

### Phase B: new AWS project, CD, security (P12–P35)

| Prompt | What happened | Resulting decision or file |
|---|---|---|
| P12 | Read-only inventory: Anuli had deployed the shared, ECR and streaming stacks; DynamoDB export restored; S3 lifecycle rules missing from the template; budget to one address. | S3 lifecycle rules (raw 2 d, curated 63 d, aborted uploads 1 d) in `transit-shared.yaml` |
| P14–P15 | **CloudFormation-driven CD (Option A, Christian's choice)** over code-only CD: `transit-lambdas.yaml` (both functions, own roles, 14-day logs, `version` tags), `transit-cd.yaml` (deploy role usable only by CloudFormation, policy for the GitHub user), `deploy-api.yml` (tests → v1 zip with Linux wheels → v2 image → deploy → smoke test), `canary.py smoke` and `fault on|off`. Serverless Framework files removed (they built HTTP APIs, not the REST canary). | PR #12 |
| P16 | `transit-cd` deployed after validate + change-set preview. First attempt failed on IAM's 2,048-byte inline-policy limit per user and rolled back; fixed with a managed policy and a test. | AWS stack `transit-cd` |
| P26, P29 | SwaggerHub needs `servers`; the AI recommended a **public** spec and an **API key + usage plan** (10 rps, burst 20, 20,000/day), CORS for "Try it out", `route_id` checked identically in v1 and v2 (the gateway can't validate a path format), v2 reserved concurrency 20. | `contracts/publish.py`, `transit-api.yaml`, spec `servers` + `x-api-key` (PR #20) |
| P31–P32 | Security review (EC2 had no inbound ports, IMDSv2, encrypted disk). Added deletion protection on all 9 tables, an HTTPS-only bucket policy, Dependabot. Point-in-time recovery was proposed, then dropped as not free (P35). | PRs #13, #16 |
| P34–P35 | Audit: EC2 ~$2.42/day is the only real cost. Fixed: S3 lifecycle deployed, EC2 prunes old images, ECR keeps 3 images, Dependabot limited to patch updates. `batch-schedule` added to the box's compose file (first-boot file predated #9). | PR #16; EC2 compose file |

### Phase C: v2 and the canary (P36–P53)

| Prompt | What happened | Resulting decision or file |
|---|---|---|
| P37 | **Christian: Qwen chooses the tools, no Bedrock.** Each step the model returns one JSON action (a remaining tool, or `finish` with an explanation), constrained by a JSON schema in llama-cpp because Qwen3-0.6B doesn't emit tool calls reliably; `finish` only after `route_reliability`; numbers always copied from tools. A `v2-eval` workflow runs the real model in a Lambda-sized container. Four eval runs found: numbers repeated in explanations (tool summaries now in words), missing explanations (schema requires one), a grammar crash from a length rule (removed). | `agent.py`, `v2-eval.yml`, `scripts/v2_eval.py`, `ai-docs/models.md` (PR #19) |
| P38 | The model file isn't in S3; CD now extracts it from the deployed v2 image. | `deploy-api.yml` (PR #19) |
| P40 | #19's conflict with Dependabot #14 resolved (kept #19's ECR login, #14's action versions). | PR #19 |
| P41 (after merge) | v2 crashed at Lambda init: llama.cpp had been compiled for the GitHub runner's CPU. Built with a portable baseline (AVX2/FMA/F16C); CD tests each image in a Lambda-sized container before pushing and tags it `latest`. | `services/api_v2_agent/Dockerfile`, `deploy-api.yml` (PR #21) |
| P46 | Measured before the run: v2 5.5–9.4 s per request on Lambda, v1 ~0.1 s, so the drafted 5 s p95 limit would fail at the first step. **Limit set to 15 s** (under the gateway's 29 s cut), load 2 req/s per step. Promotion run: 10% passed (p95 14.5 s, correctness 100%, $0.00043/request), 25% (p95 9.3 s), 50% (9.3 s), then 100%. | `canary.py`, alarm, criteria table in CLAUDE.md (PR #22) |
| P49 | Merged branches deleted (with the OK), CLAUDE.md status. | PR #23 |
| P53 | Contract version 0.2.0 to match SwaggerHub (published public). | PR #24 |

### Phase D: rollback demo and fixes (P54–P63)

| Prompt | What happened | Resulting decision or file |
|---|---|---|
| P54 | Rendering the UML for the report showed stale diagrams: v2 model, Region, stream source, aggregate schedule, deployment (ECR instead of an LLM provider). | `docs/uml/*.puml` (PR #25) |
| P55 | No prompt field in the API by design: both versions must expose the same contract, so the request itself is v2's input. | — |
| P58 | Rollback demo 1 with `fault on`: rolled back, but on correctness only. **Availability showed 0% errors** although every v2 call returned 500. | Finding |
| P59 | `active_alerts` / `recent_anomalies` made required (xfail tests removed); `transit-streaming` AMI pinned (an update would otherwise replace the instance). Stack updated Nov 24 with a ~1 min stop/start. | PRs #26, #27 |
| P61 | **Cause:** Lambda `Errors` counts only crashes and timeouts; a 500 the app returns is a successful invocation. Both apps now print a CloudWatch EMF line per request (Requests, HTTP5xx by Version, namespace Transit/API, 4 custom metrics inside the free 10); `canary.py`, the alarm and the dashboard count HTTP5xx + Errors. | `request_log.py`, `canary.py`, `transit-api.yaml` (PR #28) |
| P62 | Rollback demo 2: availability FAIL, correctness 0% FAIL, alarm `transit-v2-error-rate` fired at 00:28:30 UTC, all traffic back to v1. The rate read 103.70% (56 errors / 54 invocations: correctness calls also hit v2). | Demo result for the report |
| P63 | Error rate capped at 100%. | `canary.py`, test (PR #29) |

Cost per request from CloudWatch at list prices (Nov 17–24): v1 3,956 requests, ~$0.0000006 each; v2 795
requests, ~$0.00032 each (~570×). RequestLog: 2,289 LLM calls, 546,993 / 46,175 tokens in/out for v2. Both
inside the free tier.

The final report (`.docx`, outside the repo) was assembled in this session with the rendered diagrams and
Christian's sections; its prompts are left out.

## Human verification

| What | How it was verified | By |
|---|---|---|
| All code PRs (#9–#13, #16, #19–#29) | CI (pytest ~230 tests, ruff, cfn-lint, Docker builds) on each PR; reviewed and merged by Christian (#16 by Anuli) | Christian, Anuli |
| CD | Real GitHub Actions deploy runs and their smoke tests against the Lambdas | AI; Christian watched the runs |
| API key, CORS, route check | Live checks: 403 without key, 200 with key, 404 unknown route, 422 malformed id, `/_whoami` 403, CORS preflight 200 | AI; Christian through SwaggerHub "Try it out" |
| Canary promotion and rollback | Live runs under Locust load; numbers from CloudWatch and RequestLog; alarm state read back | AI; Christian |
| v2 tool choice | Four real-model eval runs (tools chosen, time, explanation) | AI; Christian read the results |
| Explanations from Qwen | Not reliable on content (e.g. claims no anomalies when there is one); numbers come from tools, so correctness is unaffected | Known limitation |

## Corrections and pushback

- **Christian:** "i told you to not touch bedrock i skipped this" (P20). The AI had recorded Bedrock as the v2
  provider from a question Christian skipped; it reverted that commit. A skipped question stays open.
- **Christian:** everything must rely on free features (P35): point-in-time recovery was removed again.
- The AI's first list said the GitHub secrets pointed to the old project; Anuli had already set them for the new one.
- The AI said `data/` held about 24 h of raw data; it was about 4.5 h.
- The AI first suggested validating `route_id` at the gateway; API Gateway can't check a path parameter's
  format, so the check moved into v1 and v2.
- The AI's 5 s p95 threshold was a draft; after measuring v2 it became 15 s (PR #22).
- The AI's availability check missed app-level 500s (P58); fixed in #28, and its overshoot past 100% in #29.
- The AI edited the EC2 compose file directly to add `batch-schedule` (with Christian's OK for "fix the box"),
  leaving the stack behind main until #27 was applied.
- Commits and PR descriptions carry no AI attribution (Christian's instruction).

## Outputs

PRs #9–#13, #16, #19–#29 (merged Nov 23–24), AWS stacks `transit-cd`, `transit-budget`, `transit-lambdas`,
`transit-api` (by CD), `transit-shared` and `transit-streaming` updates. See
[`../traceability.md`](../traceability.md) (session S5).

# Traceability matrix

Every AI-produced or AI-assisted artifact in this repository, where it came from, and how a human
verified it. Prompt IDs refer to the session's prompts file.

**Session S1** = [`sessions/2026-10-14_architecture-and-stm-analysis.md`](sessions/2026-10-14_architecture-and-stm-analysis.md),
prompts in [`prompts/2026-10-14_architecture-and-stm-analysis.md`](prompts/2026-10-14_architecture-and-stm-analysis.md).
**Session S2** = [`sessions/2026-10-16_repo-review-and-doc-fixes.md`](sessions/2026-10-16_repo-review-and-doc-fixes.md),
prompts in [`prompts/2026-10-16_repo-review-and-doc-fixes.md`](prompts/2026-10-16_repo-review-and-doc-fixes.md).
**Session S3** = [`sessions/2026-10-22_baselines-and-test-data.md`](sessions/2026-10-22_baselines-and-test-data.md),
prompts in [`prompts/2026-10-22_baselines-and-test-data.md`](prompts/2026-10-22_baselines-and-test-data.md).
**Session S4** = [`sessions/2026-10-29_cost-incident-and-d3.md`](sessions/2026-10-29_cost-incident-and-d3.md),
prompts in [`prompts/2026-10-29_cost-incident-and-d3.md`](prompts/2026-10-29_cost-incident-and-d3.md).
**Session S5** = [`sessions/2026-11-23_new-aws-project-cd-canary.md`](sessions/2026-11-23_new-aws-project-cd-canary.md),
prompts in [`prompts/2026-11-23_new-aws-project-cd-canary.md`](prompts/2026-11-23_new-aws-project-cd-canary.md).

Status values: `verified` (a human tested or checked it against real data), `reviewed` (a human read
and accepted it), `pending review` (generated, not yet reviewed by the team), `unverified` (AI output
not yet checked against real data).

| Artifact | Type | Session | Prompts | Human verification | Status |
|---|---|---|---|---|---|
| `scripts/stm_test_feed.py` | Code | S1, S2 | S1 P23, P30; S2 P2 (docstring) | Run by Christian against the live STM API; output pasted back (S1 P27). Docstring change and i3 path checked by Christian (Oct 16) | verified |
| `scripts/inspect_pb.py` | Code | S1 | P31 | AI-tested on a synthetic feed (S1); run on the real fixtures by Claude Code (S2); manually verified by Christian (Oct 16) | verified |
| `tests/fixtures/sample_*.pb`, `sample_service_status.json` | Data | — | — | Captured from STM by Christian (not AI-generated) | n/a |
| `docs/stm-data-analysis.md` | Documentation | S1, S2 | S1 P16–P30; S2 P2 (§3.2 extension field, fixture note) | Figures come from Christian's live runs and the real i3 file; S2 additions manually verified by Christian (Oct 16) | verified |
| `docs/uml/01-component.puml` | Diagram | S1 | P13 | Rendered by the AI to check syntax; manually verified by Christian (Oct 16) | verified |
| `docs/uml/02-deployment.puml` | Diagram | S1 | P11, P13 | Rendered by the AI to check syntax; manually verified by Christian (Oct 16) | verified |
| `docs/uml/03-data-model.puml` | Diagram | S1 | P13, P19, P27, P28 | Rendered by the AI to check syntax; manually verified by Christian (Oct 16) | verified |
| `docs/uml/04-sequence-ingestion.puml` | Diagram | S1 | P13, P16, P27, P28 | Rendered by the AI to check syntax; manually verified by Christian (Oct 16) | verified |
| `docs/uml/05-sequence-request.puml` | Diagram | S1 | P13 | Rendered by the AI to check syntax; manually verified by Christian (Oct 16) | verified |
| `docs/uml/style.iuml` | Diagram style | S1 | P13 | Manually verified by Christian (Oct 16) | verified |
| `CLAUDE.md` | Documentation (AI context) | S1, S2 | S1 P14; S2 P2 | Manually verified by Christian (Oct 16) | verified |
| `README.md` | Documentation | S1 | P32–P36 | Manually verified by Christian (Oct 16) | verified |
| `.gitignore`, `.env.example`, `requirements-dev.txt` | Config | S1 | P24–P25, P32, P36 | `git status --ignored` lists `.env` as ignored (checked in S2) | verified |
| `contracts/openapi.yaml` | Placeholder | S1 | P36 | — | placeholder |
| Folder `README.md` files | Documentation | S1, S2 | S1 P36; S2 P2 | Manually verified by Christian (Oct 16) | verified |
| `ai-docs/*` (S1 files) | Documentation | S1 | P39 | Manually verified by Christian (Oct 16) | verified |
| `ai-docs/*` (S2 changes and files) | Documentation | S2 | P2 | Manually verified by Christian (Oct 16) | verified |
| `.github/CODEOWNERS`, folder `README.md` owner lines, `contracts/README.md` | Config / docs | S2 | P10–P13 | — | pending review |
| `spark/static_gtfs/gtfs_versions.md` | Manifest | S2 | P21–P22 | Values computed by the AI from the zip (SHA-256, size, feed_info) | pending review |
| `docs/stm-data-analysis.md`, `CLAUDE.md` (GTFS findings, noon-minus-12 h rule, metrics, tables) | Documentation | S2 | P23, P27, P29–P41 | Figures from AI runs on the fixtures and the full GTFS zip | pending review |
| `docs/uml/03-data-model.puml` (S2 changes) | Diagram | S2 | P27, P31, P33, P37, P41 | Edited as text, not rendered | pending review |
| `libs/transit_core/` (pyproject, all modules) | Code | S2 | P26, P29–P41 | 72 pytest tests pass (AI-run); real-data runs on the full GTFS | pending review |
| `tests/transit_core/`, `tests/fixtures/gtfs_subset/` | Tests / data | S2 | P26, P39, P41 | Tests pass; subset cut from STM's zip by `make_gtfs_fixture.py` | pending review |
| `scripts/make_gtfs_fixture.py`, `requirements-dev.txt`, `.gitignore` | Code / config | S2 | P26, P39, P41 | Script run to produce the fixture | pending review |
| `services/poller/` (stm_poller, requirements) | Code | S2 | P47 | 11 tests (fake HTTP and clock); live runs to a local lake and to S3 | pending review |
| `spark/static_gtfs/static_loader.py` | Code | S2 | P47, P51 | 6 tests; archived the real GTFS locally and to S3 (SHA-256 matches the manifest) | pending review |
| `spark/batch/batch_job.py` | Code | S2 | P47 | 4 Spark tests incl. parity with transit_core; curated one live hour | pending review |
| `spark/streaming/streaming_job.py` | Code | S2 | P47 | 3 tests (moto); replayed live data | pending review |
| `scripts/measure_i3_changes.py` | Code | S2 | P47 | Run for an hour against the live i3 API | pending review |
| `transit_core` S2 additions (finalized_stop_observations, select_version, alert keys from stop codes, Dynamo.scan, prediction_errors keys) | Code | S2 | P47 | Tests pass | pending review |
| `tests/poller/`, `tests/pipeline/`, `tests/conftest.py` | Tests | S2 | P47 | 100 tests pass (AI-run) | pending review |
| `CLAUDE.md`, `docs/stm-data-analysis.md`, pipeline READMEs (measurements, AWS setup) | Documentation | S2 | P47, P50–P53 | Figures from live runs; AWS facts read from the API | pending review |
| `libs/transit_core` (anomaly reference fields, `metrics.anomaly_reference`), `spark/batch/batch_job.py` (56-day window, weekly aggregate), `spark/streaming/streaming_job.py`, UML 02–04, `CLAUDE.md`, `docs/stm-data-analysis.md`, `spark/batch/README.md` | Code / docs | S3 | P20–P24 | 110 tests pass (AI-run); fallback shares computed from the timetable; reviewed and merged as PR #5 | reviewed |
| `requirements-dev.txt` (merge of main into Jeff's branch) | Config | S3 | P32 | Tests on main pass with the merge; merged as part of PR #4 | reviewed |
| `services/poller/stm_poller/poller.py` (`SINK=both`, atomic local writes, `S3_BATCH_SECONDS`), `spark/streaming/streaming_job.py` (local source and checkpoint, 5-min trigger, S3 guard), `compose.yaml`, UML 02/04, poller and streaming READMEs, `CLAUDE.md` cost incident | Code / docs | S4 | P5, P11, P14 | 114–116 tests; live first batch on EC2; S3 request cost stopped; merged as PR #6 (Anuli) | verified |
| `spark/batch/batch_schedule.py`, `batch-schedule` in `compose.yaml` and `transit-streaming.yaml`, `tests/pipeline/test_batch_schedule.py`, `test_compose_files.py` | Code / tests | S5 | P4, P6 | Tests; ran on EC2 (static loader, curate) | verified (PR #9) |
| `infra/aws/cloudformation/transit-api.yaml`, `transit-budget.yaml`, S3 lifecycle in `transit-shared.yaml`, `scripts/canary.py`, `loadtest/locustfile.py`, `tests/canary/`, `tests/infra/` | Code / IaC | S5 | P5–P7, P12 | Template and promotion-loop tests; deployed; live promotion and rollback runs | verified (PR #10) |
| `libs/transit_core/request_log.py`, v1/v2 middleware, `tests/api/` | Code / tests | S5 | P5, P6 | Tests; RequestLog items read back after live runs | verified (PR #11) |
| `.github/workflows/deploy-api.yml`, `transit-lambdas.yaml`, `transit-cd.yaml`, v1 build scripts, `canary.py smoke` / `fault` | CD / IaC | S5 | P14–P16 | Real deploy runs with smoke tests | verified (PR #12) |
| `.github/dependabot.yml`, table deletion protection, HTTPS-only bucket policy, ECR keep-3, EC2 image pruning | Config / IaC | S5 | P31–P35 | cfn-lint and template tests; stack change sets previewed and applied | verified (PRs #13, #16) |
| `services/api_v2_agent/agent.py` (model chooses tools), `.github/workflows/v2-eval.yml`, `scripts/v2_eval.py`, `ai-docs/models.md` | Code / docs | S5 | P37, P38, P40 | Four real-model eval runs; live v2 on Lambda | verified (PR #19) |
| `contracts/publish.py`, `contracts/openapi.yaml` (`servers`, `x-api-key`), API key and usage plan, CORS, `route_id` check, v2 concurrency cap | Code / IaC | S5 | P26, P29, P36 | Live gateway checks (403/200/404/422, CORS preflight); SwaggerHub "Try it out" | verified (PR #20) |
| `services/api_v2_agent/Dockerfile` (portable CPU build), image test before push | CD | S5 | P41 | Smoke test against the real Lambda after deploy | verified (PR #21) |
| Canary thresholds (p95 15 s, 2 req/s per step) in `canary.py`, alarm, `CLAUDE.md` | Config / docs | S5 | P46 | Measured v2 latency; promotion run passed 10/25/50% | verified (PR #22) |
| `CLAUDE.md` status, contract 0.2.0 | Docs / contract | S5 | P49, P53 | Matches SwaggerHub 0.2.0 | reviewed (PRs #23, #24) |
| `docs/uml/*.puml` (current architecture) | Diagram | S5 | P54 | Rendered with PlantUML for the report; reviewed by Christian | reviewed (PR #25) |
| `contracts/openapi.yaml`, `contracts/schemas.py` (all nine fields required), `transit-streaming.yaml` (pinned AMI) | Contract / IaC | S5 | P59 | Contract tests; stack update applied without replacing the instance | verified (PRs #26, #27) |
| `request_log.py` EMF metric, `canary.py` availability = HTTP5xx + Errors (capped at 100%), alarm and dashboard | Code / IaC | S5 | P61–P63 | Rollback demo 2: availability failed, alarm fired, traffic back to v1 | verified (PRs #28, #29) |
| `ai-docs/` (S3–S5 logs and prompts, these rows) | Documentation | S5 | P70 | — | pending review |

Update the **Status** column as the team checks each item. Add rows for every new AI-assisted artifact.

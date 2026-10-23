# Traceability matrix

Every AI-produced or AI-assisted artifact in this repository, where it came from, and how a human
verified it. Prompt IDs refer to the session's prompts file.

**Session S1** = [`sessions/2026-10-14_architecture-and-stm-analysis.md`](sessions/2026-10-14_architecture-and-stm-analysis.md),
prompts in [`prompts/2026-10-14_architecture-and-stm-analysis.md`](prompts/2026-10-14_architecture-and-stm-analysis.md).
**Session S2** = [`sessions/2026-10-16_repo-review-and-doc-fixes.md`](sessions/2026-10-16_repo-review-and-doc-fixes.md),
prompts in [`prompts/2026-10-16_repo-review-and-doc-fixes.md`](prompts/2026-10-16_repo-review-and-doc-fixes.md).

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

Update the **Status** column as the team checks each item. Add rows for every new AI-assisted artifact.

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

Update the **Status** column as the team checks each item. Add rows for every new AI-assisted artifact.

# Traceability matrix

Every AI-produced or AI-assisted artifact in this repository, where it came from, and how a human
verified it. Prompt IDs refer to the session's prompts file.

**Session S1** = [`sessions/2026-10-14_architecture-and-stm-analysis.md`](sessions/2026-10-14_architecture-and-stm-analysis.md),
prompts in [`prompts/2026-10-14_architecture-and-stm-analysis.md`](prompts/2026-10-14_architecture-and-stm-analysis.md).

Status values: `verified` (a human tested or checked it against real data), `reviewed` (a human read
and accepted it), `pending review` (generated, not yet reviewed by the team), `unverified` (AI output
not yet checked against real data).

| Artifact | Type | Session | Prompts | Human verification | Status |
|---|---|---|---|---|---|
| `scripts/test_feeds.py` | Code | S1 | P23, P30 | Run by Christian against the live STM API; output pasted back (P27) | verified (2 GTFS-RT feeds); i3 path unverified |
| `scripts/inspect_pb.py` | Code | S1 | P31 | AI-tested on a synthetic feed only | verified |
| `tests/fixtures/sample_*.pb`, `sample_service_status.json` | Data | — | — | Captured from STM by Christian with `test_feeds.py` (not AI-generated) | n/a |
| `docs/stm-data-analysis.md` | Documentation | S1 | P15–P30 | Figures come from Christian's live runs and the real i3 file | verified |
| `docs/uml/01-component.mmd` | Diagram | S1 | P13, P38 | Rendered successfully | verified  |
| `docs/uml/02-deployment.mmd` | Diagram | S1 | P11, P13, P38 | Rendered successfully | verified |
| `docs/uml/03-data-model.mmd` | Diagram | S1 | P13, P19, P27, P28, P38 | Rendered successfully | verified  |
| `docs/uml/04-sequence-ingestion.mmd` | Diagram | S1 | P13, P16, P27, P28, P38 | Rendered successfully | verified  |
| `docs/uml/05-sequence-request.mmd` | Diagram | S1 | P13, P38 | Rendered successfully | verified  |
| `README.md` | Documentation | S1 | P32–P36 | — | verified |
| `.gitignore`, `.env.example`, `requirements-dev.txt` | Config | S1 | P24–P25, P32, P36 | Check: `git status` must not list `.env` | verified |
| `contracts/openapi.yaml` | Placeholder | S1 | P36 | — | placeholder |
| Folder `README.md` files | Documentation | S1 | P36 | — | verified |
| `ai-docs/*` | Documentation | S1 | P39 | — | verified |
| `Transit-Reliability-Intelligence-API-Final.pptx` (D2 deck, not in repo) | Slides | S1 | P1, P5 | Rendered and visually checked by the AI | verified |

Update the **Status** column as the team checks each item. Add rows for every new AI-assisted artifact.

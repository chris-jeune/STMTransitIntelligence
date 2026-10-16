# Session: architecture, STM data analysis and repo setup

| | |
|---|---|
| **Dates** | Phase A before Oct 14, 2026 (not timestamped); Phase B Oct 14, 2026, 19:46–22:09 EDT; Phase C Oct 16, 2026 |
| **Team member** | Christian (data pipeline: poller + Spark) |
| **Tool** | Claude, claude.ai web app (agentic workspace) |
| **Model** | Configured `claude-opus-5-5` (see [`../models.md`](../models.md)) |
| **AI capabilities used** | Web search; code execution in a sandbox (Python, Node.js, Java); file generation |
| **Prompts** | [`../prompts/2026-10-14_architecture-and-stm-analysis.md`](../prompts/2026-10-14_architecture-and-stm-analysis.md) (P1–P39) |
| **Session link** | https://claude.ai/code/session_019VVBivEnxMBjppx1dFTKmJ (private to the account owner) |

## Goal

Produce the D2 slides, then turn the project idea into a concrete, defensible architecture: pick the
AWS services, check them against the D3 requirements, analyze exactly what STM's data provides,
and set up the repository.

## Inputs given to the AI

- Team slides: `COEN6313ProjectPresentation.pptx`, `Transit-Reliability-Intelligence-API-Project-Details-v3.pptx`
- A pasted earlier architecture draft (text, source tool not recorded)
- `Project_Description-Fall2026_Updated.pdf` (course requirements)
- Text pasted from STM's developer portal: API key steps, quota rules, GTFS file description, GTFS download page
- One live i3 service-status response (JSON) fetched by Christian from the STM portal
- Terminal output of `scripts/test_feeds.py` run by Christian against the live STM feeds

No API keys or credentials were shared with the AI.

## Phase A: D2 deck and technology choices (P1–P10)

| Prompt | What happened | Resulting decision |
|---|---|---|
| P1 | AI merged both decks and the pasted draft into a 10-slide deck (separate problem and solution slides), using Anthropic's `pptx` skill. | D2 deck `Transit-Reliability-Intelligence-API-Final.pptx` |
| P2 | Web search showed AWS App Runner stopped accepting new customers on April 30, 2026. Free-tier status checked for API Gateway, CloudWatch and Bedrock. | App Runner dropped |
| P3 | PySpark can run in local mode on EC2 without EMR or Glue. | EC2 + PySpark local mode |
| P4 | **Christian's pushback:** an hourly batch alone contradicts the real-time goal. The AI agreed for live metrics, but kept a batch layer for baselines. | Lambda architecture (the pattern): Spark Structured Streaming + hourly PySpark batch |
| P5 | Slides 5 and 6 rebuilt for EC2 and streaming + batch. | Deck updated |
| P6–P8 | Lambda (compute) vs Bedrock (model) clarified; OpenRouter free-model limits researched. | v2 LLM provider: Bedrock or OpenRouter, still open |
| P9 | DynamoDB suits key lookups; Spark needs bulk scans of files. | S3 data lake + DynamoDB operational store |
| P10 | Components, contracts (OpenAPI, tables, S3 layout) and build order proposed. | Poller first, since history only accumulates in real time |

## Phase B: requirements, design and STM analysis (P11–P38)

| Prompt | What happened | Resulting decision |
|---|---|---|
| P11 | AI read the project description. The v1/v2 cost-separation-by-tag requirement conflicted with the earlier plan to run v1 and v2 as containers on one shared EC2. | v1 and v2 become two tagged AWS Lambda functions; draft canary criteria table |
| P12 | Slides show boxes, not the contracts between them. | Define data contracts before coding |
| P13 | Five UML diagrams (component, deployment, data model, two sequences) generated in PlantUML and rendered. | `docs/uml/` |
| P14 | Project context file written for Claude Code. | `CLAUDE.md` (later removed, P37) |
| P15 | Names proposed for the STM application and API key. | Application `transit-reliability-api`, key `team-ajc-poller` |
| P16 | The quota (10,000 requests/day per account) is far below the planned ~26,000/day. | Polling budget revised |
| P17–P18 | GTFS files and versioning analyzed: Oct 26 schedule change, only one previous version online, metro defined by frequencies only. | Versioned static GTFS; reliability metrics for buses only |
| P19 | AI profiled the real i3 JSON with Python (790 alerts, causes only in French text, non-standard fields). | `Alerts` table; i3 polled every 15 min |
| P20 | **Correction of a misreading:** "every 4 hours" came from the UTC offset in the `expires` header; `max-age=15` means 15 seconds. | i3 never polled faster than 15 s |
| P21–P23 | Protobuf explained; API key vs shared secret explained (secret unused); `test_feeds.py` written. | `scripts/test_feeds.py` |
| P24–P26 | Setup errors fixed: `python -m pip` in the venv; key loaded from `.env` via `python-dotenv`. | `.env` (git-ignored), `.env.example` |
| P27 | **Real data analyzed:** `arrival.delay` is never present; snapshots are ~1 MB; explicit cancellations exist; feeds refresh every 10–20 s. | Delay computed by us from the schedule; 30 s polling |
| P28 | **Christian's proposal:** keep polls only as long as the metrics need them. The AI matched it to the industry pattern (tiered retention / medallion). | Raw 3 days, curated 35 days, aggregates permanent |
| P29–P30 | Full technical summary and design decisions D1–D13 written, then revised with the i3 endpoint. | `docs/stm-data-analysis.md`; `test_feeds.py` covers all 3 feeds |
| P31 | The terminal output was a summary, but the saved `.pb` files are complete. A full field-inventory script was written. | `scripts/inspect_pb.py` |
| P32–P34 | GitHub secrets only reach Actions workflows. The AI advised against committing the key (course rule, shared quota). One key is enough for the app. | Secrets policy in `README.md` |
| P35–P36 | Repo skeleton generated with READMEs per folder. | Skeleton zip |

## Human verification

| What | How it was verified | By |
|---|---|---|
| STM feed structure, sizes, refresh rate, field coverage | Ran `scripts/test_feeds.py` against the live STM API; output pasted back (P27) | Christian |
| i3 response content | Fetched from the STM portal (P19); AI statistics computed on that real file | Christian (fetch), AI (analysis) |
| Quota, GTFS dates, API key steps | Copied from STM's official developer pages | Christian |
| App Runner closure, free-tier limits, OpenRouter limits | AI web search only (sources below) | **Unverified by the team: re-check before the final report** |
| UML diagrams | Rendered successfully to check syntax | Team review pending |
| `scripts/inspect_pb.py` | Tested by the AI on a synthetic feed (including an unknown field) | Not yet recorded on real snapshots |
| D2 deck | Rendered to images and visually checked by the AI | Team review pending |

## Corrections and pushback (traceability of changed decisions)

1. The first deck used **AWS App Runner** from the pasted draft without checking availability. P2 found it closed to new customers; replaced by EC2.
2. **Batch-only processing** (AI suggestion) was challenged by Christian (P4) and replaced by streaming + batch.
3. **v1/v2 on the shared EC2** (AI design) conflicted with the course's cost-tagging rule, found when reading the requirements (P11). Moved to Lambda.
4. **~6 polls/minute per feed** (team plan) would have exceeded STM's daily quota (P16). Revised to 30 s / 30 s / 15 min.
5. **"Content every 4 hours"** (P20) was a time-zone misreading of the `expires` header. Corrected to 15 s.
6. **The retention strategy** came from Christian's proposal (P28); the AI formalized it.
7. **`inspect_pb.py`** first failed on protobuf ≥ 5 (`FieldDescriptor.label` removed). Fixed before delivery.
8. **Mermaid component and deployment diagrams** are flowcharts, not strict UML notation (P38). The PlantUML versions remain available if formal notation is required.

## Outputs

See [`../traceability.md`](../traceability.md) for every file and its verification status.

## Sources used by the AI (web search)

- AWS App Runner availability: https://aws.amazon.com/apprunner/
- AWS Free Tier credits and Free plan (July 2025): https://aws.amazon.com/about-aws/whats-new/2025/07/aws-free-tier-credits-month-free-plan/
- Amazon API Gateway pricing and free tier: https://aws.amazon.com/api-gateway/pricing/
- OpenRouter limits: https://openrouter.ai/docs/api-reference/limits (figures confirmed through secondary sources)
- STM developer portal: https://www.stm.info/en/about/developers

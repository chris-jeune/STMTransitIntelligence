# Session: repo review, doc fixes, GTFS archive, transit_core, pipeline and AWS setup

| | |
|---|---|
| **Date** | 2026-10-16 to 2026-10-22 (after commit b047d05) |
| **Team member** | Christian |
| **Tool** | Claude Code, desktop app (Code tab), local clone on Windows 11 |
| **Model** | `claude-opus-5-5` (see [`../models.md`](../models.md)) |
| **AI capabilities used** | Read files in the repo, shell commands (git, gh, project `.venv` Python, pip), file edits. From Oct 21: a few hundred live STM requests (i3 measurement, poller runs). From Oct 22: the AWS MCP server (`aws-mcp`: AWS API calls in a sandbox, AWS documentation). No web search |
| **Prompts** | [`../prompts/2026-10-16_repo-review-and-doc-fixes.md`](../prompts/2026-10-16_repo-review-and-doc-fixes.md) (P2–P53; only prompts that produced a file in the repo or brought technical content are kept) |
| **Session link** | Local Claude Code session (no shareable link) |

## Goal

First Claude Code session on the repo: understand how the project got to its current state, make the
documentation consistent, record team ownership, archive the static GTFS, then build the shared
`transit_core` library (parsing, schemas, metrics, storage) that the pipeline, v1 and v2 all use.

## Inputs given to the AI

The repository (from commit b047d05), the STM GTFS zip downloaded by Christian (`gtfs_stm.zip`, version
`20261007130000_26N`, read locally, not committed) and the fixtures in `tests/fixtures/`. The AI did not
open `.env`. No secrets were shared.

## What happened

### Phase A: doc consistency (P2, P20)

| Prompt | What happened | Resulting decision or file |
|---|---|---|
| P2 | AI fixed the inconsistencies listed below and wrote the first version of this log. | See table below |
| P20 | The `AI-Session` commit trailer step was removed from `ai-docs/README.md` (the team doesn't use it). | `ai-docs/README.md` |

| # | Inconsistency | Fix |
|---|---|---|
| 1 | The script is committed as `scripts/stm_test_feed.py`, but `CLAUDE.md`, `tests/fixtures/README.md`, the S1 log, the traceability matrix and the script's own docstring call it `test_feeds.py`. | References updated. The S1 prompts are verbatim, so they keep the old name and have a note added. Docstring usage now matches the README setup (`requirements-dev.txt`, `.env`), not the old `setx` advice. |
| 2 | The traceability matrix lists `docs/uml/*.mmd` (Mermaid), but the repo contains `docs/uml/*.puml` (PlantUML). | Rows point to the `.puml` files. The Mermaid versions were never committed, so they are not tracked. |
| 3 | The S1 log and matrix cite P38 and P39, but the S1 prompts file stops at P37. P37 also had no row in the S1 log. | P39 row added (Phase C). P37 and P38 were later dropped (no file in the repo). The prompts file notes that the P39 text is missing. **The verbatim text is still needed from Christian.** |
| 4 | The S1 log says `CLAUDE.md` was "later removed (P37)", but it is in the repo. | Log now points to commit a0196c4. Matrix row added for `CLAUDE.md`. |
| 5 | `inspect_pb.py` was marked `verified` while the S1 log said it was only tested on a synthetic feed. | AI ran it on the real fixtures (see below); `verified` after Christian's manual check. |
| 6 | Several matrix rows were `verified` with no human verification or with AI-only checks. | `verified` after Christian manually verified everything (Oct 16). |
| 7 | `CLAUDE.md` and `docs/README.md` say `docs/uml/` holds rendered PNG/SVG. None are committed. | Both now say renders are not committed yet. |
| 8 | `models.md` listed Claude Code as "planned, TBD". | Row filled in with tool, model and configuration. |
| 9 | The S1 log's dates mention Phase C (Oct 16), but it had no section. | Phase C section added (P39). |

### Phase B: team ownership (P10–P13)

| Prompt | What happened | Resulting decision or file |
|---|---|---|
| P10–P12 | Owners recorded per folder: Christian (poller code, `spark/`, `transit_core` with Jeff reviewing), Anuli (`infra/`, `loadtest/`, GitHub Actions, poller container and EC2 deployment), Jeff (`contracts/`, `api_v1`, `api_v2_agent`). | Folder `README.md` owner lines, `contracts/README.md` |
| P13 | GitHub usernames given; review routing added for the whole repo. | `.github/CODEOWNERS` |

### Phase C: static GTFS archive and findings (P21–P23, P27)

| Prompt | What happened | Resulting decision or file |
|---|---|---|
| P21–P22 | The zip stays out of git (66 MB; data, not source); kept locally and later in S3. A manifest records version, validity, size and SHA-256. | `spark/static_gtfs/gtfs_versions.md` |
| P22 | **Finding:** version `20261007130000_26N` is valid Aug 24, 2026 → Jan 3, 2027 and holds two periods (`26S` until Oct 25, `26N` from Oct 26). The file list differs from STM's documentation (no `frequencies.txt`, no fare files; adds `directions`, `feed_info`, `route_patterns`, `translations`). | Manifest; analysis §3.1 |
| P23 | **Findings:** the metro now has a timetable (13,824 trips) but no realtime trips, so D5 (buses only) still holds for a different reason; `route_id` = `route_short_name` for all 210 routes (assumption 8 confirmed); `directions.txt` maps i3 compass directions (assumption 9 resolved); 99.5% of realtime `trip_id`s are in `trips.txt`; overlapping versions → join against the newest valid one. | `docs/stm-data-analysis.md`, `CLAUDE.md` |
| P27 | UML data model updated for the findings: `direction_id` and `gtfs_version` on StopObservation, null delays for SKIPPED/CANCELED, more static files, Alerts `direction_id`. **Correction of the S1 design:** scheduled times are measured from "noon minus 12 h" of the service day (GTFS spec), not midnight; they differ on DST days (Nov 1, 2026). | `docs/uml/03-data-model.puml`, D1 in the analysis |

### Phase D: `transit_core` (P26, P29–P41)

| Prompt | What happened | Resulting decision or file |
|---|---|---|
| P26 | v0: schemas mirroring the UML, GTFS-RT and static GTFS parsing, StopObservations (last prediction per stop, unpassed stops held back, cancelled trips expanded to their scheduled stops), delay and on-time metrics. A 55 KB GTFS subset fixture (routes 13, 202, 470) so tests don't need the zip. | `libs/transit_core/`, `tests/transit_core/`, `tests/fixtures/gtfs_subset/`, `scripts/make_gtfs_fixture.py` |
| P26 | **Findings on real data:** STM's far-ahead predictions are just the schedule (38% at < 10 min ahead, 99% at 2 h+), so only the last prediction before a stop is meaningful; cancelled trips carry no stop updates (0 of 85); 73 + 124 stop updates can't join the schedule (missing trips, renumbered sequences), counted in `JoinStats`; one route 202 trip ran 66 min late. | Analysis §3.2 |
| P29–P31 | Anomaly z-score explained. AI recommended a **robust z-score** (median and MAD, 30 s floor, threshold 3.5, ≥ 30 samples) over mean/std because delays are skewed and outliers inflate the std; Christian approved. | `mad_delay_s` in Baselines, `metrics.anomaly_z_score` |
| P32–P33 | Metrics the data supports were listed; four added: delay propagation, headway regularity / bunching / excess wait time, crowding, STM prediction accuracy. | `service_metrics.py`; UML tables SegmentDelays, Crowding, PredictionAccuracy; headway fields in Baselines |
| P34–P35 | **Christian's proposal:** reliability = successful events / total events. AI matched it to on-time performance with cancellations counted as failures, and adopted it as `reliability_score`. | `metrics.reliability_score` |
| P36–P37 | LiveState: vehicle positions parsed; the two feeds are fetched seconds apart, so the delay comes from the first predicted stop at or after the bus. Schema: `last_stop_id` → `current_stop_id`, plus occupancy and position. | `live_state.py`, UML LiveState |
| P39 | i3 alerts normalized: cause from French text, stop_code and direction mapping, synthetic key, resolution when an alert disappears, change hash for the poller. | `i3.py`, `gtfs_static.load_stop_codes / load_directions` |
| P41 | DynamoDB and S3 helpers (moto-tested) and 7-day route summaries with weekly trend. Raw batches: gzipped JSON Lines, UTC partitions. **Schema fix:** Anomalies sort key → `detected_at#stop_id` (several stops can flag in the same minute). | `dynamo.py`, `s3.py`, `metrics.route_summaries` |

### Phase E: data pipeline (P47)

| Prompt | What happened | Resulting decision or file |
|---|---|---|
| P47 | **Measurements first.** Raw batch format (gzip JSON Lines, base64 payloads) costs ~30% over plain gzip (trip updates 397 vs 300 KB/snapshot) → ~1.2 GB/day, kept: Spark reads it natively. i3 polled every minute for an hour (60 requests): 5 versions, each change exactly on the quarter hour. | Analysis D7, D9, assumptions 2–3 |
| P47 | **Poller**: RT feeds back to back every 30 s, i3 aligned to 1 min after each quarter hour, unchanged snapshots skipped, persisted quota, 429 backoff, **hourly probe after 400** (was "one retry after midnight"; reset time unknown), **60-s batches** (was ~10 min; the 1-min streaming job needs fresh data, ~$0.70/month in PUTs). | `services/poller/stm_poller` |
| P47 | **Static GTFS loader**: daily, versioned archive (zip, manifest, Parquet with pre-parsed times), `versions.json` index, schedule cache. | `spark/static_gtfs/static_loader.py` |
| P47 | **Hourly finalization rule** in `transit_core`: a stop is final when it is missing from the first snapshot after its last appearance; each stop lands in exactly one hour, so hourly runs never double count and are re-runnable. | `observations.finalized_stop_observations` |
| P47 | **Batch job**: `curate` hourly (stop observations, prediction errors, vehicle occupancy) and `aggregate` **daily** (DynamoDB writes are billed; hourly Baselines rewrites would cost ~$15/day). Spark groups rows and calls `transit_core`; a test asserts Spark output == pure `transit_core` output. | `spark/batch/batch_job.py` |
| P47 | **Streaming job**: LiveState, robust-z anomalies, alerts (new + resolved, full refresh daily); `replay` mode runs a local lake without Spark. | `spark/streaming/streaming_job.py` |
| P47 | **Bug found by a test**: alert keys hashed the mapped stop_ids, so unmapped stops merged distinct alerts and keys would change with each GTFS version. Keys now use i3's raw stop codes. | `i3.parse_alerts` |
| P47 | **Live run** (local lake, ~25 min): finalized delays median +65 s (p10–p90 −41 to +390 s), only 12% exactly 0 vs 82% in a single snapshot; STM's 0–5 min predictions off by 38 s on average; speed layer 302 buses, 830 alert records. | Analysis, CLAUDE.md |

### Phase F: AWS setup (P50–P53)

| Prompt | What happened | Resulting decision or file |
|---|---|---|
| P50 | Read-only inventory through `aws-mcp`: project 008638004445, new AWS experience, Free plan ($120 credits), us-east-2; budget $10/month with alerts; Anuli's tables Alerts, RouteSummary and Anomalies (old `detected_at` key); `transit-project-ec2-role` with SSM access only; cost allocation tags not accessible ("linked account"). All services the pipeline needs are on the Free plan list. | CLAUDE.md status and open questions |
| P51 | **Christian chose**: create everything; AWS help level High. Created and read back: S3 `stm-transit-008638004445` (public access blocked, SSE-S3, lifecycle raw 3 d / curated 35 d, tags); five missing tables, Anomalies recreated with `sk` (scan confirmed empty first), TTL on LiveState / Anomalies / Alerts, tags on all eight; inline `TransitPipelineAccess` on the EC2 role (bucket, eight tables item-level, `/transit/stm/*` parameter, logs, one metrics namespace). GTFS archive uploaded with the loader; poller run against S3. | AWS resources; `requirements-dev.txt` (`botocore[crt]` for aws login) |
| P53 | Parameter Store SecureString vs Secrets Manager: SecureString (free, KMS-encrypted, IAM-scoped, rotation impossible for an STM key, already wired in). Caveat: the course says "secret manager"; justify in the report or ask the TA. Christian created `/transit/stm/api_key` himself; the poller's SSM path was verified. | Poller README (Git Bash path note) |

## Human verification

| What | How it was verified | By |
|---|---|---|
| Phase A doc edits, `inspect_pb.py` | Diff reviewed and manually verified (Oct 16) | Christian |
| `.env` is ignored | `git status --short --ignored` lists `.env` under `!!` | AI |
| GTFS manifest values | SHA-256, size and `feed_info` read from the zip with Python | AI; **human check pending** |
| `transit_core` | 72 pytest tests pass (synthetic cases with hand-computed values, the real fixtures, moto for AWS); real-data runs against the full GTFS (delays, live state, alerts) | AI; **Christian's review pending** |
| UML data model | Edited as text; not rendered (no PlantUML jar on this machine) | **Render and review pending** |
| Pipeline code (poller, loader, batch, streaming) | 100 pytest tests (AI-run), incl. Spark == transit_core parity; live STM runs to a local lake and to S3 | AI; **Christian's review pending (PR #2)** |
| AWS resources | Each resource read back through the AWS API after creation (keys, TTL, tags, lifecycle, policy) | AI; SSM key created by Christian |
| Measurements (compression, i3 change rate, live delays) | Computed by the AI from live STM data | AI; i3 needs a daytime re-check |

### New findings from the real fixtures (Phase A)

- **Trip updates:** 1,105 entities, 32,111 stop updates; 85 trips `CANCELED`; 914 stops `SKIPPED`, 22 `NO_DATA`.
- **Unknown field:** every trip-update `FeedEntity` carries field 9000, `<trip_id>_siri_xml` (STM extension).
- **Vehicle positions:** 438 vehicles, no unknown fields; also `congestion_level` and `wheelchair_accessible`.

## Corrections and pushback

- The AI's first summary said it had found inconsistencies but didn't list them before Christian asked it to fix
  them. They are listed above.
- **Christian:** no new documentation files; update existing ones. (`contracts/README.md` and
  `spark/static_gtfs/gtfs_versions.md` were created before this rule.)
- **Christian:** the AI suggested freezing the DynamoDB tables with Jeff first; Christian decided the UML data
  model is the schema and that he designs first, then gives it to Jeff.
- **Christian's proposal** for the reliability score (successful / total events) was adopted.
- The AI corrected its own S1 design: "local midnight" → "noon minus 12 h" (DST), and the reason behind D5.
- The AI first branched `transit_core` from `main`, then moved it onto `docs/gtfs-findings` because both edit
  the same lines of `CLAUDE.md`.
- Commit messages carry no AI trailers (Christian's instruction).
- The ECC GateGuard hook asked the AI to state facts before shell commands and new files; no edits were lost.
- The AI changed two of its own earlier designs: ~10-min raw batches → 60 s (streaming freshness), and one
  retry after midnight → hourly probe after HTTP 400.
- The AI flagged the DynamoDB write cost of Baselines; granularity is a pending decision for Christian.
- Anuli's empty Anomalies table had the old key; recreated with Christian's approval. The first script crashed
  right after the delete (sandbox limitation) and was re-run; nothing was lost.
- Local Spark on Windows needed pyspark 3.5.9 (3.5.3 crashes on Python 3.13), setuptools, explicit file lists
  instead of directory listing (no winutils) and PYTHONPATH for the Python workers.
- The AI does not enter API keys into AWS; Christian created the SSM parameter.

## Outputs

Commits: cf24f2a, 18855fb (doc fixes, ownership, CODEOWNERS), 33b19dd (GTFS manifest), d80a672 (GTFS findings,
branch `docs/gtfs-findings`), e0a192f, 073d2a8, 42c9ff4 and this log (`transit_core`, branch
`feat/transit-core-v0`, merged as PR #1), 323a03a, 6d4549c and this log (pipeline and AWS setup, branch
`feat/pipeline`, PR #2). See [`../traceability.md`](../traceability.md) (session S2).

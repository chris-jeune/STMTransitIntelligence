# Transit Reliability Intelligence API — Project Context

COEN 6313 (Programming on Cloud), Concordia, Fall 2026. Team AJC, group project.
Option A (own service), Theme 2 (Big Data Analysis). Current milestone: **D3 progress report (Week 6)**.

## What the service does

Turns Montréal STM transit data (static GTFS, GTFS-Realtime, i3 service-status API) into reliability
intelligence served through one REST API: route reliability score, stop-level reliability, cancellation
rates, historical trends, anomaly detection, disruption propagation.
Problem: STM publishes raw operational data with no reliability/delay intelligence and no history; every
developer would have to rebuild ingestion, storage and metrics. Source: https://www.stm.info/en/about/developers

## Course requirements that constrain the design (from the project description)

1. Cloud platform + a platform-specific feature (we use AWS: S3, DynamoDB).
2. Design and document the data model.
3. NoSQL data store (DynamoDB).
4. One component built twice: **v1 microservice** and **v2 AI agent**, behind a strangler-pattern facade
   that canaries traffic. **Both must expose the same API so a client cannot tell which served a request.**
   v2 must use a model to *decide how to handle the request* (select/call tools). A v2 that only rephrases
   v1 output does not count.
5. Cost monitoring: **set a budget with alert thresholds before the first deployment**; **tag resources so
   v1 and v2 costs are separable**; record model usage (tokens / calls) per v2 request; report cost per
   request and total cost of v1 and v2.
6. Source on GitHub. **Never commit keys.** Store model/API keys in a secret manager.
- Option A interface must be defined on **SwaggerHub** (OpenAPI), service reachable on the Internet, RESTful.
- Extra feature (pick one): we pick **Docker + CI/CD (GitHub Actions)**.
- "Vibe coding": AI-assisted development must be documented with reproducible artifacts (prompts, skills,
  model/vendor config) in GitHub → keep an `ai-docs/` folder.

### Canary rules
- Define a criteria table **before** starting: metric | how measured | threshold | action.
- Required metrics (v2 vs v1, same load): availability (5xx + timeouts), p95 latency, correctness/data
  consistency (checked against v1 response or schema/data rules — error rate alone is insufficient), cost
  per request incl. model usage.
- At least 3 steps before full promotion (we use 10% → 25% → 50% → 100%), same load for a fixed duration
  per step. Any violation → route all traffic back to v1.
- Final demo must show **one promotion step and one rollback** (e.g., fault injection in v2).
- Metrics on a dashboard (CloudWatch).

### Deliverables
- D3 (Week 6, 3-min talk + slides `D3-[GroupID].pdf`): title/theme, main function, architecture (UML:
  structure, interaction, deployment), technologies + progress, cost monitoring (budget, thresholds,
  breakdown so far), status of v1/v2 + canary criteria table, issues and how overcome, what's left,
  are goals the same.
- D4 (Week 12): 15-min presentation + live demo (canary step + rollback), IEEE report 5–8 pages, source zip.

## Architecture decisions (current)

| Concern | Decision | Why |
|---|---|---|
| Cloud | AWS, **us-east-2** (Ohio), new AWS experience, Free plan | The project is locked to one Region (assigned from the contact address); ca-central-1 is not possible. All services we use verified there Oct 22, 2026 |
| Pipeline compute | **One EC2 instance (~8 GB RAM), Docker** running poller, Spark streaming, Spark batch, CloudWatch agent | Spark Structured Streaming is a long-running JVM process; doesn't fit Lambda |
| v1 / v2 compute | **Two separate AWS Lambda functions** (FastAPI + Mangum), tagged `version=v1` / `version=v2` | Cost separation by tag is required; can't split one shared EC2 by tag. Lambda free tier covers traffic; per-function CloudWatch metrics |
| Facade / canary | **Amazon API Gateway REST API** stage canary settings | Weighted routing in an API gateway is explicitly allowed; canary is a REST API (not HTTP API) feature |
| Big Data | **PySpark**, local mode on EC2 (no EMR/Glue) | Same code would run on EMR later |
| Processing pattern | **Lambda architecture** (the pattern, not AWS Lambda): speed layer = Spark Structured Streaming, 5-min micro-batches over a local copy of raw/ (never S3: ~$25/day in requests at 1 min); batch layer = hourly PySpark job | Live metrics stale within a minute; baselines barely change per poll and anomaly detection needs a stable baseline |
| Operational store | **DynamoDB** (on-demand) | Key lookups for the API |
| History | **S3 data lake** (raw/curated/static) with tiered retention (raw 2 d, curated 63 d) | Bulk scans by Spark; DynamoDB scans are slow and charged per item; millions of writes/day otherwise. (Alternative: EC2 EBS disk — fewer services but history tied to one instance) |
| LLM for v2 | **Qwen3-0.6B (GGUF) inside the v2 Lambda image** (llama-cpp-python), chooses the tools itself | $0 per token, no third party, no key; Bedrock / OpenRouter left open (see notes below) |
| Secrets | SSM Parameter Store (STM key, LLM key) | |
| Monitoring | CloudWatch (dashboard + alarms) | |
| CI/CD | GitHub Actions; Docker | Extra feature |
| PM | GitHub Issues / Projects / milestones / PR reviews; Discord | |

Rejected / changed:
- **AWS App Runner**: stopped accepting new customers April 30, 2026 — not usable.
- **v1/v2 on the shared EC2**: replaced by Lambda because of the cost-tagging requirement.
- Pure hourly batch: replaced by streaming + batch.

### LLM options for v2
- **Bedrock**: AWS-managed model access with tool calling, pay per token; no always-free tier; AWS credits
  can pay for it. Keeps everything in one cloud.
- **OpenRouter** free models (`:free`): $0/token, limits 20 req/min; 50 req/day if never bought credits,
  **1,000/day after a one-time $10 purchase**. An agent uses ~2–4 LLM calls per user request, so the $10 is
  effectively required for a meaningful canary. Free model list rotates; use fallback model list; verify
  tool-calling support before choosing. Prompts go to a third party (fine for public STM data).
- Lambda is NOT a replacement for an LLM (it's compute). Self-hosting a model on the EC2 box would compete
  with Spark for RAM — avoid.

### AWS cost notes (verify on aws.amazon.com/free)
- Accounts created after July 15, 2025: Free plan, $100 credits (up to $200 via onboarding tasks), up to
  6 months; always-free monthly limits don't consume credits.
- Lambda, DynamoDB (25 GB), CloudWatch basic limits, S3 small usage: free. API Gateway: 1M REST calls/month
  for 12 months. EC2 and Bedrock: paid from credits. Public IPv4: ~$0.005/h. **Stop the EC2 instance when idle.**
- Day one: AWS Budget with alerts (e.g., 50/80/100%), activate cost allocation tags (`component`, `version`)
  in Billing (they only appear in Cost Explorer after activation), IAM user with MFA (don't use root).
- **Our project (since Nov 2026): account 727843826233** (CLI profile `stm2`), new AWS experience, Free plan,
  $139.61 credits on Nov 23, plan expires May 16, 2027. The first project (008638004445, Oct 22) was closed when its
  credits ran out; what follows was checked there. EC2, Lambda, API Gateway, DynamoDB, S3, SSM, CloudWatch, Budgets and
  Bedrock are all in the Free plan service list and answer in us-east-2. Free-plan SCP blocks Spot instances,
  capacity blocks, Glacier/Deep Archive storage classes; EMR and Kinesis need the Paid plan (we use neither).
  EC2 free-tier-eligible types include `m7i-flex.large` (8 GiB, 2 vCPU) → our pipeline box.
  Bedrock: Amazon Nova callable now; Anthropic models authorized but the model agreement is not yet accepted.
  Budgets: stack `transit-budget` (`transit-monthly` $15 with alerts at 50/80/100% actual and 100% forecast,
  `transit-daily` $2, anomaly monitor at $3); the console budget "COEN 6313 Project" was deleted Nov 23. Billing, spend limits and invoices are in AWS Settings, not the Billing console.

## Components

1. **Poller** (`services/poller/stm_poller`, Python container, EC2): polls trip updates + vehicle positions
   every 30 s, back to back, and i3 every 15 min (~5,860 req/day of the 10,000 quota), skips unchanged
   snapshots, writes raw batches every **60 s** to a local folder on the same EC2 (`SINK=both`, `LOCAL_DIR`)
   that the streaming job reads, and the same 60-s batches to S3 (~130k PUTs/month ≈ $0.65; S3 is at most a
   minute behind, so a crash loses at most a minute of history). `S3_BATCH_SECONDS` can buffer S3 uploads
   (e.g. 1800) but is off: it saves ~$0.60/month. Hourly `curate` runs at :05 past the hour. Quota counter persisted; 429 → back off 30/60/120 s; 400 → stop, probe hourly.
   Does nothing else. Spark has no HTTP source, so the poller lands files that Spark reads.
2. **Static GTFS loader** (`spark/static_gtfs/static_loader.py`): **daily**, hashes the STM zip, stores every
   new version under `static/gtfs_version=<v>/` (zip + manifest + Parquet), indexes them in
   `static/versions.json`, never overwrites. Needed because delay = predicted − scheduled.
3. **Spark Structured Streaming** (`spark/streaming/streaming_job.py`, speed layer): file stream over the
   poller's **local** copy of raw/, 5-min trigger, checkpoint on local disk, processed local files deleted.
   On S3 the same job cost ~4 M requests (~$25) a day: a file stream lists its whole source tree every
   trigger and writes several checkpoint files per batch. foreachBatch → `SpeedLayer.process` (plain Python): LiveState, Anomalies
   (robust z vs Baselines), Alerts (new + resolved). `replay` mode runs a local lake without Spark.
4. **PySpark batch** (`spark/batch/batch_job.py`): `curate` **hourly** (raw → curated Parquet for the previous
   UTC hour: stop observations finalized in that hour, prediction errors, vehicle occupancy; idempotent) and
   `aggregate` **weekly** (curated → Baselines, SegmentDelays, Crowding, PredictionAccuracy, RouteSummary in
   DynamoDB). Spark groups rows and calls `transit_core`, so numbers equal v1/v2 (tests assert parity).
   `spark/batch/batch_schedule.py` (the `batch-schedule` container) runs the static loader daily (09:00 UTC),
   `curate` at :05 for every hour not yet curated (up to 47 back) and `aggregate` Mondays 07:00 UTC, one job
   at a time, progress in `/opt/stm/schedule_state.json`.
5. **`transit_core`** shared library: GTFS parsing, schemas, S3/DynamoDB access, **metric formulas**.
   v1 calls these directly; v2's agent tools wrap the same functions → identical numbers → canary
   correctness check is meaningful.
6. **API v1** (FastAPI on Lambda): deterministic; reads DynamoDB only; fills `explanation` from a template.
7. **API v2 agent** (FastAPI on Lambda): same OpenAPI contract; LLM selects tools (route_reliability,
   anomalies, live_status, weather?, i3 alerts), loops until final answer (max N steps), numeric fields
   copied from tool results (not LLM text), response validated against schema; logs llm_calls, tokens, cost.
   Needs a **fault-injection switch** (env var: added delay / forced errors) for the rollback demo.
8. **Infra**: docker-compose (EC2 + local dev with DynamoDB Local + MinIO), API Gateway canary config,
   CloudWatch agent/dashboard/alarms, GitHub Actions, load generator (Locust or k6).

## Data contracts

### S3 layout
- `raw/feed={trip_updates|vehicle_positions|i3}/date=YYYY-MM-DD/hour=HH/<first>-<last>.jsonl.gz` — immutable
  60-s batches; **S3 lifecycle: delete after 2 days** (bronze). Hours are **UTC** (no duplicate hour at DST).
  Each line: `{"feed", "fetched_at", "payload_b64"}` with the unchanged response; Spark reads it with
  `spark.read.json`. Code: `transit_core.s3`. Measured: base64 costs ~30% over plain gzip (trip updates
  397 KB vs 300 KB per snapshot) → ~1.2 GB/day, ~2.4 GB for 2 days (with curated, under S3's 5 GB free tier).
- `curated/{stop_observations|prediction_errors|vehicle_occupancy}/date=YYYY-MM-DD/hour=HH/` — Parquet,
  UTC hour of curation; **delete after 63 days** (silver): the 56-day baseline window + a week for the weekly
  aggregate. ~0.7 MB/hour measured at night → roughly 1–2 GB.
- Gold = DynamoDB aggregates, kept permanently. Pattern: tiered retention with rollups (medallion).
- `static/gtfs_version=<v>/` — gtfs_stm.zip, manifest.json, <table>.parquet; `static/versions.json` index.

### Curated `StopObservation` (one row per trip × stop, after dedup)
start_date (service day from GTFS-RT), trip_id, route_id, stop_id, stop_sequence, scheduled_arrival,
final_predicted_arrival, delay_s, schedule_relationship (cancelled/skipped → cancellation rate), weekday, hour.

**Key subtlety:** each poll gives a new *prediction* for upcoming stops. The meaningful delay is the
**last prediction before the vehicle passed the stop**. Do not average all predictions.

### DynamoDB tables (keys designed from API queries)
Code: `transit_core.dynamo` (records ↔ items, batch put, get, query by route). Composite sort keys are stored
in attribute `sk`; table names = `TABLE_PREFIX` env var + name. None / empty values are omitted from items.
- **LiveState** — PK `route_id`, SK `vehicle_id`; trip_id, current_stop_id, delay_s, status, occupancy_status,
  latitude, longitude, bearing, updated_at, ttl (updated_at + 10 min). Positions > 2 min old are dropped.
  delay_s = delay at the first trip-update stop with stop_sequence ≥ the vehicle's current_stop_sequence
  (the two feeds are fetched seconds apart, so the bus may be 1–2 stops behind its trip update); null for
  vehicles without a trip update (~12% in the fixture). Fetch both feeds back to back each poll.
- **Baselines** — PK `route_id`, SK `stop_id#weekday#hour`; on_time_pct, mean_delay_s, p50_delay_s,
  p90_delay_s, mad_delay_s, cancel_rate, headway_cv, bunching_pct, excess_wait_s, sample_count, window
  (last 56 days, `--window-days`), computed_at. Headway fields: gaps between consecutive buses vs scheduled gaps;
  bunched = gap < 25% of scheduled; excess wait = actual − scheduled average wait, sum(h²)/(2·sum(h)).
  Granularity stays weekday × hour (~1.2–1.7 M cells at full history), **rewritten weekly** (~$1/run on-demand).
  Each row also stores its **anomaly reference** (anomaly_p50_s, anomaly_mad_s, anomaly_sample_count,
  anomaly_scope): the cell itself if it has ≥ 30 samples, else the same hour pooled over the day type
  (weekday / saturday / sunday), else the day type's period (night 0–6, am_peak 6–9, midday 9–15,
  pm_peak 15–19, evening 19–24). From the timetable: with 28 days, 36% of cells use their own stats, 43%
  the hour pool, 20% the period pool, 0.3% none; with 56 days 88% / 8% / 4% / 0.1%.
- **Anomalies** — PK `route_id`, SK `detected_at#stop_id` (several stops can flag in the same minute); stop_id, observed_delay_s, baseline_delay_s, z_score, ttl, baseline_scope.
  z_score is **robust**: 0.6745 × (observed − p50) / max(MAD, 30 s) against the Baselines row's anomaly reference
  (`metrics.anomaly_reference`), flagged at |z| ≥ 3.5; no check when no level reaches 30 samples. Median/MAD instead of mean/std because delays are skewed and have extreme outliers;
  the MAD floor stops near-always-on-time stops from flagging tiny delays. Thresholds to tune on real history.
- **SegmentDelays** — PK `route_id`, SK `direction_id#from_stop_id#to_stop_id#weekday#hour`; mean/p50/p90
  delay_change_s (delay gained between adjacent stops: delay propagation), sample_count, window, computed_at.
- **Crowding** — PK `route_id`, SK `direction_id#weekday#hour`; crowded_pct (STANDING_ROOM_ONLY or worse),
  occupancy_pct map, sample_count, window, computed_at. From vehicle positions ≤ 2 min old.
- **PredictionAccuracy** — PK `route_id`, SK `horizon` (minutes ahead, e.g. `05-10`); mean_abs_error_s,
  p90_abs_error_s, bias_s of STM's predictions vs the final prediction (proxy for actual), sample_count,
  window, computed_at.
- **RouteSummary** — PK `route_id`; reliability_score, on_time_pct_7d, cancel_rate_7d, trend, computed_at.
  All over the last 7 days. trend: this week's reliability vs the week before, > +2 points improving,
  < −2 worsening, else stable; null when either week has < 100 stop visits (`metrics.route_summaries`).
  (So `GET /routes/{id}/reliability` is one key lookup.) reliability_score = % of observed scheduled stop
  visits served on time; late, early, skipped and cancelled visits fail. No weights; depends on the
  on-time window; harsher than rider experience on very frequent routes (headway fields cover that).
- **Alerts** — PK `route_short_name`, SK `alert_key` (hash of route+direction+stops+start+French text);
  direction_id (via directions.txt), stop_ids (from stop_code), cause (parsed from French), texts, start, end, status, ttl.
  One record per route (a few alerts name several routes). cause ∈ construction | unplanned | road_conditions |
  special_event | null (keyword rules on accent-folded French). Resolved = missing from the next snapshot;
  ttl = last seen + 7 days. Poller skips unchanged i3 snapshots by hashing `alerts` only (header changes every call).
- **RequestLog** — PK `request_id`; version, endpoint, latency_ms, status_code, llm_calls, tokens_in,
  tokens_out, cost_usd, created_at, ttl. (Cost per request + correctness evidence.)

### API contract
`contracts/openapi.yaml` (0.3.0), designed on SwaggerHub. **Every response field exists in both v1 and v2**
(e.g., v1 must also return `explanation`). Endpoints are defined once in `contracts/endpoints.py`:

| Endpoint | Table | Response |
|---|---|---|
| `GET /routes/{route_id}/reliability` | RouteSummary, Alerts, Anomalies, LiveState, Crowding, PredictionAccuracy | `ReliabilityResponse` |
| `GET /routes/{route_id}/live` | LiveState | `LiveResponse` (200 with an empty list when no bus is in service) |
| `GET /routes/{route_id}/stops/{stop_id}/reliability` | Baselines | `StopReliabilityResponse` |
| `GET /routes/{route_id}/segments` | SegmentDelays | `SegmentDelaysResponse` (top 10, sample-weighted) |
| `GET /routes/{route_id}/crowding` | Crowding | `CrowdingResponse` |
| `GET /routes/{route_id}/prediction-accuracy` | PredictionAccuracy | `PredictionAccuracyResponse` |

RequestLog is not served: each item names the version that answered. In v2 each endpoint is an agent task
(question, offered tools, required tool), still at most 4 model calls. The canary compares live fields only
when v1 and v2 read the same LiveState snapshot (`live_updated_at` / `updated_at`).

### On-time definition (team decision, document it)
Proposal: between 1 min early and 5 min late. Agencies differ — flag explicitly in report.

## STM data facts (verified Oct 14, 2026; static GTFS Oct 16 — details in docs/stm-data-analysis.md)
- Endpoints (header `apikey`; shared client secret is unused):
  - `https://api.stm.info/pub/od/gtfs-rt/ic/v2/tripUpdates` (protobuf, ~1 MB, refresh ~10–20 s)
  - `https://api.stm.info/pub/od/gtfs-rt/ic/v2/vehiclePositions` (protobuf, ~43 KB, refresh 20 s)
  - `https://api.stm.info/pub/od/i3/v2/messages/etatservice` (JSON, ~738 KB, cache max-age 15 s)
  - Static: `https://www.stm.info/sites/default/files/gtfs/gtfs_stm.zip` (public)
- Quota: 10 req/s and **10,000 req/day per account across all APIs**. HTTP 400 = own quota exhausted
  (stop until next day); HTTP 429 = API global limit (back off, retry).
- Trip updates give absolute `arrival.time` only (**`arrival.delay` never present**), plus `start_date`,
  `stop_sequence`, `stop_id`, explicit `CANCELED` trips / `SKIPPED` stops. Passed stops drop out of the feed.
- Delay = predicted − (noon minus 12 h of `start_date`, America/Montreal, + stop_times seconds; equals
  local midnight except on DST days, e.g. Nov 1, 2026). Keep the last prediction per
  (trip_id, start_date, stop_sequence). Join static on (trip_id, stop_sequence).
- Metro is timetabled in static GTFS (4 routes, 13,824 trips) but **absent from GTFS-RT** → no predictions →
  reliability metrics are **buses only**; metro via i3.
- Static join: `route_id` = `route_short_name` (all 210 routes); ~99.5% of realtime trip_ids are in trips.txt.
  `directions.txt` maps (route_id, direction_id) → Est/Ouest/Nord/Sud (+ EAST/WEST/... legacy) → use it to
  map i3's E/W/N/S to direction_id.
- Cancellations counted only from explicit flags, never from trips missing in the feed.
- Vehicle positions: occupancy_status on all vehicles; drop positions older than 2 min.
- i3: cause/effect always null (cause only in French text), no alert ID, direction E/W/N/S,
  stops as stop_code, flat entity list, some English text null.
- GTFS versions: schedule changes Jan 5, Mar 23, Jun 15, Aug 24, Oct 26 (2026). A zip can span two periods
  (service_id prefix = period): `20261007130000_26N` is valid Aug 24, 2026 → Jan 3, 2027 (periods 26S + 26N).
  Versions overlap → join against the newest version valid on the service date. Only one previous version
  stays online (per STM) → archive every version; manifest in `spark/static_gtfs/gtfs_versions.md`.
- Static files actually in the zip: agency, calendar, calendar_dates, directions, feed_info, route_patterns,
  routes, shapes, stop_times, stops, translations, trips (no frequencies, no fare files).

## Canary criteria table (final, agreed Nov 23, 2026)

| Metric | How measured | Threshold | Action |
|---|---|---|---|
| Availability | v2 (5xx + timeouts) / v2 requests, CloudWatch | ≤ 2% | Route 100% to v1 |
| Latency | v2 p95 over the step, CloudWatch | ≤ 15 s (absolute; set Nov 23 after measuring v2: the local Qwen agent takes 5.5–9.4 s per request on Lambda CPU, v1 0.1 s; 15 s keeps room under the gateway's 29 s cut) | Route 100% to v1 |
| Correctness | % of v2 responses that pass schema validation and whose numeric fields equal v1's for the same request | ≥ 95% | Route 100% to v1 |
| Cost | (v2 compute + model usage) / v2 requests, vs v1 and budget | ≤ $0.01/request and total under budget | Route 100% to v1 |

Steps 10% → 25% → 50% → 100%, fixed load per step: 2 requests/s for 10 min (keeps v2 under its 20-concurrency
cap at 50%: ~1 req/s × 9 s).

## Repo layout

```
STMTransitIntelligence/
├── CLAUDE.md
├── README.md, .gitignore, .env.example, requirements-dev.txt
├── contracts/openapi.yaml
├── docs/uml/              # PlantUML sources; rendered PNG/SVG not committed yet (component, deployment,
│                          # datamodel, seqingestion, seqrequest)
├── docs/stm-data-analysis.md
├── scripts/               # stm_test_feed.py (9 STM requests), inspect_pb.py (no API calls)
├── ai-docs/               # prompts, skills, model/vendor config (course requirement)
├── libs/transit_core/
├── services/
│   ├── poller/
│   ├── api_v1/
│   └── api_v2_agent/
├── spark/
│   ├── streaming/
│   ├── batch/
│   └── static_gtfs/
├── infra/                 # docker-compose, API Gateway + CloudWatch config
├── loadtest/              # Locust/k6
├── tests/fixtures/        # real STM snapshots; develop against these, not the live API
└── .github/workflows/
```
Every folder has a README describing its contents and owner.

## Build order
1. Contracts: OpenAPI spec, DynamoDB tables, S3 layout (above).
2. **Poller deployed ASAP** — baselines need weeks of history and history only accumulates in real time.
3. Static GTFS loader + batch job.
4. v1 API on real baselines.
5. Streaming job.
6. v2 agent (reuse v1 functions as tools).
7. API Gateway canary + CloudWatch dashboard/alarms + load test + fault injection.

## Status (Nov 23, 2026)
- **AWS project 727843826233** (us-east-2, profile `stm2`). Live stacks:
  - `transit-shared`: VPC, 9 `transit-` DynamoDB tables (deletion protection), bucket `transit-data-727843826233`
    with lifecycle rules (raw 2 d, curated 63 d, deploy 30 d, aborted uploads 1 d) and an HTTPS-only policy.
  - `transit-ecr`: poller, spark, api-v1, api-v2 repos, 3 images kept per repo.
  - `transit-streaming`: EC2 `i-0382a85b19dc575cd` (m7i-flex.large) **running**: poller writing (the SSM STM key
    was rejected with HTTP 400 on Nov 19; replaced Nov 23), streaming, and `batch-schedule` (added to
    `/opt/stm/compose.yaml`; first weekly aggregate Nov 30 07:00 UTC). The stack is behind main: an update would
    replace the instance (AMI parameter), so it is left as is.
  - `transit-lambdas`: `transit-api-v1` (zip, python3.12) and `transit-api-v2` (image, 3008 MB, reserved
    concurrency 20).
  - `transit-api`: REST API `ltrmgs83c4`, stage `prod`
    (https://ltrmgs83c4.execute-api.us-east-2.amazonaws.com/prod). The contract's six `GET` routes (above; before 0.3.0 only reliability),
    API key required (`x-api-key`), usage plan 10 rps / burst 20 / 20,000 a day, CORS. Dashboard
    `transit-canary`, alarms v2 errors > 2% and v2 p95 > 15 s.
  - `transit-budget` (see cost notes), `transit-cd` (role `transit-cfn-deploy` + policy
    `transit-github-api-deploy` for IAM user `transit-github-deploy`, whose keys are the repo secrets).
- DynamoDB still holds the old project's export (Baselines 37,325, SegmentDelays 34,775, Crowding 1,117,
  PredictionAccuracy 798, RouteSummary 165) until the Nov 30 aggregate rewrites it from new history.
- Old project 008638004445: closed (credits ran out); only its DynamoDB data was exported.
- Local `data/` (gitignored): ~4.5 h of raw feeds (Oct 22–23 UTC), 5 curated hours, static GTFS `20261007130000_26N`.
- Merged #1–#22; every merged branch deleted (only `main` left). CD: `deploy-images.yml` (pipeline images → EC2
  over SSM), `deploy-api.yml` (tests, v1 zip, v2 image tested before push, deploy, smoke test), `v2-eval.yml`
  (runs the real model on v2 pull requests).
- **v2**: Qwen3-0.6B picks its tools: each step is one JSON action (a remaining tool, or finish with an
  explanation) constrained by a JSON schema; finish only after `route_reliability`. 5.5–9.4 s per request on
  Lambda (v1 ~0.1 s), cold start ~10 s, ~$0.0004 per request.
- Canary criteria final (table below). First promotion run Nov 23 at 2 req/s: 10% passed (p95 14.5 s,
  correctness 100%, $0.00043/request); p95 is close to the 15 s limit.
- **Oct 29 cost incident (old project):** Oct 25–29 the stack used $103.83 of credits: S3 requests from the
  streaming job reading S3 (~$25/day; fixed in #6), v2 SnapStart cache ($1.53/day), EC2 ($2.42/day).
- Left:
  - Finish the canary promotion and run the rollback demo (`canary.py fault on`, run, `fault off`); record
    the numbers for the report.
  - SwaggerHub: check the imported spec has `servers` and the API-key scheme, make it public.
  - Give the PoD and lecturer access to the private repo (only the three of us are collaborators).
  - Contract: `active_alerts` / `recent_anomalies` aren't marked required in OpenAPI (2 xfail tests).
  - v1/v2 cost split: cost allocation tags are unavailable (see open questions); cost per request comes from
    RequestLog and CloudWatch.
  - D4 (Week 12): 15-min talk + live demo (one canary step, one rollback), backup video, IEEE report 5–8
    pages, source zip, ai-docs logs.

## Open questions / assumptions
- LLM provider: v2 runs Qwen3-0.6B locally in its Lambda; Bedrock / OpenRouter not chosen.
- **Cost allocation tags unavailable (decision needed):** `ListCostAllocationTags` fails with "Linked account
  doesn't have access to cost allocation tags" — the project is a member of an AWS-managed organization, and
  tag activation is not among the Billing features listed for the new experience. So `version=v1/v2` tags
  can be applied but won't split costs in Cost Explorer or budget filters. Unverified whether "activate
  advanced AWS features" unlocks them. The course requires separable v1/v2 costs → need another route.
- Snapshot volume measured on one evening sample only; gzip ratio measured (see S3 layout); silver size not yet.
- **Baselines granularity (decided Oct 23):** keep weekday × hour, rewrite weekly (~$1/run on-demand, ~$4/month
  at full history; SegmentDelays similar), anomalies via the pooled fallback (see Baselines). A free-tier
  variant (day type × period, provisioned 25/25) is in `git stash` ("free-tier plan, Oct 22"), not applied.
- Local Spark on Windows: pyspark 3.5.9 (3.5.3 crashes on Python 3.13), setuptools for distutils, no
  winutils → jobs list local files themselves and `--writer pyarrow` writes curated data. EC2 (Linux) is unaffected.
- Team size unknown in detail; course groups are 3–4.
- EC2 single instance = single point of failure (acceptable for course; be ready to answer).
- API Gateway → Lambda integration needs no public IP; if anything on EC2 must be reachable, use an Elastic IP.
- Spark reading S3 needs `hadoop-aws` + matching AWS SDK jar and an IAM instance role (no keys in code).
- i3 change rate measured Oct 21 (one evening hour): content changes exactly on the quarter hour → poll
  15 min, 1 min after each quarter hour (`I3_OFFSET_S`). Re-check in daytime.

## Slides
`Transit-Reliability-Intelligence-API-Final.pptx` (D2 deck, 10 slides, pptxgenjs). Slide 6 still shows
v1/v2 on EC2 → update to Lambda for D3. D3 deck should add: UML diagrams, cost monitoring
(budget/thresholds/breakdown), v1/v2 status, criteria table, issues (App Runner closed → EC2;
batch-only → streaming + batch; cost tagging → Lambda for v1/v2), what's left.

## Preferences
- Flag assumptions explicitly.
- Explain the reasoning behind design choices, not just the steps.
- I like to propose my own approach first before being offered alternatives.

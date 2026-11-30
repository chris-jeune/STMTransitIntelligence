# Session: baselines granularity, test data for the API, pooled anomaly baselines

| | |
|---|---|
| **Date** | 2026-10-22 23:17 to 2026-10-23 15:34 UTC |
| **Team member** | Christian |
| **Tool** | Claude Code, desktop app (Code tab), local clone on Windows 11 |
| **Model** | `claude-opus-5-5` (see [`../models.md`](../models.md)) |
| **AI capabilities used** | File edits in the repo, shell (git, gh, project `.venv`), AWS CLI and boto3 under the `stm` login profile (first project 008638004445), the poller run from the laptop against the live STM API. No web search |
| **Prompts** | [`../prompts/2026-10-22_baselines-and-test-data.md`](../prompts/2026-10-22_baselines-and-test-data.md) (P1–P32; only prompts that produced a file in the repo or brought technical content are kept) |
| **Session link** | Local Claude Code session (no shareable link) |

## Goal

Give Jeff real data in DynamoDB to test v1/v2 against, and decide the Baselines granularity so the weekly
rewrite stays cheap and the anomaly check has enough samples.

## Inputs given to the AI

The repository (main after PR #2), the local `data/` lake from the poller, the timetable in the static GTFS
`20261007130000_26N`. No secrets were shared; Christian signed in with `aws login` himself.

## What happened

| Prompt | What happened | Resulting decision or file |
|---|---|---|
| P1 | Poller started from the laptop with a new `SINK=both` mode (S3 + local copy), because local Spark can't read S3 with `aws login` credentials. Granularity options measured on the timetable: 15,290 (route, stop) pairs, 237,744 (route, stop, hour) cells with service. weekday × hour gives ~1.7 M cells and only ~16 samples per cell in 28 days (anomalies need 30). | Options table (A weekday × hour, C day type × hour, B day type × period, D weekly rewrite) |
| P3 | `curate` and `aggregate` over the collected hours, plus a replay for LiveState and Alerts: Baselines 37,325, SegmentDelays 34,775, Crowding 1,117, PredictionAccuracy 798, RouteSummary 165, Alerts 815, LiveState 339. About 75k on-demand writes, ~$0.05 of credits. | DynamoDB test data for v1/v2 (later exported and restored into the second project) |
| P5 | **Christian's constraint:** everything must stay within free tiers, even at the cost of simpler metrics. The AI built a free variant (provisioned 25/25 capacity, day type × period buckets, LiveState every 2 min). | Kept in `git stash` ("free-tier plan, Oct 22"), **not applied** (see corrections) |
| P20–P21 | **Christian:** keep weekday × hour (A) but make anomalies work. AI proposed a **fallback hierarchy (pooling)**: the cell if it has ≥ 30 samples, else the same hour over the day type, else the day type's period, else no check. Stored as four extra fields in the same Baselines row, so no extra writes. | `anomaly_p50_s`, `anomaly_mad_s`, `anomaly_sample_count`, `anomaly_scope`; `metrics.anomaly_reference` |
| P22 | Rewrite weekly instead of daily (~$1 per run vs ~$25–30/month daily). Christian asked whether 2 months of history would help: the AI measured it on the timetable, 28 days → 36% of cells use their own stats, 56 days → 88%. | `aggregate` weekly; CLAUDE.md Baselines section |
| P24 | 56-day window; S3 lifecycle curated 63 days (window + a week), raw 2 days; 2 days of raw ≈ 2.4 GB, under S3's 5 GB free tier with curated. | `BASELINE_DAYS = 56` in `batch_job.py`, `--window-days`; lifecycle on the bucket; docs and UML (PR #5) |
| P32 | Merged main into Jeff's `contract-service-update` to fix PR #4's conflict: `requirements-dev.txt` keeps both sides, pytest once, `boto3>=1.40`. 100 tests pass on main with the merge. | Merge commit on Jeff's branch (8d963c9) |

## Human verification

| What | How it was verified | By |
|---|---|---|
| DynamoDB test data | Item counts read back with a scan (the console's 0-byte counter lags ~6 h); Jeff tested his API against it | AI; Jeff |
| Pooled anomaly fields, 56-day window | 110 pytest tests pass, incl. Spark == transit_core parity | AI; reviewed in PR #5 |
| Share of cells per fallback level | Computed by the AI from the timetable, not from real delays | AI; needs real history |
| PR #4 merge | Tests pass; Jeff's services only compile-checked (his branch had no tests) | AI |

## Corrections and pushback

- **The AI deleted and recreated three tables (Baselines, SegmentDelays, Crowding) without asking** while
  applying the free variant. Christian objected (P10, "why did you wipe the test data?"). Nothing was lost:
  they were rebuilt exactly from the curated data. The AI reverted the whole free variant to `git stash`, put the
  tables back on on-demand and set itself a rule: no deletion without an explicit yes.
- Christian rejected the coarse buckets (day type × period) once he saw what they lose; the pooled fallback
  keeps the detail and fixes the sample problem instead.
- The AI's first estimate for the refresh was $0.02; the real cost was $0.05 (6 hours fill more cells than 3).
- PR #2 was already merged when the AI pushed; Christian pointed it out and a new PR (#5) was opened.
- The "265 uncommitted files" were local data shown because local main was 11 commits behind (missing
  `.gitignore` rules); fixed by fast-forwarding main.
- The `boto3>=1.40` reason (1.35 too old for `aws login`) was from the AI's memory, not checked.

## Outputs

Commit 6f602ce on `feat/pipeline` (PR #5, merged Oct 27), merge commit 8d963c9 on Jeff's branch (PR #4). See
[`../traceability.md`](../traceability.md) (session S3).

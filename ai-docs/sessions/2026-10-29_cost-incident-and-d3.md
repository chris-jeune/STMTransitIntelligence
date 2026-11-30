# Session: October cost incident, speed layer off S3, D3 deck

| | |
|---|---|
| **Date** | 2026-10-29, 13:44–15:11 UTC |
| **Team member** | Christian |
| **Tool** | Claude Code, desktop app (Code tab), local clone on Windows 11 |
| **Model** | `claude-opus-5-5` (see [`../models.md`](../models.md)) |
| **AI capabilities used** | File edits in the repo, shell (git, gh, project `.venv`), AWS CLI / boto3 under the `stm` profile (Cost Explorer, EC2, S3, SSM Run Command on the pipeline instance), Claude artifacts (the D3 deck). No web search |
| **Prompts** | [`../prompts/2026-10-29_cost-incident-and-d3.md`](../prompts/2026-10-29_cost-incident-and-d3.md) (P1–P17; only prompts that produced a file in the repo or brought technical content are kept) |
| **Session link** | Local Claude Code session (no shareable link) |

## Goal

Prepare D3, and find out why the first AWS project was burning through its credits.

## Inputs given to the AI

The repository (main at 4d63424), the AWS project through Christian's `aws login`, the D3 requirements from
CLAUDE.md. No secrets were shared.

## What happened

| Prompt | What happened | Resulting decision or file |
|---|---|---|
| P1 | **Cost incident found:** $103.83 of credits used in October, ~$30/day, $36.17 left. S3 Tier1 requests $77.55 (~$25/day, ~4–5 M requests/day), v2 Lambda SnapStart cache $1.53/day, EC2 $2.30/day. The S3 cost started Oct 25 with the EC2 launch. | CLAUDE.md "Oct 29 cost incident" note |
| P3 | EC2 stopped. Cause traced in the code: the Spark file stream listed all ~300 hour folders of `raw/` on S3 every 1-min trigger and kept its checkpoint on `s3a://` (PUT + COPY + DELETE per file). The poller's ~2,000 PUTs/day were not the cause. (Inference: S3 request metrics were off.) Options: (a) stream reads a local copy on the EC2 disk; (b) poller runs the speed layer itself. | Analysis given to Christian |
| P4 | Christian asked to slow the S3 writes. The AI showed with numbers that writes cost ~$0.01/day; the bill came from the stream's listings and checkpoints. SnapStart left to Jeff. | — |
| P5 | **Option a and a 5-min trigger.** Poller `SINK=both` (taken from the October stash) with atomic local writes; stream reads `--raw` (local) with a local checkpoint and `cleanSource=delete`; `stream()` refuses an S3 source or checkpoint; poller state on the shared `/opt/stm` volume. 114 tests pass. | `poller.py`, `streaming_job.py`, `compose.yaml`, UML, READMEs (PR #6) |
| P11, P14 | S3 uploads buffered: `S3_BATCH_SECONDS` (local copy still every 60 s). A later commit on the same PR put the S3 upload back to 60 s (S3 is then at most a minute behind; ~$0.65/month) and pruned the local copy. | `S3_BATCH_SECONDS` in the poller, off by default (PR #6) |
| P17 | Deployed the PR #6 commit to the EC2 box before merge (no CD yet), at Christian's request. First 5-min batch: LiveState 570 vehicles, 770 alerts; S3 `checkpoints/` untouched since the stop. | Running pipeline; backups on the box |

D3 deck: an 11-slide private Claude artifact with speaker notes (P7). It is not in the repository, so its
prompts are left out.

## Human verification

| What | How it was verified | By |
|---|---|---|
| Cost breakdown | Read from Cost Explorer by the AI; Christian checked the bill | AI; Christian |
| Stream on the local copy | Unit tests (114); first live batch on EC2 read back from DynamoDB and S3 | AI; PR #6 reviewed and merged by Anuli |
| Root cause of the S3 cost | Inference from timing and code; confirmed after the fix (S3 requests stopped) | AI |

## Corrections and pushback

- **Christian:** the AI changed the EC2 instance directly (code sent through S3, images built on the box)
  instead of pushing a branch for his PR and merge (P13). The AI listed every change made on the box, pushed the
  branch, and from then on deploys go through a merged PR (the next deploy, P17, was done only because
  Christian asked for it explicitly).
- Christian's idea to slow S3 writes would not have helped; the AI showed the numbers instead of doing it.
- The AI read "5 minutes a day" as a 5-minute trigger and said so.
- The budget alerts had gone only to Anuli's address, so nobody else saw the overrun; the D3 cost slide was
  corrected to the real thresholds.

## Outputs

Branch `feat/stream-local` (ef97b14, e6ebe2b and a later 60-s commit), merged as PR #6 on Nov 16. See
[`../traceability.md`](../traceability.md) (session S4).

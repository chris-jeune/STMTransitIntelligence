# Session: v2 local-LLM container path (Docker + llama-cpp-python)

| | |
|---|---|
| **Date** | 2026-10-22 |
| **Team member** | Jeff |
| **Tool** | Claude (desktop, chat) |
| **Model** | Claude |
| **AI capabilities used** | Read pasted files and build logs, write Python, Dockerfiles, PowerShell/CLI commands. No web access, no direct repo access, no AWS calls |
| **Prompts** | Ongoing chat session (not saved per-prompt) |
| **Session link** | No shareable link |

## Goal

Continue from the handoff brief: pick a v2 LLM backend, rewrite `agent.py` for it,
build a Lambda container image locally with Docker, and prepare for ECR push +
Lambda deploy. Session capped at Step 2 (local Docker build success).

## Inputs given to the AI

- Handoff brief from prior chat (`HANDOFF BRIEF — Transit Reliability Intelligence`).
- Current `agent.py` (OpenRouter version, openai SDK, tool-calling loop).
- "Files to change" status table from prior chat (Path A vs Path B comparison).
- First `docker build` log showing the failure.
- Confirmation that both `serverless.yml` files already had region updated to `us-east-2`.
- Confirmation that `requirements-dev.txt` is the only requirements file in the repo.
- Confirmation that `Llama-3.2-1B-Instruct-Q4_K_M.gguf` was downloaded manually into `services/api_v2_agent/`.

## What happened

| Topic | Outcome |
|---|---|
| AI limits disclosed | 1M-token context per chat, 384K max single response, no exchange cap, no cross-chat memory. Handoff brief is the intended mechanism to carry state. |
| Path decision | **Path B (local LLM in container image)** chosen to escape OpenRouter's 50 req/day cap. |
| Model decision | **Llama-3.2-1B-Instruct Q4_K_M** selected over Qwen3-0.6B for better instruction-following. Cold start cost (~15–25 s) accepted. |
| Model link supplied | `https://huggingface.co/bartowski/Llama-3.2-1B-Instruct-GGUF` — user downloaded manually. |
| `agent.py` rewrite | Full rewrite delivered. Kept public surface (`run_agent`, `AGENT_MOCK`, `TOOL_DEFS`, return dict shape) identical so `v2_main.py` needs no change. Swapped `openai.OpenAI` for a lazy singleton `llama_cpp.Llama`. Token accounting adapted to llama-cpp's usage dict. `cost_usd` forced to 0.0 (local inference has no per-token cost). |
| Dockerfile design | Two-stage build: (1) builder stage installs `cmake`, `gcc-c++`, `make`, `openblas-devel` and compiles `llama-cpp-python` with `CMAKE_ARGS="-DGGML_BLAS=ON -DGGML_BLAS_VENDOR=OpenBLAS"`; (2) runtime stage installs `openblas`, copies the compiled `llama_cpp` package, installs runtime requirements, copies code + GGUF to `/var/task/model.gguf`. |
| Build-context clarification | Explained that `COPY libs/` and `COPY contracts/` mean the build context must be the repo root, not `services/api_v2_agent/`. |
| Docker vs AWS clarification | Explained that `docker build` is 100% local — no AWS call, no repo knowledge. AWS enters only at `docker push` in Step 3. The `public.ecr.aws/lambda/python:3.12` base is a public read-only base, unrelated to the user's AWS account. |
| First build attempt | Failed at `[stage-1 5/10] COPY requirements.txt` — that file doesn't exist in the repo. Builder stage (llama-cpp-python compile) succeeded and is cached. |
| Dockerfile fix | Changed the runtime-stage `COPY requirements.txt` → `COPY requirements-dev.txt`, then filtered `llama-cpp-python` out of it with `grep -v` before `pip install`, so pip doesn't rebuild and overwrite the OpenBLAS-compiled package from the builder stage. |

## Problems hit and fixed

| # | Problem | Fix |
|---|---|---|
| 1 | `docker build` failed at `COPY requirements.txt` — file doesn't exist (only `requirements-dev.txt` present) | Dockerfile now copies `requirements-dev.txt`, filters `llama-cpp-python` out of it at runtime, and installs the rest. Builder-stage layers stay cached, so rebuild is fast. |

## Human verification

| What | How it was verified | By |
|---|---|---|
| Region already updated | User confirmed both `serverless.yml` files use `us-east-2` | User |
| GGUF downloaded | User confirmed `Llama-3.2-1B-Instruct-Q4_K_M.gguf` placed in `services/api_v2_agent/` | User |
| First `docker build` attempt | Ran in PowerShell; log shows stage-1 failure at requirements COPY | User |
| Docker Desktop installed and running | Confirmed by successful builder-stage compile | User |

## Corrections and pushback

- AI's prior session listed region fix as a TODO; user corrected that both `serverless.yml` files already use `us-east-2`. Correction applied to summary.
- AI initially wrote the Dockerfile with `COPY requirements.txt`; user's repo only has `requirements-dev.txt`. Fixed after build failure.
- AI's prior session recommended Qwen3-0.6B as default; user leaned toward Llama-3.2-1B, downloaded it directly, model now locked.

## Open decisions

| Decision | Options | Owner |
|---|---|---|
| v2 serverless.yml memory / timeout | 3008 MB / 60 s (safe for 1B) vs 2048 MB / 30 s (aggressive) | User (Step 5) |
| Lambda SnapStart for v2 | Yes (caches initialized snapshot, cuts cold start) vs No (simpler; cold start 15–25 s) | User (Step 5) |
| Canary mechanism | Router Lambda / ALB weighted / Route53 weighted / document-only | Deferred per prior session |

## Outputs

**Files delivered in this chat (ready to commit):**
- `services/api_v2_agent/agent.py` — full rewrite (llama-cpp-python backend)
- `services/api_v2_agent/Dockerfile` — new file, two-stage, OpenBLAS
- (uncommitted) `services/api_v2_agent/Llama-3.2-1B-Instruct-Q4_K_M.gguf` — must be gitignored, not committed

**Still to do:**
- Commit `agent.py` + `Dockerfile` + `.gitignore` update to `contract-service-update`
- Step 3: `aws ecr create-repository` + `docker push`
- Step 4: `serverless.yml` switch from `handler:` to `image:`, set memory/timeout
- Step 5: `serverless deploy`
- Step 6: cold + warm latency check
- Step 7: seed DynamoDB, test live endpoints, contract-parity check
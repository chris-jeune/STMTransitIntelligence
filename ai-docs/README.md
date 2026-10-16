# ai-docs: AI-assisted development record

This folder answers the project's "Vibe Coding" requirement:

> AI augmented development should be documented with reproducible and traceable artifacts,
> including but not limited to prompts, skills in Github. Details of configuration should be
> documented with models, API vendors, etc.
> — COEN 6313 Project Description, Fall 2026

## Contents

| File | What it records |
|---|---|
| [`models.md`](models.md) | Every AI tool, model and vendor used, with configuration. Includes the v2 agent's runtime configuration once chosen. |
| [`skills.md`](skills.md) | Skills (packaged AI instructions) used, and project skills we define. |
| [`traceability.md`](traceability.md) | Matrix: each AI-produced artifact in this repo → the session and prompts that produced it → how a human verified it. |
| [`sessions/`](sessions/) | One log per AI working session: goal, inputs, prompts, outputs, decisions, human verification, corrections. |
| [`prompts/`](prompts/) | The prompts of each session, verbatim, numbered so session logs and the traceability matrix can cite them. |
| [`sessions/_TEMPLATE.md`](sessions/_TEMPLATE.md) | Template for logging a new session. |

## How to log a new AI session (every team member)

1. Copy `sessions/_TEMPLATE.md` to `sessions/YYYY-MM-DD_<topic>.md` and fill it in.
2. Put the prompts you typed, verbatim, in `prompts/YYYY-MM-DD_<topic>.md`, numbered `P1`, `P2`, …
3. Add a row to `traceability.md` for every file the session produced or changed.
4. In commits that contain AI-generated code or docs, add a trailer pointing to the log:

   ```
   AI-Session: ai-docs/sessions/2026-10-14_architecture-and-stm-analysis.md
   ```

   `git log --grep "AI-Session"` then lists every AI-assisted commit.

## Rules

- **Never paste secrets** (API keys, AWS credentials, `.env` contents) into prompts or into these files.
- Record what a **human** did to verify each output (ran it, compared with real data, reviewed it).
  AI output that nobody verified is marked `unverified`.
- Record **corrections**: where the AI was wrong, or where a team member's pushback changed a decision.

## On reproducibility

LLM output is not deterministic: the same prompt can give a different answer tomorrow. So we make the
work *traceable* rather than re-runnable byte for byte:

- the **inputs** (prompt text, attached files, model and tool configuration) are recorded here, and
- the **outputs** are committed as-is, so the version we built on is preserved.

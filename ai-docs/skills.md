# Skills

A *skill* is a packaged set of instructions an AI tool loads to do a specific kind of task the same
way every time.

## Skills used

| Skill | Source | Used in | Purpose |
|---|---|---|---|
| `pptx` | Anthropic built-in skill (claude.ai) | [2026-10-14 session](sessions/2026-10-14_architecture-and-stm-analysis.md), phase A | Instructions for generating PowerPoint decks with `pptxgenjs` (layout, fonts, validation, visual QA). Used for the D2 deck. |
| `docx` | Anthropic built-in skill (Claude Code desktop app) | [2026-11-23 session](sessions/2026-11-23_new-aws-project-cd-canary.md), phase D | Instructions for reading and editing Word documents. Used to add the diagrams and Christian's sections to the team's final report (the report is not in the repo). |

## Project skills (defined by us)

None yet. Candidates, once these tasks repeat:

- **Inspect an STM snapshot:** run `scripts/inspect_pb.py` on a saved feed and compare the field
  inventory with `docs/stm-data-analysis.md`, flagging any new or missing field.
- **Log an AI session:** fill `sessions/_TEMPLATE.md`, the prompts file and `traceability.md`.

When one is written, store it here as `skills/<name>/SKILL.md` and add a row to the table above.

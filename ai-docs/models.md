# Models, vendors and configuration

## 1. Development-time AI (tools used to build the project)

| Used for | Tool | Vendor | Model | Configuration / environment |
|---|---|---|---|---|
| Architecture, STM data analysis, UML, slides, diagnostic scripts, repo skeleton | Claude (claude.ai web app, agentic workspace) | Anthropic | Configured model ID `claude-opus-5-5` (see note) | Tools enabled: web search, code execution in a sandboxed Linux workspace (Python 3, Node.js, Java), file read/write. Libraries used in the sandbox: `pptxgenjs` (slides), PlantUML 1.2025.4 and `@mermaid-js/mermaid-cli` (diagram rendering), `gtfs-realtime-bindings` / `protobuf` (feed decoding). |
| Repo review, doc fixes, GTFS archive, `transit_core`, data pipeline, AWS setup, CD, canary, v2 tool choice (from Oct 16, 2026; sessions S2–S5) | Claude Code (desktop app, Code tab) on Windows 11, working directly in the local clone | Anthropic | `claude-opus-5-5` (shown by the tool) | Tools: file read/edit/write, shell (Git Bash / PowerShell) in the repo, run against the project `.venv` (Python 3.13.2; pytest, tzdata, boto3, moto, pyspark 3.5.9, pandas, pyarrow installed). From Oct 22: the AWS MCP server `aws-mcp` (`uvx mcp-proxy-for-aws`, AWS API calls in a sandbox under the `stm` login profile, AWS documentation), AWS help level High. From Nov 23 (second project 727843826233): AWS CLI v2 and boto3 under the `stm2` login profile, because the AWS MCP server timed out when connecting; GitHub CLI `gh` for PRs and Actions runs; Locust for the canary load. Claude artifacts for private pages outside the repo (D3 deck, report sections). For the final report: the `docx` skill, PlantUML `plantuml-mit-1.2026.10.jar` (SHA-1 checked) to render `docs/uml/`, Word through PowerShell COM for the PDF. Context file: `CLAUDE.md`. Plugins: ECC plugin installed, whose GateGuard hook requires the AI to state facts (request, affected files) before its first shell command and each first file edit. No web search used so far. |

**Note on the model ID:** the claude.ai session was configured for `claude-opus-5-5`. The app does not
show which model served each individual message, so this is the configured model, not a per-message
guarantee.

**Data shared with the development AI:** course project description (PDF), earlier team slides, STM's
public documentation, one public i3 service-status response, terminal output of our diagnostic script.
No API keys or credentials were shared.
Claude Code has read access to the whole working directory, which includes the git-ignored `.env`;
it has not opened that file, and no STM API calls are made from Claude Code sessions (fixtures only).

## 2. Runtime AI (the v2 agent)

The v2 agent must use a model to decide how to handle each request (which analytical tools to call).

**Current implementation (Nov 23, 2026).** The model decides how to handle each request: every step it answers
with one JSON action, `{"action": "<tool>"}` or `{"action": "finish", "explanation": "..."}`, and llama-cpp
constrains the answer with a JSON schema (grammar-constrained decoding), because Qwen3-0.6B does not emit
OpenAI-format tool calls reliably. It chooses which tools, in which order, and when to stop; `finish` is only
offered after `route_reliability`, whose numbers the response needs. Lists the model didn't ask for are still
filled from the tools so v1 and v2 answers stay identical.

| Setting | Current value |
|---|---|
| Provider / endpoint | Local inference inside the v2 Lambda container (`llama-cpp-python`, OpenBLAS); no external API |
| Model ID (exact, with version) | Qwen3-0.6B, GGUF `Qwen3-0.6B-Q4_K_M.gguf`, `chat_format="qwen"`, context 2,048 tokens |
| Where the model file lives | Not in git; CD fetches it from `s3://<data bucket>/models/Qwen3-0.6B-Q4_K_M.gguf` |
| Fallback | A factual template explanation when the model gives no usable explanation (`agent._fallback_explanation`); `route_reliability` is called if the model never asked for it |
| Temperature | 0.1 |
| Max output tokens | 256 |
| Max tool-calling steps per request | `AGENT_MAX_STEPS=4`; 160 output tokens per step |
| Request timeout | Lambda timeout 29 s (API Gateway's limit); 3,008 MB memory |
| System prompt | `AGENT_PROMPT` in `services/api_v2_agent/agent.py` (plus `/no_think` in the user prompt) |
| Tool definitions | `TOOLS` in `agent.py`: `route_reliability`, `anomalies`, `alerts`, `live_status`, `stop_reliability`, `segment_delays`, `crowding`, `prediction_accuracy` (from `libs/transit_core/tools.py`), each with a description; `TASKS` gives each endpoint its question, offered tools and required tool (from contract 0.3.0) |
| API key | None needed (local model) |
| Per-request usage recorded | LLM calls, input / output tokens, cost ($0: local) in DynamoDB `RequestLog` and CloudWatch logs |

**Hosted alternatives considered (not used):**

| Option | Vendor | Cost model | Limits / notes |
|---|---|---|---|
| Amazon Bedrock | AWS | Pay per input/output token; no always-free allowance; payable from AWS credits | Same cloud as the rest of the system; IAM authentication, no extra key |
| OpenRouter, free models (`:free`) | OpenRouter | $0 per token | 20 requests/min; 50 requests/day without credits, 1,000/day after a one-time $10 purchase; free model list changes over time; model must support tool calling |

The team chose to keep the local Qwen model and let it choose the tools (Nov 23, 2026).

Version the system prompt and tool definitions in git, like code. A prompt change can change v2's
behaviour as much as a code change.

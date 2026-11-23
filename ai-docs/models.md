# Models, vendors and configuration

## 1. Development-time AI (tools used to build the project)

| Used for | Tool | Vendor | Model | Configuration / environment |
|---|---|---|---|---|
| Architecture, STM data analysis, UML, slides, diagnostic scripts, repo skeleton | Claude (claude.ai web app, agentic workspace) | Anthropic | Configured model ID `claude-opus-5-5` (see note) | Tools enabled: web search, code execution in a sandboxed Linux workspace (Python 3, Node.js, Java), file read/write. Libraries used in the sandbox: `pptxgenjs` (slides), PlantUML 1.2025.4 and `@mermaid-js/mermaid-cli` (diagram rendering), `gtfs-realtime-bindings` / `protobuf` (feed decoding). |
| Repo review, doc fixes, GTFS archive, `transit_core`, data pipeline, AWS setup (from Oct 16, 2026) | Claude Code (desktop app, Code tab) on Windows 11, working directly in the local clone | Anthropic | `claude-opus-5-5` (shown by the tool) | Tools: file read/edit/write, shell (Git Bash / PowerShell) in the repo, run against the project `.venv` (Python 3.13.2; pytest, tzdata, boto3, moto, pyspark 3.5.9, pandas, pyarrow installed). From Oct 22: the AWS MCP server `aws-mcp` (`uvx mcp-proxy-for-aws`, AWS API calls in a sandbox under the `stm` login profile, AWS documentation), AWS help level High. Context file: `CLAUDE.md`. Plugins: ECC plugin installed, whose GateGuard hook requires the AI to state facts (request, affected files) before its first shell command and each first file edit. No web search used so far. |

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

**Current implementation (Nov 23, 2026), not final.** It does **not** meet requirement 4 yet: the three tools
are called in a fixed order and the model only writes the `explanation`, because Qwen3-0.6B does not emit
tool calls reliably through llama-cpp-python. The provider for real tool calling is still to be chosen (below).

| Setting | Current value |
|---|---|
| Provider / endpoint | Local inference inside the v2 Lambda container (`llama-cpp-python`, OpenBLAS); no external API |
| Model ID (exact, with version) | Qwen3-0.6B, GGUF `Qwen3-0.6B-Q4_K_M.gguf`, `chat_format="qwen"`, context 2,048 tokens |
| Where the model file lives | Not in git; CD fetches it from `s3://<data bucket>/models/Qwen3-0.6B-Q4_K_M.gguf` |
| Fallback | A factual template explanation when the output is empty, unfinished or has `<think>` text (`agent._fallback_explanation`) |
| Temperature | 0.1 |
| Max output tokens | 256 |
| Max tool-calling steps per request | `AGENT_MAX_STEPS=4` (set, unused until tool calling) |
| Request timeout | Lambda timeout 29 s (API Gateway's limit); 3,008 MB memory |
| System prompt | `SYSTEM_PROMPT` in `services/api_v2_agent/agent.py` (plus `/no_think` in the user prompt) |
| Tool definitions | None yet: `route_reliability`, `anomalies`, `alerts` from `libs/transit_core/tools.py` are called directly |
| API key | None needed (local model) |
| Per-request usage recorded | LLM calls, input / output tokens, cost ($0: local) in DynamoDB `RequestLog` and CloudWatch logs |

**Candidates for tool calling:**

| Option | Vendor | Cost model | Limits / notes |
|---|---|---|---|
| Amazon Bedrock | AWS | Pay per input/output token; no always-free allowance; payable from AWS credits | Same cloud as the rest of the system; IAM authentication, no extra key |
| OpenRouter, free models (`:free`) | OpenRouter | $0 per token | 20 requests/min; 50 requests/day without credits, 1,000/day after a one-time $10 purchase; free model list changes over time; model must support tool calling |

When the provider is chosen, update the table above (provider, exact model ID, fallback models, where its key
is stored: AWS SSM Parameter Store, never the repo).

Version the system prompt and tool definitions in git, like code. A prompt change can change v2's
behaviour as much as a code change.

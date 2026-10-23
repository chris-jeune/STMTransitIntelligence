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

## 2. Runtime AI (the v2 agent): to be filled in when chosen

The v2 agent uses a model to decide how to handle each request (which analytical tools to call).
Candidates evaluated so far:

| Option | Vendor | Cost model | Limits / notes |
|---|---|---|---|
| Amazon Bedrock | AWS | Pay per input/output token; no always-free allowance; payable from AWS credits | Same cloud as the rest of the system; IAM authentication, no extra key |
| OpenRouter, free models (`:free`) | OpenRouter | $0 per token | 20 requests/min; 50 requests/day without credits, 1,000/day after a one-time $10 purchase; free model list changes over time; model must support tool calling |

Fill in once decided:

| Setting | Value |
|---|---|
| Provider / endpoint | |
| Model ID (exact, with version) | |
| Fallback model(s) | |
| Temperature | |
| Max output tokens | |
| Max tool-calling steps per request | |
| Request timeout | |
| System prompt | `services/api_v2_agent/prompts/system.md` (path to create) |
| Tool definitions | `services/api_v2_agent/tools.py` (path to create) |
| Where the API key is stored | AWS SSM Parameter Store (never in the repo) |
| Per-request usage recorded | LLM calls, input tokens, output tokens, cost (DynamoDB `RequestLog` + CloudWatch) |

Version the system prompt and tool definitions in git, like code. A prompt change can change v2's
behaviour as much as a code change.

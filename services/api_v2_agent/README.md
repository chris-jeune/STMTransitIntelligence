# api_v2_agent — Owner: Jeff

AI agent version (FastAPI on AWS Lambda). Same contract as v1. An LLM selects which `transit_core`
tools to call (reliability metrics, live status, anomalies, alerts), loops until it can answer, and writes
the explanation. Numeric fields come from tool results, never from LLM text; responses are validated
against the schema. Logs LLM calls, tokens and cost per request. Includes a fault-injection switch for
the canary rollback demo. Tagged `version=v2`. Every request writes one `transit-RequestLog` item (latency,
status, LLM calls, tokens, cost) through `libs/transit_core/request_log.py`, which `scripts/canary.py` reads
for cost per request. Deployed as the Lambda `transit-api-v2` (container image) by `.github/workflows/deploy-api.yml`; the
model file is not in git: CD fetches it from `s3://<data bucket>/models/Qwen3-0.6B-Q4_K_M.gguf` (until it is
uploaded there, CD keeps the current image). SnapStart is off: its cache is billed for every version, used or not.
Still open: the model does not yet choose the tools (`agent.py` calls them in a fixed order).

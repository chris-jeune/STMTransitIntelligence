# Transit Reliability Intelligence API

COEN 6313 (Programming on Cloud), Concordia University, Fall 2026. Team AJC.
Option A, Theme 2 (Big Data Analysis).

A cloud service that turns Montréal STM transit data (static GTFS, GTFS-Realtime, i3 service status)
into reliability intelligence served through one REST API: route and stop reliability, delay statistics,
cancellation rates, anomalies and disruption context. A deterministic microservice (v1) and an AI agent (v2)
expose the same API and are canaried behind Amazon API Gateway.

## Architecture

See `docs/uml/` (component, deployment, data model, ingestion and request sequence diagrams)
and `docs/stm-data-analysis.md` for the analysis of STM's data and the design decisions it led to.

- **Pipeline (EC2, Docker):** poller → S3 (raw) → Spark Structured Streaming (live) + PySpark batch (hourly)
- **Storage:** S3 data lake (tiered retention) + DynamoDB (operational store)
- **Serving:** API Gateway (canary) → v1 / v2 on AWS Lambda
- **Monitoring:** CloudWatch

## Repository layout

| Path | Contents |
|---|---|
| `contracts/` | OpenAPI contract shared by v1 and v2 (designed on SwaggerHub) |
| `docs/` | UML diagrams, STM data analysis |
| `ai-docs/` | AI-assisted development artifacts (course requirement) |
| `scripts/` | Diagnostic scripts for the STM feeds |
| `libs/transit_core/` | Shared parsing, schemas, storage clients and metric formulas |
| `services/` | Poller, API v1, API v2 agent |
| `spark/` | Streaming job, batch job, static GTFS loader |
| `infra/` | docker-compose, AWS configuration |
| `loadtest/` | Canary load tests |
| `tests/` | Tests and fixtures (saved STM snapshots) |

## Local setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   |   macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp .env.example .env     # then put your STM API key in .env
```

**Do not call the STM API for development unless you need live data.** The account quota
(10,000 requests/day across all APIs) is shared with the production poller. Use the snapshots in
`tests/fixtures/` instead.

## Secrets

- Local: `.env` (git-ignored). Production: AWS SSM Parameter Store.
- Never commit API keys. If one is committed, revoke it in the STM portal and create a new one;
  deleting it in a later commit does not remove it from git history.

## Data source

Data provided by the Société de transport de Montréal (STM) through its developer portal:
https://www.stm.info/en/about/developers. Use of the STM logo is prohibited without STM's permission.

# api_v1 — Owner: Jeff

Deterministic microservice (FastAPI on AWS Lambda). Reads DynamoDB only, computes responses with
`transit_core`, fills `explanation` from a template (`libs/transit_core/templates.py`). Implements `contracts/openapi.yaml`:
the six endpoints of `contracts/endpoints.py`, each calling the tools whose data its response needs.
Tagged `version=v1` for cost separation. Deployed as the Lambda `transit-api-v1` (zip, Python 3.12) by
`.github/workflows/deploy-api.yml` from `infra/aws/cloudformation/transit-lambdas.yaml`; its runtime
dependencies are `requirements.txt`. Every request writes one
`transit-RequestLog` item (latency, status) through `libs/transit_core/request_log.py`; nothing in MOCK_MODE.

# api_v1 — Owner: Jeff

Deterministic microservice (FastAPI on AWS Lambda). Reads DynamoDB only, computes responses with
`transit_core`, fills `explanation` from a template. Implements `contracts/openapi.yaml`.
Tagged `version=v1` for cost separation.

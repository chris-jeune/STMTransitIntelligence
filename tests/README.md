# tests

`fixtures/` holds real STM snapshots so development and CI never spend API quota.

Run: `python -m pytest tests` (S3 / DynamoDB tests use moto: no AWS account or network) (after `python -m pip install -r requirements-dev.txt`, which installs
`transit_core` in editable mode).

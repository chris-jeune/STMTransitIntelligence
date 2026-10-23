# tests

`fixtures/` holds real STM snapshots so development and CI never spend API quota.

Run: `python -m pytest tests` after `python -m pip install -r requirements-dev.txt` (installs `transit_core`
in editable mode). S3 / DynamoDB tests use moto (no AWS account or network).

- `transit_core/`: the shared library
- `poller/`: the poller, with a fake HTTP session and clock (no STM calls)
- `pipeline/`: static GTFS loader, batch job (local Spark, needs Java; ~2 min) and streaming job.
  `tests/conftest.py` puts the pipeline folders on the import path.

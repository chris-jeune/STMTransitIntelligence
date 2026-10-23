"""Put the pipeline components on the import path (they are run as scripts / containers, not installed)."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for sub in ("services/poller", "spark/static_gtfs", "spark/batch", "spark/streaming"):
    path = str(ROOT / sub)
    if path not in sys.path:
        sys.path.insert(0, path)

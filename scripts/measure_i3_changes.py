"""Measure how often STM's i3 service status really changes (analysis D7).

Polls i3 every --interval seconds, --polls times (default 60 x 60 s = 60 requests over an hour,
counts against the daily quota), hashes each response without its header (header.timestamp changes on
every call) and reports how many distinct versions appeared and how long each lasted.

    python scripts/measure_i3_changes.py [--polls 60] [--interval 60]
"""

import argparse
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import requests
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "libs" / "transit_core" / "src"))
from transit_core.i3 import content_hash  # noqa: E402

URL = "https://api.stm.info/pub/od/i3/v2/messages/etatservice"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--polls", type=int, default=60)
    parser.add_argument("--interval", type=int, default=60)
    args = parser.parse_args()
    load_dotenv()
    headers = {"apikey": os.environ["STM_API_KEY"]}

    versions: list[tuple[str, float, int]] = []  # (hash, first seen, alert count)
    for i in range(args.polls):
        started = time.time()
        r = requests.get(URL, headers=headers, timeout=30)
        stamp = datetime.now().strftime("%H:%M:%S")
        if r.status_code != 200:
            print(f"{stamp} poll {i + 1}: HTTP {r.status_code}, stopping", flush=True)
            if r.status_code == 400:  # own quota exhausted
                break
        else:
            payload = r.json()
            h = content_hash(payload)
            changed = not versions or versions[-1][0] != h
            if changed:
                versions.append((h, started, len(payload.get("alerts", []))))
            print(f"{stamp} poll {i + 1}: {len(payload.get('alerts', []))} alerts, hash {h[:10]}"
                  f"{'  <- changed' if changed and len(versions) > 1 else ''}", flush=True)
        if i < args.polls - 1:
            time.sleep(max(0.0, args.interval - (time.time() - started)))

    print(f"\n{len(versions)} distinct versions over {args.polls} polls", flush=True)
    for (h, t, n), nxt in zip(versions, versions[1:] + [None]):
        lasted = (nxt[1] - t) / 60 if nxt else None
        print(f"  {h[:10]}: {n} alerts, from {datetime.fromtimestamp(t):%H:%M}"
              f"{f', lasted {lasted:.0f} min' if lasted is not None else ' (still current)'}", flush=True)


if __name__ == "__main__":
    main()

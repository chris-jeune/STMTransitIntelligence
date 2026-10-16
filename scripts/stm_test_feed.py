"""Quick inspection of the STM feeds (GTFS-RT trip updates, vehicle positions, i3 service status).

Usage:
    python -m pip install -r requirements-dev.txt
    cp .env.example .env          # then put STM_API_KEY in .env (loaded with python-dotenv)
    python scripts/stm_test_feed.py

Uses 9 requests in total (3 feeds x 3 polls).
"""
import collections
import datetime as dt
import hashlib
import json
import os
import time

import requests
from dotenv import load_dotenv
from google.transit import gtfs_realtime_pb2

load_dotenv()

FEEDS = {
    "vehicle_positions": "https://api.stm.info/pub/od/gtfs-rt/ic/v2/vehiclePositions",
    "trip_updates": "https://api.stm.info/pub/od/gtfs-rt/ic/v2/tripUpdates",
    "service_status": "https://api.stm.info/pub/od/i3/v2/messages/etatservice",
}
HEADERS = {"apikey": os.environ["STM_API_KEY"]}  # if you get 401/403, check the header name in the portal
POLLS = 3
WAIT_S = 15  # matches the cache-control max-age seen on i3


def fmt(ts):
    return dt.datetime.fromtimestamp(ts).strftime("%H:%M:%S") if ts else "-"


def summarize_trip_updates(feed):
    stus = [stu for e in feed.entity if e.HasField("trip_update") for stu in e.trip_update.stop_time_update]
    trips = [e.trip_update for e in feed.entity if e.HasField("trip_update")]
    print(f"  trips: {len(trips)} | stop_time_updates: {len(stus)}")
    print("  trip schedule_relationship:",
          dict(collections.Counter(gtfs_realtime_pb2.TripDescriptor.ScheduleRelationship.Name(t.trip.schedule_relationship) for t in trips)))
    print("  stop schedule_relationship:",
          dict(collections.Counter(gtfs_realtime_pb2.TripUpdate.StopTimeUpdate.ScheduleRelationship.Name(s.schedule_relationship) for s in stus)))
    has = collections.Counter()
    for s in stus:
        has["stop_sequence"] += s.HasField("stop_sequence")
        has["stop_id"] += s.HasField("stop_id")
        has["arrival.time"] += s.HasField("arrival") and s.arrival.HasField("time")
        has["arrival.delay"] += s.HasField("arrival") and s.arrival.HasField("delay")
        has["departure.time"] += s.HasField("departure") and s.departure.HasField("time")
    print("  fields present (out of", len(stus), "):", dict(has))
    has_start = sum(t.trip.HasField("start_date") for t in trips)
    print(f"  trips with start_date: {has_start}/{len(trips)} | with route_id: {sum(t.trip.HasField('route_id') for t in trips)}")


def summarize_vehicle_positions(feed):
    vps = [e.vehicle for e in feed.entity if e.HasField("vehicle")]
    print(f"  vehicles: {len(vps)}")
    print("  with trip_id:", sum(v.trip.HasField("trip_id") for v in vps),
          "| with position:", sum(v.HasField("position") for v in vps),
          "| with current_stop_sequence:", sum(v.HasField("current_stop_sequence") for v in vps),
          "| with occupancy:", sum(v.HasField("occupancy_status") for v in vps))
    ages = [time.time() - v.timestamp for v in vps if v.timestamp]
    if ages:
        ages.sort()
        print(f"  position age (s): median {ages[len(ages)//2]:.0f}, max {ages[-1]:.0f}")


def summarize_service_status(data):
    alerts = data.get("alerts", [])
    fr = lambda a, k: next((t.get("text") for t in a.get(k, []) if t.get("language") == "fr"), None) or ""
    heads = collections.Counter(fr(a, "header_texts") for a in alerts)
    metro = [a for a in alerts
             if any(e.get("route_short_name") in ("1", "2", "4", "5") for e in a.get("informed_entities", []))
             and fr(a, "header_texts") == "Votre ligne"]
    print(f"  alerts: {len(alerts)} | headers: {dict(heads)}")
    for a in metro:
        line = next(e["route_short_name"] for e in a["informed_entities"] if "route_short_name" in e)
        print(f"  metro line {line}: {fr(a, 'description_texts')[:100]}")


previous_hash = {}
for name, url in FEEDS.items():
    print(f"\n=== {name} ===")
    for i in range(POLLS):
        r = requests.get(url, headers=HEADERS, timeout=15)
        print(f"poll {i+1}: HTTP {r.status_code} | {len(r.content)/1024:.0f} KB | "
              f"cache-control={r.headers.get('cache-control')} | content-type={r.headers.get('content-type')}")
        if r.status_code != 200:
            print("  body:", r.text[:300])
            break

        if name == "service_status":
            data = r.json()
            body = {k: v for k, v in data.items() if k != "header"}  # header timestamp changes every call
            digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:12]
            changed = "first" if name not in previous_hash else ("CHANGED" if digest != previous_hash[name] else "same")
            previous_hash[name] = digest
            print(f"  header timestamp {fmt(data.get('header', {}).get('timestamp'))} | "
                  f"content hash {digest} ({changed})")
            if i == 0:
                with open("sample_service_status.json", "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False)
                summarize_service_status(data)
            if i < POLLS - 1:
                time.sleep(WAIT_S)
            continue

        feed = gtfs_realtime_pb2.FeedMessage()
        feed.ParseFromString(r.content)
        print(f"  feed timestamp {fmt(feed.header.timestamp)} | entities {len(feed.entity)} | "
              f"gtfs_realtime_version {feed.header.gtfs_realtime_version}")
        if i == 0:
            with open(f"sample_{name}.pb", "wb") as f:
                f.write(r.content)
            if name == "trip_updates":
                summarize_trip_updates(feed)
            else:
                summarize_vehicle_positions(feed)
            print("  --- first entity ---")
            print("  " + str(feed.entity[0]).replace("\n", "\n  ")[:2500])
        if i < POLLS - 1:
            time.sleep(WAIT_S)
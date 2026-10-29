# STM Data Analysis: Technical Summary and Design Decisions

*Team AJC, COEN 6313, Transit Reliability Intelligence API. Analysis performed October 14, 2026; static GTFS findings updated October 16, 2026 from feed version `20261007130000_26N`.*

## 1. Data sources

| Source | Endpoint | Format | Access |
|---|---|---|---|
| **Static GTFS** (schedules) | `https://www.stm.info/sites/default/files/gtfs/gtfs_stm.zip` | ZIP of CSV (.txt) files | Public download |
| **GTFS-RT Trip Updates** | `https://api.stm.info/pub/od/gtfs-rt/ic/v2/tripUpdates` | Protobuf (`application/x-protobuf`) | API key |
| **GTFS-RT Vehicle Positions** | `https://api.stm.info/pub/od/gtfs-rt/ic/v2/vehiclePositions` | Protobuf (`application/x-protobuf`) | API key |
| **i3 Service Status** (alerts) | `https://api.stm.info/pub/od/i3/v2/messages/etatservice` | JSON (`application/json;charset=utf-8`) | API key |

**Authentication:** an `apikey` HTTP header, confirmed working on both GTFS-RT feeds. All three APIs are served by the same gateway (`api.stm.info`). The portal also issues a shared client secret, but STM states it is unused by all current APIs, so it is not stored anywhere in the project.

## 2. Access constraints

**Quotas (per developer account, shared by all of its applications):**
- **10 requests/second**
- **10,000 requests/day**, counted **across all three APIs combined**
- Additional per-API global limits that STM keeps confidential.

**Error semantics:**
- **HTTP 400** "Rate limit and/or quota exceeded": the **account's own** limit is exhausted. Retrying is useless until the next day.
- **HTTP 429** "API level rate limit exceeded": the **API's global** limit, shared by all STM developers. Transient; back off and retry.

**Caching:** i3 returns `cache-control: max-age=15`, so polling faster than every 15 s returns the same response. The GTFS-RT feeds return no `cache-control`. None of the three return `ETag` or `Last-Modified`, so every poll downloads the full body.

## 3. Findings per source

### 3.1 Static GTFS

- **Files** (version `20261007130000_26N`, downloaded Oct 16): agency, calendar, calendar_dates, directions, feed_info, route_patterns, routes, shapes, stop_times (326 MB unzipped), stops, translations, trips. 210 routes (206 bus, 4 metro), 231,787 trips. STM's documentation page lists a different set (fare_attributes, fare_rules, frequencies, no directions/route_patterns/translations); **the zip is the source of truth**.
- **Versioned by schedule period.** The 2026 change dates are Jan 5, Mar 23, Jun 15, Aug 24 and **Oct 26**. A zip can cover **two periods**: version `20261007130000_26N` (`feed_info`: valid Aug 24, 2026 → Jan 3, 2027) contains period `26S` (Aug 24 → Oct 25; 48 services, 74,353 trips) and period `26N` (Oct 26 → Jan 3; 104 services, 157,434 trips). The period is the `service_id` prefix. STM's page says only **one previous period** stays online (not verified).
- **Metro is timetabled in static GTFS but absent from GTFS-RT.** Routes 1, 2, 4, 5 have 13,824 trips in `stop_times.txt` (there is no `frequencies.txt`), but neither realtime fixture contains a single metro trip. With no predictions, "predicted − scheduled" delay still does not exist for the metro.
- **Times can exceed 24:00:00.** They are measured from the start of the service day, not the calendar day.
- **Joins:** realtime data links to static data by `trip_id` and `stop_sequence`. i3 refers to stops by `stop_code`, which maps to `stop_id` through `stops.txt`.
- **Not needed:** `shapes.txt`, the fare files, and the GIS shapefile package (MTM NAD83 Zone 8, a projected system; `stops.txt` already has latitude/longitude).

### 3.2 GTFS-RT Trip Updates (sampled 21:09 on a weekday)

- **Size:** ~1 MB per snapshot, with 1,178 trips and 34,165 stop-time updates.
- **Refresh:** the feed timestamp changed between every poll; roughly every 10–20 s.
- **Field coverage:**

| Field | Present |
|---|---|
| `trip_id`, `route_id`, `direction_id` (0/1), `start_date` | 100% of trips |
| `stop_sequence`, `stop_id` | 100% of stop updates |
| `arrival.time` (absolute POSIX) | 95% |
| `departure.time` | 94% |
| **`arrival.delay`** | **0%** |

- **Explicit disruptions:** 77 of 1,178 trips `CANCELED` (6.5%), 974 stop updates `SKIPPED`, 21 `NO_DATA`.
- **Passed stops are removed from the feed.** A trip's updates start at its next stop, not stop 1.
- **Far-ahead predictions are just the schedule.** In the fixture, the predicted time equals the scheduled time for 38% of stops less than 10 min ahead, 79% at 20–30 min and 99% at 2 h+. A single snapshot therefore says little about delays; only the last prediction before a stop is passed does (D2). Measured Oct 16 with `transit_core` against the full GTFS.
- **Join gaps:** 73 stop updates (5 trips) have a `trip_id` missing from `trips.txt`, and 124 have a `stop_sequence` that doesn't exist for their trip (likely detours). They can't get a scheduled time; `transit_core` counts them in `JoinStats` instead of dropping them silently.
- **Cancelled trips carry no stop updates** (0 of 85), so stop-level cancellation rates require expanding each cancelled trip to its scheduled stops from `stop_times.txt`.
- **STM extension field:** every `FeedEntity` carries a non-standard field number 9000 (string, e.g. `"301713206_siri_xml"`, i.e. `<trip_id>_siri_xml`), apparently a reference to STM's SIRI feed. Standard parsers ignore it; we don't use it. Found with `scripts/inspect_pb.py` on Oct 16, 2026.
- **The committed fixture is a different poll from the one above:** `tests/fixtures/sample_trip_updates.pb` has 1,105 trips (85 `CANCELED`), 32,111 stop updates (914 `SKIPPED`, 22 `NO_DATA`); `sample_vehicle_positions.pb` has 438 vehicles. Same field coverage.

### 3.3 GTFS-RT Vehicle Positions

- **Size:** ~43 KB per snapshot, with 463 vehicles in the evening sample.
- **Refresh:** exactly 20 s.
- **Fields present on 100% of vehicles:** `trip_id`, `route_id`, `direction_id`, `start_date`, position (latitude, longitude, bearing, speed), `current_stop_sequence`, `stop_id`, `current_status` (e.g. `IN_TRANSIT_TO`), and **`occupancy_status`** (e.g. `STANDING_ROOM_ONLY`).
- **Staleness:** median position age 27 s, maximum **534 s**.

### 3.4 i3 Service Status (`/i3/v2/messages/etatservice`)

- **Format:** JSON shaped like GTFS-RT alerts (`header.timestamp` plus an `alerts` array), with the deviations below.
- **Size:** ~738 KB per snapshot, with **790 active alerts**.
- **Content:** mostly long-lived stop changes (cancelled, moved or relocated stops), plus line-level metro status for routes 1, 2, 4 and 5 ("Service normal du métro") and metro station-access closures.
- **Causes:** only in the French free text. 400 construction ("travaux"), 108 unplanned ("situation indépendante de notre volonté"), 3 road conditions, 2 special events, 275 no stated cause.
- **Deviations from the GTFS-RT standard:**
  - `cause` and `effect` are always null.
  - English text is missing in 70 alerts.
  - There is no alert ID.
  - `active_periods` is a single object rather than a list; 701 alerts have no end date; some start dates go back to 2010.
  - Direction is a compass letter (E/W/N/S, rarely "North"/"South"), not 0/1.
  - Stops are given as `stop_code`.
  - Entities are a flat list (route, direction and stops mixed), not one object per affected combination.
  - Descriptions can contain HTML.
- **Change rate:** unknown. `header.timestamp` changes on every call, so content changes must be detected by hashing everything except the header.

## 4. Design decisions

### D1. Delay is computed by us, not read from STM
Since `arrival.delay` is never provided:

**delay = predicted arrival − scheduled arrival**

- `predicted arrival` = GTFS-RT `arrival.time` (fallback: `departure.time`).
- `scheduled arrival` = "noon minus 12 h" of `start_date` (America/Montreal) + the `stop_times.txt` time in seconds. This is the GTFS reference time; it equals local midnight except on DST change days (Nov 1, 2026 is in our collection window), where midnight would shift every scheduled time by an hour.

Using `start_date` as the service day handles times past 24:00. **The static GTFS join is a core part of the pipeline.**

### D2. One observation per stop: the last prediction before the bus passes
Each poll re-predicts upcoming stops and passed stops disappear. For each (`trip_id`, `start_date`, `stop_sequence`), the **last prediction seen before the stop disappears** is the best estimate of the actual arrival. Spark deduplicates to that row. Averaging all predictions would be wrong: early predictions are less accurate.

### D3. Join keys
- Realtime ↔ static: **(`trip_id`, `stop_sequence`)**, not `stop_id` alone (a route can visit a stop twice).
- i3 stops: **`stop_code` → `stops.txt` → `stop_id`**.
- i3 routes: **`route_short_name`**. Confirmed in `routes.txt`: `route_id` equals `route_short_name` for all 210 routes.
- Join coverage on the fixtures: 1,100 of 1,105 trip-update `trip_id`s and 436 of 438 vehicle `trip_id`s are in `trips.txt` (99.5%). Unmatched trips can't get a scheduled time and are dropped (count them).

### D4. Static GTFS is versioned, never overwritten
- **Daily** check of the zip URL (HEAD or hash); download only on change.
- Each version under `static/gtfs_version=<feed version>/` (original zip + Parquet).
- Versions overlap (each zip can span two periods), so Spark uses the **newest** version whose validity dates contain the service date.
- **Done Oct 16:** version `20261007130000_26N` archived locally, recorded in [`spark/static_gtfs/gtfs_versions.md`](../spark/static_gtfs/gtfs_versions.md); it covers data through Jan 3, 2027. Upload to S3 once the bucket exists.

### D5. Scope: reliability metrics for buses only
GTFS-RT has no metro trips (the metro does have a static timetable, but nothing to compare it with) → delay, on-time % and baselines cover **buses only**. The metro is covered through i3 line status and station-access alerts. If STM adds metro to GTFS-RT, the same pipeline would cover it.

### D6. Cancellations come only from explicit flags
Cancellation rate uses `CANCELED` trips and `SKIPPED` stops. A scheduled trip absent from the feed is **not** counted as cancelled; it could be a gap in our own collection. Documented assumption.

### D7. Polling intervals and quota budget

| Feed | Endpoint | Interval | Requests/day | Reason |
|---|---|---|---|---|
| Trip updates | `/gtfs-rt/ic/v2/tripUpdates` | 30 s | 2,880 | Stops are 17–50 s apart; the last prediction is at most ~30 s before arrival |
| Vehicle positions | `/gtfs-rt/ic/v2/vehiclePositions` | 30 s | 2,880 | Live state; refresh is 20 s |
| Service status | `/i3/v2/messages/etatservice` | 15 min | 96 | Slow-changing content; never below 15 s (`max-age`) |
| **Total** | | | **~5,860 / 10,000** | ~40% headroom |

**i3 interval, measured Oct 21 (23:06–00:06):** 60 polls at 1-minute intervals gave 5 distinct versions, each change exactly on a quarter hour (23:15, 23:30, 23:45, 00:00), twice with the same alert count but different content. STM appears to regenerate i3 every 15 minutes, so 15-minute polling loses nothing; the poller polls 1 minute after each quarter hour. One evening hour only: re-check in daytime.

### D8. Poller safeguards
- **Daily request counter across all three feeds** with a safety cap (e.g. 9,500).
- **HTTP 429:** exponential backoff (30 s → 60 s → 120 s), then retry.
- **HTTP 400 (quota):** stop all feeds and alert, then probe once an hour until a request succeeds. (Originally "one retry after midnight"; STM's reset time is unknown, and if it is UTC midnight a single local retry would lose most of a day. Implemented in `services/poller`.)
- **Skip unchanged snapshots:** protobuf `header.timestamp`; i3 content hash **excluding `header`**.
- **API key:** SSM Parameter Store on EC2; git-ignored `.env` locally.
- **Development uses saved snapshots** in `tests/fixtures/`, not live calls (the quota is shared by every application on the account).

### D9. Tiered retention (bronze / silver / gold)
The data exists only to compute the service's metrics, so each level is kept only as long as needed (industry pattern: tiered retention with rollups / medallion architecture).

| Layer | Content | Volume | Retention | Mechanism |
|---|---|---|---|---|
| **Bronze** `raw/` | Gzipped JSON Lines with base64 payloads, 60-s batches per feed; unchanged snapshots skipped | ~1.2 GB/day stored (measured: trip updates 397 KB/snapshot, 2.5x smaller than raw; plain gzip would be 3.3x) | **2 days** | S3 Lifecycle |
| **Silver** `curated/stop_observations/` | One row per trip × stop (Parquet) | ~0.7 MB/hour measured at night (all three curated datasets) | **63 days** (56-day baseline window + a week) | S3 Lifecycle |
| **Gold** DynamoDB `Baselines`, `RouteSummary` (+ optional daily partial aggregates) | Metrics served by the API | Small | Permanent | — |
| Live DynamoDB `LiveState`, `Anomalies`, `Alerts`, `RequestLog` | Current state | Small | Short / until resolved | DynamoDB TTL |

**Optional extension:** daily partial aggregates per (route, stop, weekday, hour): count, delay sum, on-time count, cancelled count, and a **delay histogram in 1-minute bins**. A 28-day baseline is the sum of 28 daily rows; percentiles come from the combined histogram.

**Accepted trade-off:** after the bronze period, old history can't be reprocessed from scratch if a parser bug is found.

**Result:** ~2.4 GB of raw data at any time, within S3's 5 GB free tier. 60-s batches (the streaming job reads a local copy of the same batches every 5 minutes) mean ~130k PUTs/month, about $0.65/month; base64 costs ~30% storage over plain gzip but lets Spark read batches natively as JSON Lines.

### D10. Live state uses vehicle positions, with a freshness filter
`LiveState` ignores positions **older than 2 minutes** (maximum observed age 534 s).

### D11. i3 is normalized into an `Alerts` table
- **Synthetic key:** hash of route + direction + stops + start time + French description; an alert missing from the next snapshot is marked resolved.
- **Cause:** keyword rules on the accent-folded French text ("indépendante de notre volonté" → unplanned, "travaux" → construction, "conditions de la route" → road_conditions, "événement spécial" → special_event). On the Oct 14 fixture (805 records): 408 construction, 108 unplanned, 3 road conditions, 2 special events, 284 none (line-level summaries "Votre ligne", suspended shuttles, metro station-access closures).
- **One record per route:** 2 alerts name several routes (2 and 10 shuttle routes); each route gets its own record.
- **Mapping coverage (full GTFS):** 743 of 747 `stop_code`s and 778 of 780 directions map; misses are counted, not dropped silently.
- **Normalization:** French primary, direction normalized to GTFS `direction_id` via `directions.txt`, HTML stripped, `stop_code` → `stop_id`.
- **DynamoDB `Alerts`:** PK `route_short_name`, SK alert key; TTL 7 days after an alert was last seen.
- **Uses:** v2 agent tool, explaining missing arrivals, metro status.

### D12. Free-text causes justify the v2 agent
Alert causes exist only as unstructured French text. v1 can only apply fixed keyword rules (275 alerts state no cause). v2 can read the text and connect an alert to delays on the same route ("route 55 is late at these stops because of construction-related stop relocations"). A concrete case of what the agent does that the microservice does not.

### D13. Additional opportunities
- **Crowding metric:** `occupancy_status` on every vehicle → per-route, per-hour crowding endpoint.
- **Delay validation:** the moment `current_stop_sequence` advances is an *observed* departure; comparing it with prediction-based delay supports the correctness argument.
- **Skipped stops ↔ alerts:** the 974 `SKIPPED` stops likely match i3 cancelled/relocated stops; matching them checks source consistency.

## 5. Assumptions and open items

1. Snapshot sizes come from one evening sample; rush hour is likely larger. Measure a full day.
2. ~~gzip ratio not yet measured~~ Measured Oct 21: trip updates 1,003 KB → 300 KB gzip (3.3x), 397 KB in our base64 batch format (2.5x); vehicle positions 41 → 13 / 17 KB; i3 502 → 33 / 62 KB. Silver size still to measure on a full day.
3. ~~i3 change rate to be measured~~ Measured (D7): refreshed on the quarter hour, evening sample.
4. i3 authentication assumed identical to GTFS-RT (`apikey`).
5. Quota reset time unknown; detected rather than assumed.
6. The GTFS zip download likely doesn't count against the API quota (not served by `api.stm.info`); unconfirmed.
7. i3 entities assumed to apply together (STM's flat format doesn't specify).
8. ~~GTFS-RT `route_id` and i3 `route_short_name` assumed to match~~ Confirmed Oct 16 (`routes.txt`, all 210 routes).
9. ~~i3 compass direction ↔ GTFS 0/1 mapping to be determined~~ Resolved Oct 16: `directions.txt` maps (`route_id`, `direction_id`) → `direction` (Est/Ouest/Nord/Sud) and `direction_legacy` (EAST/WEST/NORTH/SOUTH); i3's E/W/N/S is the first letter of `direction_legacy`. A few routes have special values (loops, e.g. "Boucle - Secteur Longue-Pointe") to handle explicitly.
10. Team decisions open: on-time definition (proposal: 1 min early to 5 min late), baseline window (56 days, decided Oct 23), retention (raw 2 / curated 63 days).
11. Legal: STM logo forbidden without permission; check the legal notes for attribution requirements.

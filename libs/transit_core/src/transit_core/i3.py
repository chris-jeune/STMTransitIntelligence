"""Normalize STM's i3 service-status JSON into Alerts (analysis 3.4 and D11).

STM's format deviates from GTFS-RT alerts: cause/effect are always null (the cause is only in the
French text), there is no alert ID, informed_entities is a flat list mixing one route (rarely
several), usually one compass direction (E/W/N/S, rarely "North"/"South") and stops given as
stop_code, active_periods is a single object, English text is often null and descriptions can hold
HTML. Two kinds of alert: "Votre arrêt" (stop-level, with a cause) and "Votre ligne" (a line-level
summary, no cause); metro line status ("Service normal du métro") has a route only.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from .schemas import Alert

ALERT_TTL_S = 7 * 86400  # keep an alert 7 days after it was last seen (active or resolved)

# Keyword rules on the accent-folded French description, first match wins (analysis D11).
CAUSE_RULES: tuple[tuple[str, str], ...] = (
    ("independante de notre volonte", "unplanned"),
    ("travaux", "construction"),
    ("conditions de la route", "road_conditions"),
    ("evenement special", "special_event"),
)

_COMPASS = {"E": "EAST", "W": "WEST", "N": "NORTH", "S": "SOUTH"}


def _fold(text: str) -> str:
    """Lowercase without accents, so 'Indépendante' matches 'independante'."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def parse_cause(description_fr: str | None) -> str | None:
    if not description_fr:
        return None
    folded = _fold(description_fr)
    return next((label for keyword, label in CAUSE_RULES if keyword in folded), None)


def clean_text(text: str | None) -> str | None:
    """Strip HTML tags and entities; keep line breaks (descriptions list stops one per line)."""
    if text is None:
        return None
    text = re.sub(r"<br\s*/?>|</p>", "\n", text, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line) or None


def content_hash(payload: Mapping[str, Any]) -> str:
    """Hash of the alerts only: header.timestamp changes on every call, so it can't detect changes."""
    body = json.dumps(payload.get("alerts", []), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def alert_key(route: str, direction: str | None, stop_ids: Iterable[str], start: int | None,
              description_fr: str | None) -> str:
    """Synthetic alert ID (i3 has none): hash(route, direction, stops, start, French text)."""
    parts = [route, direction or "", ",".join(sorted(stop_ids)), str(start or ""), description_fr or ""]
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:16]


def _text(texts: list[dict[str, Any]] | None, language: str) -> str | None:
    return next((t.get("text") for t in texts or [] if t.get("language") == language), None)


def _period(active: Any) -> tuple[int | None, int | None]:
    """STM sends one object; the GTFS-RT standard is a list. Accept both (earliest start, latest end)."""
    periods = active if isinstance(active, list) else [active] if active else []
    starts = [p["start"] for p in periods if p.get("start") is not None]
    ends = [p.get("end") for p in periods]
    end = None if not ends or any(e is None for e in ends) else max(ends)
    return (min(starts) if starts else None), end


@dataclass(slots=True)
class AlertStats:
    alerts: int = 0  # in the payload
    records: int = 0  # Alert rows (one per route of each alert, deduplicated)
    duplicates: int = 0
    no_route: int = 0
    unmapped_stop_codes: int = 0
    unmapped_directions: int = 0  # direction given but not in directions.txt for that route


def parse_alerts(
    payload: Mapping[str, Any] | bytes | str,
    stop_codes: Mapping[str, str],
    directions: Mapping[tuple[str, str], int],
    observed_at: int | None = None,
) -> tuple[list[Alert], AlertStats]:
    """One active Alert per (route, alert). stop_codes: stop_code -> stop_id; directions:
    (route_id, EAST|WEST|NORTH|SOUTH) -> direction_id (see gtfs_static)."""
    if isinstance(payload, (bytes, str)):
        payload = json.loads(payload)
    seen_at = observed_at if observed_at is not None else int(payload.get("header", {}).get("timestamp", 0))
    stats = AlertStats(alerts=len(payload.get("alerts", [])))
    records: dict[tuple[str, str], Alert] = {}

    for a in payload.get("alerts", []):
        entities = a.get("informed_entities") or []
        routes = [e["route_short_name"] for e in entities if e.get("route_short_name")]
        compass = next((e["direction_id"] for e in entities if e.get("direction_id")), None)
        legacy = _COMPASS.get(compass, compass.upper()) if compass else None
        stop_ids = set()
        codes = [e["stop_code"] for e in entities if e.get("stop_code")]
        for code in codes:
            if code in stop_codes:
                stop_ids.add(stop_codes[code])
            else:
                stats.unmapped_stop_codes += 1
        if not routes:
            stats.no_route += 1
            continue
        start, end = _period(a.get("active_periods"))
        description_fr = clean_text(_text(a.get("description_texts"), "fr"))
        for route in routes:
            direction_id = directions.get((route, legacy)) if legacy else None
            if legacy and direction_id is None:
                stats.unmapped_directions += 1
            # keyed on i3's own stop codes, not the mapped stop_ids: the key must not depend on which
            # GTFS version (or subset) did the mapping, or unmapped stops would merge distinct alerts
            key = alert_key(route, legacy, codes, start, description_fr)
            if (route, key) in records:
                stats.duplicates += 1
                continue
            records[(route, key)] = Alert(
                route_short_name=route, alert_key=key, direction_id=direction_id,
                stop_ids=frozenset(stop_ids), cause=parse_cause(description_fr),
                header_fr=clean_text(_text(a.get("header_texts"), "fr")),
                description_fr=description_fr,
                description_en=clean_text(_text(a.get("description_texts"), "en")),
                start=start, end=end, status="active", ttl=seen_at + ALERT_TTL_S,
            )
    stats.records = len(records)
    return list(records.values()), stats


def resolve_alerts(previous: Iterable[Alert], current: Iterable[Alert], now: int) -> list[Alert]:
    """Previously active alerts missing from the current snapshot, marked resolved at `now`.

    i3 has no "resolved" message: an alert simply disappears. Write the returned records.
    """
    active_now = {(a.route_short_name, a.alert_key) for a in current}
    resolved = []
    for a in previous:
        if a.status == "active" and (a.route_short_name, a.alert_key) not in active_now:
            end = now if a.end is None or a.end > now else a.end
            resolved.append(replace(a, status="resolved", end=end, ttl=now + ALERT_TTL_S))
    return resolved

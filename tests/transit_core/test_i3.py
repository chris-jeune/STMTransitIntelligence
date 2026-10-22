import json
from collections import Counter
from pathlib import Path

import pytest

from transit_core.gtfs_static import load_directions, load_stop_codes
from transit_core.i3 import (alert_key, clean_text, content_hash, parse_alerts, parse_cause,
                             resolve_alerts)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
STOPS = {"51825": "51825", "60747": "60747x"}
DIRS = {("10", "SOUTH"): 1, ("10", "NORTH"): 0, ("767", "EAST"): 0}


def alert(entities, fr, en=None, start=1789728840, end=None, header="Votre arrêt"):
    return {"active_periods": {"start": start, "end": end}, "cause": None, "effect": None,
            "informed_entities": entities,
            "header_texts": [{"language": "fr", "text": header}, {"language": "en", "text": None}],
            "description_texts": [{"language": "fr", "text": fr}, {"language": "en", "text": en}]}


def payload(*alerts, ts=1792027819):
    return {"header": {"timestamp": ts}, "alerts": list(alerts)}


@pytest.mark.parametrize("text, cause", [
    ("Cet arrêt est annulé en raison de travaux, à partir du 18 septembre", "construction"),
    ("Cet arrêt est déplacé en raison de travaux de réfection", "construction"),
    ("en raison d'une situation indépendante de notre volonté", "unplanned"),
    ("EN RAISON D'UNE SITUATION INDEPENDANTE DE NOTRE VOLONTE", "unplanned"),
    ("en raison des conditions de la route", "road_conditions"),
    ("en raison d'un événement spécial", "special_event"),
    ("Certains arrêts sont annulés, déplacés ou relocalisés.", None),
    (None, None),
])
def test_parse_cause(text, cause):
    assert parse_cause(text) == cause


def test_clean_text_strips_html_and_keeps_lines():
    assert clean_text("<p>Accès <b>fermé</b>&nbsp;au public</p><br/>51825 (De Lorimier)") == \
        "Accès fermé\xa0au public\n51825 (De Lorimier)"
    assert clean_text(None) is None and clean_text("<p> </p>") is None


def test_parse_alerts_normalizes_entities():
    p = payload(
        alert([{"route_short_name": "10"}, {"direction_id": "S"}, {"stop_code": "51825"}, {"stop_code": "99999"}],
              "Cet arrêt est annulé en raison de travaux."),
        alert([{"route_short_name": "10"}, {"direction_id": "North"}], "Certains arrêts sont annulés.",
              header="Votre ligne"),
        alert([{"route_short_name": "767"}, {"route_short_name": "769"}, {"direction_id": "E"}],
              "Le service sur cette navette est suspendu.", en="Shuttle suspended."),
        alert([{"direction_id": "E"}], "pas de ligne"),
    )
    alerts, stats = parse_alerts(p, STOPS, DIRS)
    by = {(a.route_short_name, a.header_fr): a for a in alerts}
    stop = by[("10", "Votre arrêt")]
    assert (stop.direction_id, stop.stop_ids, stop.cause, stop.status) == (1, frozenset({"51825"}), "construction", "active")
    assert stop.description_en is None and stop.end is None
    assert stop.ttl == 1792027819 + 7 * 86400
    assert by[("10", "Votre ligne")].direction_id == 0  # "North" spelled out
    assert {a.route_short_name for a in alerts} == {"10", "767", "769"}  # multi-route alert -> one per route
    assert by[("767", "Votre arrêt")].direction_id == 0
    assert by[("769", "Votre arrêt")].direction_id is None  # 769 not in directions
    assert (stats.records, stats.no_route, stats.unmapped_stop_codes, stats.unmapped_directions) == (4, 1, 1, 1)


def test_same_alert_twice_is_one_record_and_keys_are_stable():
    a = alert([{"route_short_name": "10"}, {"direction_id": "S"}], "travaux")
    alerts, stats = parse_alerts(payload(a, a), STOPS, DIRS)
    assert len(alerts) == 1 and stats.duplicates == 1
    assert alerts[0].alert_key == alert_key("10", "SOUTH", [], 1789728840, "travaux")
    assert alert_key("10", "SOUTH", ["b", "a"], 1, "x") == alert_key("10", "SOUTH", ["a", "b"], 1, "x")


def test_content_hash_ignores_header_timestamp():
    a = alert([{"route_short_name": "10"}], "travaux")
    assert content_hash(payload(a, ts=1)) == content_hash(payload(a, ts=2))
    assert content_hash(payload(a)) != content_hash(payload(alert([{"route_short_name": "11"}], "travaux")))


def test_resolve_alerts_when_they_disappear():
    a = alert([{"route_short_name": "10"}, {"direction_id": "S"}], "travaux", end=None)
    b = alert([{"route_short_name": "10"}, {"direction_id": "S"}], "autre", end=10)
    before, _ = parse_alerts(payload(a, b), STOPS, DIRS)
    now_alerts, _ = parse_alerts(payload(a), STOPS, DIRS)
    resolved = resolve_alerts(before, now_alerts, now=5000)
    assert [(r.description_fr, r.status, r.end) for r in resolved] == [("autre", "resolved", 10)]
    assert resolve_alerts(before, [], now=5000)[0].end == 5000  # open-ended alert closes now
    assert resolve_alerts(resolved, [], now=6000) == []  # already resolved


def test_fixture_with_subset_gtfs():
    p = json.loads((FIXTURES / "sample_service_status.json").read_text(encoding="utf-8"))
    subset = FIXTURES / "gtfs_subset"
    alerts, stats = parse_alerts(p, load_stop_codes(subset), load_directions(subset))
    assert stats.alerts == 796 and stats.no_route == 0
    # one record per route of each alert: 2 multi-route alerts name 2 and 10 routes
    assert stats.records + stats.duplicates == 796 + 1 + 9
    assert all(a.description_fr is None or "<" not in a.description_fr for a in alerts)
    causes = Counter(a.cause for a in alerts)
    assert causes["construction"] > 400 and causes["unplanned"] > 100
    # the subset GTFS covers routes 13, 202, 470: their stops and directions all map
    mine = [a for a in alerts if a.route_short_name in {"13", "202", "470"}]
    assert mine and all(a.direction_id is not None for a in mine)
    assert all(a.stop_ids for a in mine if a.header_fr == "Votre arrêt")


def test_alert_keys_do_not_depend_on_the_stop_mapping():
    # two alerts that differ only by their stops must stay distinct even when no stop maps
    a = alert([{"route_short_name": "10"}, {"direction_id": "S"}, {"stop_code": "51825"}], "travaux")
    b = alert([{"route_short_name": "10"}, {"direction_id": "S"}, {"stop_code": "51860"}], "travaux")
    mapped, _ = parse_alerts(payload(a, b), STOPS, DIRS)
    unmapped, stats = parse_alerts(payload(a, b), {}, DIRS)
    assert len(unmapped) == 2 and stats.duplicates == 0
    assert {x.alert_key for x in mapped} == {x.alert_key for x in unmapped}

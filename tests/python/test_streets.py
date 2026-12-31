"""Street names and places reach the manifest, and every sign and place stands somewhere sensible."""

import re
from pathlib import Path

import numpy as np
import pytest

from streetkit.geo import Area
from streetkit.osm import parse
from streetkit.streets import KERB_M, _distance_to_line, _inside, load_names, load_places, manifest_lines, place_lines, short_name
from streetkit.tiles import read_manifest, write_manifest

ROOT = Path(__file__).resolve().parents[2]
AREA = ROOT / "tests" / "fixtures" / "area.json"   # a real area: Old Town Fort Collins


def test_names_are_written_as_on_a_sign():
    assert short_name("East Mountain Avenue") == "E Mountain Ave"
    assert short_name("North College Avenue") == "N College Ave"
    assert short_name("Linden Street") == "Linden St"
    assert short_name("East Drive") == "East Dr"
    assert short_name("Old Town Square") == "Old Town Square"


def test_a_place_outside_the_map_is_left_out():
    area = Area.load(AREA)
    assert place_lines(area, [{"name": "Far Off", "lat": "39.7", "lon": "-104.9", "sentence": "Elsewhere."}]) == []


@pytest.mark.parametrize("name", ['A "quoted" place', "A|B", "Caf\u00e9", "back\\slash"])
def test_a_place_must_be_plain_text(name):
    with pytest.raises(ValueError):
        place_lines(Area.load(AREA), [{"name": name, "lat": "40.5877", "lon": "-105.0761", "sentence": "Words."}])


def test_names_keep_their_own_letters_when_the_area_asks():
    from dataclasses import replace
    area = replace(Area.load(AREA), names="unicode")
    place = {"name": "Hanaka\u02bb\u014d\u02bb\u014d", "lat": "40.5877", "lon": "-105.0761", "sentence": "Words."}
    assert place_lines(area, [place])[0].endswith("Hanaka\u02bb\u014d\u02bb\u014d|Words.")
    with pytest.raises(ValueError):
        place_lines(area, [{**place, "name": "A|B"}])


def test_an_area_names_only_known_ways_of_writing(tmp_path):
    import json
    path = tmp_path / "area.json"
    path.write_text(json.dumps({**json.loads(AREA.read_text()), "names": "runes"}))
    with pytest.raises(ValueError, match="names"):
        Area.load(path)


def test_a_place_line_survives_the_manifest(tmp_path):
    area = Area.load(AREA)
    path = tmp_path / "manifest.txt"
    write_manifest(path, area, 1500, {(1, 2): (3, "abc")}, ["place 1.0 2.0 Old Town Square|A sentence."])
    assert read_manifest(path)["place"] == "1.0 2.0 Old Town Square|A sentence."


def test_nearby_finds_what_a_scan_of_every_line_finds():
    import numpy as np
    from streetkit.core.streets import _Nearby

    rng = np.random.default_rng(7)
    lines = [rng.uniform(0, 1000, size=(int(rng.integers(2, 6)), 2)) for _ in range(300)]
    index = _Nearby(lines)
    for _ in range(50):
        centre = rng.uniform(-50, 1050, size=2)
        for reach in (60, 80):
            scan = [l for l in lines if np.abs(l - centre).max(axis=1).min() < reach]
            assert [id(l) for l in index.near(centre, reach)] == [id(l) for l in scan]


def test_nearby_of_nothing_finds_nothing():
    import numpy as np
    from streetkit.core.streets import _Nearby

    assert _Nearby([]).near(np.array([0.0, 0.0]), 80) == []

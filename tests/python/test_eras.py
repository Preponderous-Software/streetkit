"""Eras: one place by several surveys, the buildings each saw, what changed, and tiles shared between eras."""

import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import make_eras_fixture as fixture   # noqa: E402

from streetkit.adapters.era_files import read_changes, read_eras, write_changes   # noqa: E402
from streetkit.core.area import Area   # noqa: E402
from streetkit.core.eras import UNKNOWN, Standing, as_built_then, changes_between, parse_eras, stand, survey_standings   # noqa: E402
from streetkit.core.osm_model import Feature, OsmData   # noqa: E402
from streetkit.adapters.streetkit_tiles_v2 import read_v1_tiles   # noqa: E402
from streetkit.tiles_v2 import convert, convert_eras   # noqa: E402


def test_eras_are_a_list_of_named_surveys():
    eras = parse_eras([{"name": "2013", "lidar_survey": "a"}, {"name": "2020", "lidar_survey": "b"}])
    assert [(e.name, e.survey) for e in eras] == [("2013", "a"), ("2020", "b")]


@pytest.mark.parametrize("bad", [
    [{"name": "2013", "lidar_survey": "a"}],                                                 # one era is no comparison
    [{"name": "2013", "lidar_survey": "a"}, {"name": "2013", "lidar_survey": "b"}],          # names must differ
    [{"name": "../x", "lidar_survey": "a"}, {"name": "2020", "lidar_survey": "b"}],          # a name is a folder
    [{"name": "2013", "lidar_survey": "a"}, {"name": "2020"}],                               # every era names its survey
])
def test_a_bad_era_list_is_refused(bad):
    with pytest.raises(ValueError):
        parse_eras(bad)


def test_area_json_without_eras_has_none(tmp_path):
    path = tmp_path / "area.json"
    base = {"name": "a", "centre_lat": 40.0, "centre_lon": -105.0, "tile_size_m": 100, "tiles_across": 2, "cell_m": 2}
    path.write_text(json.dumps(base))
    assert Area.load(path).eras == ()
    path.write_text(json.dumps({**base, "eras": [{"name": "a1", "lidar_survey": "x"}, {"name": "a2", "lidar_survey": "y"}]}))
    assert [e.name for e in Area.load(path).eras] == ["a1", "a2"]


def test_a_bare_footprint_is_unbuilt_a_roof_is_built_and_a_tree_hides_both():
    assert stand(fixture.lidar(0.0), fixture.BLOCK).built is False
    roofed = stand(fixture.lidar(15.0), fixture.BLOCK)
    assert roofed.built is True and roofed.top == pytest.approx(15.0, abs=0.1)
    grid = fixture.lidar(15.0)
    grid.chunks[0].leafy[:] = 1.0
    assert stand(grid, fixture.BLOCK) == UNKNOWN


def test_a_survey_that_does_not_reach_a_footprint_says_nothing():
    far = np.array([(5000.0, 5000.0), (5010.0, 5000.0), (5010.0, 5010.0), (5000.0, 5010.0)])
    assert stand(fixture.lidar(15.0), far).built is not True


def test_an_era_leaves_out_what_its_survey_saw_bare_and_the_parts_inside_it():
    osm = fixture.osm()
    osm.areas.append(Feature("w9", {"building:part": "yes"}, rings=[fixture.BLOCK + 2.0]))
    then = as_built_then(osm, survey_standings(osm, fixture.lidar(0.0)))
    assert [f.osm_id for f in then.areas] == ["w1"]
    now = as_built_then(osm, survey_standings(osm, fixture.lidar(15.0)))
    assert [f.osm_id for f in now.areas] == ["w1", "w4", "w9"]
    assert then.lines is osm.lines


def test_changes_are_new_gone_taller_and_lower_and_skip_what_a_survey_could_not_judge():
    osm = fixture.osm()
    for i, ring in enumerate([fixture.BLOCK + 100, fixture.BLOCK + 200, fixture.BLOCK + 300], start=10):
        osm.areas.append(Feature(f"w{i}", {"building": "yes"}, rings=[ring]))
    before = {"w1": Standing(True, 4.0), "w4": Standing(False), "w10": Standing(True, 5.0), "w11": Standing(True, 12.0), "w12": Standing(None)}
    after = {"w1": Standing(True, 4.5), "w4": Standing(True, 15.0), "w10": Standing(False), "w11": Standing(True, 6.0), "w12": Standing(True, 9.0)}
    found = {c.osm_id: c for c in changes_between(osm, ("2013", before), ("2020", after))}
    assert {k: v.kind for k, v in found.items()} == {"w4": "new", "w10": "gone", "w11": "lower"}
    assert (found["w4"].top_before, found["w4"].top_after) == (None, 15.0)
    assert (found["w4"].before, found["w4"].after) == ("2013", "2020")


def test_the_changes_file_round_trips(tmp_path):
    osm = fixture.osm()
    changes = changes_between(osm, *[(n, survey_standings(osm, fixture.lidar(h))) for n, h in (("2013", 0.0), ("2020", 15.0))])
    write_changes(tmp_path / "changes.txt", changes)
    (back,) = read_changes(tmp_path / "changes.txt")
    assert (back.kind, back.osm_id, back.top_before, back.top_after) == ("new", "w4", None, 15.0)
    assert back.ring == pytest.approx(fixture.BLOCK, abs=0.05)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    v1 = tmp_path_factory.mktemp("eras")
    fixture.main(v1)
    v2 = tmp_path_factory.mktemp("eras_v2")
    convert_eras(v1, v2)
    return v1, v2


def test_each_era_has_the_buildings_its_survey_saw(built):
    v1, _ = built
    footprints = {name: sum(len(t.footprints) for t in read_v1_tiles(v1 / folder)[1].values()) for name, folder in read_eras(v1 / "eras.txt")}
    assert footprints == {"2013": 1, "2020": 2}   # the block is only in 2020


def test_v2_eras_share_a_store_and_the_tiles_that_did_not_change(built, tmp_path):
    v1, v2 = built
    assert (v2 / "manifest2.txt").read_text() == (v2 / "manifest2-2020.txt").read_text()   # the default is the newest era
    assert (v2 / "manifest2-2013.txt").read_text() != (v2 / "manifest2-2020.txt").read_text()
    assert [name for name, _ in read_eras(v2 / "eras.txt")] == ["2013", "2020"]
    assert (v2 / "changes.txt").exists()
    apart = 0
    for name, folder in read_eras(v1 / "eras.txt"):
        convert(v1 / folder, tmp_path / name)
        apart += len(list((tmp_path / name / "t").rglob("*.tile")))
    assert len(list((v2 / "t").rglob("*.tile"))) < apart   # a tile the block does not touch is one file for both eras


def test_a_build_without_eras_writes_no_era_files(tmp_path):
    from make_fixture import main
    main(tmp_path)
    assert not (tmp_path / "eras.txt").exists() and not (tmp_path / "changes.txt").exists()

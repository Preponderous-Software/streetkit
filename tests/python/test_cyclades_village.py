import numpy as np
import pytest

from streetkit.adapters.osm_xml_file import sanitize
from streetkit.core import cyclades
from streetkit.core.cyclades_lanes import KERB, LANE, RISER, TREAD, lane_faces
from streetkit.core.cyclades_terraces import CUT, Terrace, carve, floor_of
from streetkit.core.osm_model import Feature, OsmData
from streetkit.core.romanise import plain_names, romanise
from streetkit.core.tiles import build_tiles, terrain_grids
from test_cyclades import colours_of, island, square


class Slope:
    """A hillside that rises one metre in every two eastward."""

    spacing = 30.0

    def height(self, east, north):
        return np.asarray(east, float) * 0.5


def test_level_ground_gets_no_ledge():
    assert floor_of(np.array([10.0, 10.2, 10.4])) is None


def test_a_ledge_sits_low_on_the_slope_at_a_whole_level():
    floor = floor_of(np.array([10.0, 14.0]))
    assert 10.0 < floor < 12.5 and floor % 0.75 == 0


def test_the_ground_is_cut_under_a_footprint_and_nowhere_else():
    east, north = np.meshgrid(np.arange(0.0, 20.0), np.arange(20.0, 0.0, -1))
    heights = east * 0.5
    carve(heights, east, north, [Terrace(square(5, 5, 8), 3.0)])
    assert heights[10, 10] == 3.0 - CUT and heights[10, 18] == 9.0


def test_houses_on_a_slope_stand_on_ledges_and_the_terrain_is_cut_for_them():
    area = island()
    osm = OsmData(areas=[Feature("w1", {"building": "yes"}, rings=[square(595, 95, 30)])])
    tiles, datum = build_tiles(area, osm, Slope())
    (terrace,) = tiles[(0, 0)].terraces
    assert cyclades.PAVING in colours_of(tiles[(0, 0)].meshes["buildings"])
    _, cut, _ = terrain_grids(area, tiles[(0, 0)], [], Slope(), datum)
    tiles[(0, 0)].terraces = []
    _, plain, _ = terrain_grids(area, tiles[(0, 0)], [], Slope(), datum)
    assert (cut <= plain).all() and (cut < plain - 1).any()
    assert cut[cut < plain].max() <= terrace.floor


def test_a_windmill_is_a_tower_with_sails_and_no_house():
    osm = OsmData(areas=[Feature("w1", {"building": "yes", "man_made": "windmill"}, rings=[square(600, 100, 6)])])
    stats = {}
    tiles, _ = build_tiles(island(), osm, Slope(), stats=stats)
    assert stats["roof windmill"] == 1 and not tiles[(0, 0)].terraces


def test_a_way_keeps_that_it_is_a_windmill_only_when_asked(tmp_path):
    raw = tmp_path / "osm.osm"
    raw.write_text('<osm><node id="1" lat="36" lon="25"/><way id="2"><nd ref="1"/><tag k="building" v="yes"/>'
                   '<tag k="man_made" v="windmill"/></way></osm>')
    plain, kept = tmp_path / "a.osm", tmp_path / "b.osm"
    sanitize([raw], plain)
    sanitize([raw], kept, keep_way=cyclades.keep_way)
    assert "windmill" not in plain.read_text() and "windmill" in kept.read_text()


def test_a_lane_has_kerbs_and_a_steep_one_has_stairs():
    line = np.array([[0.0, 0.0], [10.0, 0.0]])
    level = {rgb for _, rgb in lane_faces(line, 2.0, False, lambda e, n: e * 0.0)}
    steep = {rgb for _, rgb in lane_faces(line, 2.0, False, lambda e, n: e * 0.5)}
    assert level == {LANE, KERB} and steep == {TREAD, KERB, RISER}


@pytest.mark.parametrize("greek, latin", [("Οίας", "Oias"), ("Ερυθρού Σταυρού", "Erythrou Stavrou"), ("Αγίου Ιωάννη", "Agiou Ioanni"),
                                          ("Υπαπαντής", "Ypapantis"), ("ΔΕΚΙΓΑΛΑ", "DEKIGALA"), ("Μπλε Ευαγγελίστρια", "Ble Evangelistria"),
                                          ("Main Road", "Main Road"), ("25ης Μαρτίου", "25is Martiou")])
def test_greek_names_become_latin(greek, latin):
    assert romanise(greek) == latin


def test_a_name_the_font_cannot_draw_is_left_out():
    assert plain_names({"1": "Οία", "2": "风车"}) == {"1": "Oia"}

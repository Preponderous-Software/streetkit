"""Tree shapes: a conifer is a negative crown in the tile, chosen by OSM's leaf type or by the area's terrain."""

import numpy as np
import pytest

from streetkit.adapters.streetkit_tiles import StreetkitTiles, TREE, tile_name
from streetkit.build import build_all
from streetkit.core.area import Area
from streetkit.core.osm_model import Feature, OsmData
from streetkit.core.trees import Stands, leaf_class


class FlatDem:
    spacing = 10.0

    def height(self, east, north):
        return np.asarray(east, np.float64) * 0.0 + 1500.0


def square(x0, y0, x1, y1):
    return np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], float)


def trees_of(tile_path, count):
    data = tile_path.read_bytes()
    return np.frombuffer(data[len(data) - count * TREE.size:], np.float32).reshape(count, 8)


def build(tmp_path, monkeypatch, terrain, osm):
    monkeypatch.setattr(Area, "centre_utm", lambda self: (1000.0, 2000.0))
    area = Area("t", 0.0, 0.0, 100.0, 2, 10.0, terrain=terrain)
    build_all(area, osm, FlatDem(), StreetkitTiles(tmp_path))
    return trees_of(tmp_path / tile_name(10, 19), sum(1 for f in osm.points))


def mapped(tags):
    return OsmData(points=[Feature("n1", {"natural": "tree", **tags}, point=(1040.0, 1940.0))])


def test_leaf_type_and_wood_say_the_shape():
    assert leaf_class({"leaf_type": "needleleaved"}) == 1 and leaf_class({"wood": "coniferous"}) == 1
    assert leaf_class({"leaf_type": "broadleaved"}) == 0 and leaf_class({"wood": "deciduous"}) == 0
    assert leaf_class({"leaf_type": "mixed"}) == 2 and leaf_class({}) is None and leaf_class({"leaf_type": "palm"}) is None


def test_a_town_keeps_its_round_trees_and_a_mountain_defaults_to_cones(tmp_path, monkeypatch):
    (town,) = build(tmp_path / "a", monkeypatch, "", mapped({}))
    (hill,) = build(tmp_path / "b", monkeypatch, "mountain", mapped({}))
    assert town[4] > 0 and hill[4] < 0
    assert hill[3] == town[3] and abs(hill[4]) == pytest.approx(hill[3] * 0.15)
    assert hill[5:].max() < town[5:].max()      # conifers are the darker green


def test_a_mapped_leaf_type_beats_the_default(tmp_path, monkeypatch):
    (broad,) = build(tmp_path / "a", monkeypatch, "mountain", mapped({"leaf_type": "broadleaved"}))
    (cone,) = build(tmp_path / "b", monkeypatch, "", mapped({"leaf_type": "needleleaved"}))
    assert broad[4] > 0 and cone[4] < 0


def test_the_wood_a_tree_stands_in_decides_and_the_smallest_wood_wins():
    osm = OsmData(areas=[Feature("big", {"natural": "wood", "leaf_type": "needleleaved"}, rings=[square(0, 0, 100, 100)]),
                         Feature("small", {"landuse": "forest", "wood": "deciduous"}, rings=[square(40, 40, 60, 60)]),
                         Feature("plain", {"natural": "wood"}, rings=[square(200, 0, 300, 100)])])
    stands = Stands(osm, default_conifer=False)
    inside_big, inside_small, in_plain, nowhere = stands.conifers([10, 50, 250, 500], [10, 50, 50, 500])
    assert (inside_big, inside_small, in_plain, nowhere) == (True, False, False, False)
    assert Stands(osm, default_conifer=True).conifers([250, 500], [50, 500]).tolist() == [True, True]


def test_a_mixed_wood_is_both_and_the_same_every_time():
    osm = OsmData(areas=[Feature("m", {"natural": "wood", "leaf_type": "mixed"}, rings=[square(0, 0, 1000, 1000)])])
    east, north = np.arange(0.5, 400.0), np.full(400, 5.5)
    first = Stands(osm, False).conifers(east, north)
    assert 0.3 < first.mean() < 0.7 and (first == Stands(osm, False).conifers(east, north)).all()


def test_exporters_read_the_crown_as_a_width(tmp_path, monkeypatch):
    from streetkit.export.tile_reader import read_tile
    build(tmp_path, monkeypatch, "mountain", mapped({}))
    (tree,) = read_tile(tmp_path / tile_name(10, 19)).trees
    assert tree[4] > 0

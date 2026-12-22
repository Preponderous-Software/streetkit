import json

import numpy as np
import pytest

from streetkit.adapters.osm_xml_file import sanitize
from streetkit.core import cyclades
from streetkit.core.area import Area
from streetkit.core.mesh import Mesh
from streetkit.core.osm_model import Feature, OsmData
from streetkit.core.tiles import build_tiles, terrain_grids


class Flat:
    """A DEM at sea level west of x = 500 and 40 m up east of it."""

    spacing = 30.0

    def height(self, east, north):
        return np.where(np.asarray(east, float) < 500.0, 0.0, 40.0)


def square(x, y, side):
    return np.array([[x, y], [x + side, y], [x + side, y + side], [x, y + side]], float)


def island(style="cyclades"):
    return Area("t", 36.0, 25.0, 1000.0, 1, 10.0, keys=((0, 0),), epsg=32635, style=style)


def colours_of(mesh):
    return {tuple(c) for c in mesh.colors}


def test_an_unknown_style_is_refused(tmp_path):
    path = tmp_path / "area.json"
    path.write_text(json.dumps({"name": "t", "centre_lat": 36, "centre_lon": 25, "tile_size_m": 500, "tiles_across": 1,
                                "cell_m": 5, "style": "tuscan"}))
    with pytest.raises(ValueError, match="style"):
        Area.load(path)


def test_a_church_gets_a_blue_dome_and_a_house_does_not():
    osm = OsmData(areas=[Feature("w1", {"building": "church"}, rings=[square(600, 100, 10)]),
                         Feature("w2", {"building": "yes"}, rings=[square(700, 100, 8)])])
    stats = {}
    tiles, _ = build_tiles(island(), osm, Flat(), stats=stats)
    mesh = tiles[(0, 0)].meshes["buildings"]
    assert stats["roof dome"] == 1
    assert cyclades.DOME in colours_of(mesh) and cyclades.BLUE in colours_of(mesh)
    dome = np.array([p for p, c in zip(mesh.positions, mesh.colors) if c == cyclades.DOME])
    assert 600 <= dome[:, 0].min() and dome[:, 0].max() <= 610


def test_without_the_style_there_is_no_dome():
    osm = OsmData(areas=[Feature("w1", {"building": "church"}, rings=[square(600, 100, 10)])])
    tiles, _ = build_tiles(island(""), osm, Flat())
    assert cyclades.DOME not in colours_of(tiles[(0, 0)].meshes["buildings"])


def test_a_worship_node_inside_a_footprint_names_it_a_church():
    ring = square(0, 0, 10)
    assert cyclades.is_church({"building": "yes"}, ring, [(5.0, 5.0)])
    assert not cyclades.is_church({"building": "yes"}, ring, [(50.0, 50.0)])


def test_sea_level_is_water_and_high_ground_is_not():
    area = island()
    tiles, datum = build_tiles(area, OsmData(), Flat())
    _, _, colours = terrain_grids(area, tiles[(0, 0)], [], Flat(), datum)
    sea, land = colours[50, 10].astype(int), colours[50, 90].astype(int)
    assert sea[2] > sea[0] + 80
    assert land[0] >= land[2]


def test_a_vault_is_a_closed_half_ellipse_above_the_eave():
    mesh = Mesh()
    look = cyclades.look_of({}, "w1", False)
    cyclades.vault(cyclades.Builder(mesh), (0.0, 0.0, 8.0, 4.0), 0.0, 3.0, look)
    heights = [p[1] for p in mesh.positions]
    assert min(heights) == pytest.approx(3.0) and max(heights) == pytest.approx(4.5)


def test_sanitize_keeps_a_worship_node_only_when_asked(tmp_path):
    raw = tmp_path / "osm.osm"
    raw.write_text('<osm><node id="1" lat="36" lon="25"><tag k="amenity" v="place_of_worship"/>'
                   '<tag k="name" v="Somewhere"/></node></osm>')
    plain, kept = tmp_path / "a.osm", tmp_path / "b.osm"
    assert sanitize([raw], plain)["nodes"] == 0
    assert sanitize([raw], kept, cyclades.keep_node)["nodes"] == 1
    text = kept.read_text()
    assert "place_of_worship" in text and "Somewhere" not in text

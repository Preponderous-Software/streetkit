from pathlib import Path

import numpy as np
import pytest

from streetkit.adapters.osm_xml_file import sanitize
from streetkit.adapters.streetkit_tiles import StreetkitTiles
from streetkit.adapters.streetkit_tiles_v2 import HEADER as V2_HEADER, encode_tile, read_v1_tile, read_v1_tiles
from streetkit.build import build_all
from streetkit.core import lod, tropical, tropical_buildings, tropical_shore
from streetkit.core.lidar import Chunk, Lidar
from streetkit.core.osm_model import Feature, OsmData
from streetkit.core.tiles import build_overview, build_tiles, painted_areas, terrain_grids
from streetkit.core.trees import CONIFER, EVERGREEN, PALM
from streetkit.core.tropical_trees import shape_of
from streetkit.export.tile_reader import read_tile
from test_tropical_unchanged import Coast, box, coast, coast_map


def tile_colours(area, osm, dem, key=(0, 0)):
    tiles, datum = build_tiles(area, osm, dem)
    return terrain_grids(area, tiles[key], painted_areas(osm, "", area.style), dem, datum)[2].astype(int)


def test_the_water_is_pale_by_the_shore_and_ends_in_the_open_sea_colour():
    class Wide:
        spacing = 10.0
        def height(self, east, north):
            return np.where(np.asarray(east, float) < 3500.0, 0.0, 2.0)
    area = coast(style="tropical").__class__(**{**coast(style="tropical").__dict__, "tile_size": 4000.0, "cell": 20.0})
    row = tile_colours(area, OsmData(), Wide())[100]
    near, far = row[172], row[60]                                        # 60 m and 2300 m from the shore
    assert near[1] > near[0] + 60 and near[1] >= near[2] - 30 and near.sum() > far.sum() + 120
    assert tuple(far) == tropical_shore.SEA_FAR
    assert tuple(row[178]) != tuple(row[172])


def test_the_strip_beside_the_water_is_sand_and_wet_sand_is_darker():
    osm = OsmData(areas=[Feature("w1", {"natural": "beach"}, rings=[box(150, 60, 60, 300)])])
    colours = tile_colours(coast(style="tropical"), osm, Coast())
    dry = colours[50, 38]                                                # 4 m above the sea
    assert dry[0] > dry[1] > dry[2] and dry.sum() > 500
    here = np.array([[50.0]]), np.array([[50.0]])
    wet, dry = (tropical_shore.sand_colour(*here, np.array([[up]])).sum() for up in (0.9, 4.0))
    assert wet < dry - 30


def test_the_sea_floor_lies_under_the_sea_and_the_beach_stays_as_surveyed():
    above = np.array([-0.5, 0.0, 0.4, 0.69, 0.7, 1.0, 1.3, 1.31, 5.0])
    built = tropical_shore.under_water(above)
    assert (np.diff(built) > 0).all() and (built <= above + 1e-9).all()
    assert (built[above < 0.7] < 0.07).all() and (built[above >= 1.3] == above[above >= 1.3]).all()


def test_a_wave_the_survey_caught_is_taken_out_and_the_beach_is_not():
    x = np.arange(0.0, 200.0, 4.0)
    beach = np.maximum(0.0, (x - 120.0) * 0.1)
    wave = np.where(np.abs(x - 100.0) <= 6.0, 0.9, 0.0)
    flat = np.tile(beach, (40, 1))
    assert tropical_shore.waves_in(flat, 4.0) == pytest.approx(0.0, abs=1e-6)
    assert tropical_shore.waves_in(np.tile(beach + wave, (40, 1)), 4.0) == pytest.approx(np.tile(wave, (40, 1)), abs=1e-6)


def test_neighbouring_tiles_and_the_overview_agree():
    area = coast(style="tropical")
    area = area.__class__(**{**area.__dict__, "keys": ((0, 0), (1, 0), (0, 1), (1, 1))})
    osm, dem = OsmData(areas=coast_map().areas[2:]), Coast()              # no roofs or roads, which tint the overview
    tiles, datum = build_tiles(area, osm, dem)
    painted = painted_areas(osm, "", "tropical")
    grids = {k: terrain_grids(area, tiles[k], painted, dem, datum)[2] for k in tiles}
    assert (grids[(0, 0)][:, -1] == grids[(1, 0)][:, 0]).all()
    assert (grids[(0, 0)][0] == grids[(0, 1)][-1]).all()
    over = build_overview(area, osm, painted, dem, datum).colours
    assert (np.abs(over[50:, :51].astype(int) - grids[(0, 0)][::2, ::2]) <= 1).mean() > 0.9


def test_a_steep_shore_is_dark_rock_and_the_water_beside_it_is_darker():
    class Headland:
        spacing = 5.0
        def height(self, east, north):
            east, north = np.asarray(east, float), np.asarray(north, float)
            rise = np.where(north > 750.0, 0.9, 0.05)                    # a cliff in the north, a beach in the south
            return np.clip((east - 750.0) * rise, 0.0, 30.0)
    area = coast(style="tropical")
    area = area.__class__(**{**area.__dict__, "keys": tuple((i, j) for i in range(3) for j in range(3))})     # its middle, clear of the edge
    colours = tile_colours(area, OsmData(), Headland(), (1, 1))
    rock, beach = colours[20, 53], colours[80, 53]
    assert rock.sum() < 260 < beach.sum()
    assert colours[10:40, 44:49].sum() < colours[60:90, 44:49].sum()


def test_the_map_paints_golf_coffee_and_lawns():
    osm = OsmData(areas=[Feature("w1", {"golf": "bunker", "natural": "sand"}, rings=[box(400, 200, 30, 30)]),
                         Feature("w2", {"landuse": "orchard"}, rings=[box(300, 60, 100, 60)]),
                         Feature("w3", {"leisure": "golf_course"}, rings=[box(380, 180, 100, 100)])])
    colours = tile_colours(coast(style="tropical"), osm, Coast())
    assert tuple(colours[100 - 43, 83]) == tropical.BUNKER
    lawn = colours[100 - 50, 90]
    assert lawn[1] > lawn[0] and lawn[1] > lawn[2] + 40
    rows = colours[100 - 18, 62:78]                                       # across the plot: shrubs and red-brown soil
    assert len(np.unique(rows, axis=0)) > 2
    dry = colours[10, 60]
    assert dry[0] > dry[1] > dry[2]


def test_a_pool_is_a_bright_sheet_in_a_pale_deck_and_a_track_is_earth():
    tiles, _ = build_tiles(coast(style="tropical"), coast_map(), Coast())
    mesh = tiles[(0, 0)].meshes["paths"]
    seen = {tuple(c) for c in mesh.colors}
    assert {tropical.POOL, tropical.POOL_DECK, tropical.OLD_WALK, tropical.EARTH} <= seen
    assert all(n[1] > 0.99 for n, c in zip(mesh.normals, mesh.colors) if c == tropical.POOL)
    assert len(mesh.positions) % 4 == 0 and len(mesh.indices) == len(mesh.positions) * 3 // 2      # all of it quads


def test_an_inland_area_has_no_sea(tmp_path):
    class Inland:
        spacing = 10.0
        def height(self, east, north):
            return np.full(np.shape(east), 300.0)
    assert build_all(coast(style="tropical"), coast_map(), Inland(), StreetkitTiles(tmp_path))["written"] == 1


def test_sanitize_keeps_golf_and_what_is_planted(tmp_path):
    raw = tmp_path / "osm.osm"
    raw.write_text('<osm><node id="1" lat="20.9" lon="-156.7"><tag k="natural" v="tree"/><tag k="genus" v="Cocos"/>'
                   '<tag k="name" v="Somewhere"/></node><node id="2" lat="20.9" lon="-156.6"/>'
                   '<way id="3"><nd ref="1"/><nd ref="2"/><tag k="golf" v="fairway"/><tag k="operator" v="x"/></way></osm>')
    plain, kept = tmp_path / "a.osm", tmp_path / "b.osm"
    sanitize([raw], plain)
    sanitize([raw], kept, tropical.keep_node, tropical.keep_way)
    assert "Cocos" not in plain.read_text() and "golf" not in plain.read_text()
    assert "Cocos" in kept.read_text() and "fairway" in kept.read_text()
    assert "Somewhere" not in kept.read_text() and "operator" not in kept.read_text()


def test_palms_go_by_the_map_then_by_their_shape_then_by_where_they_stand():
    ground = tropical.ground_of(coast(style="tropical"), coast_map(), Coast())
    by_sea, slope = (180.0, 200.0), (480.0, 480.0)
    shape = lambda at, height, crown, **tags: shape_of(ground, *at, height, crown, tags)
    assert shape(by_sea, 14.0, 6.0, genus="Cocos") == PALM and shape(by_sea, 14.0, 2.6, species="Samanea saman") == EVERGREEN
    assert shape(by_sea, 14.0, 2.6, leaf_type="broadleaved") == EVERGREEN and shape(slope, 14.0, 2.6, leaf_type="needleleaved") == CONIFER
    assert shape(by_sea, 14.0, 2.6) == PALM and shape(by_sea, 14.0, 7.0) == EVERGREEN
    assert shape(by_sea, 3.0, 0.7) == EVERGREEN                                     # a shrub
    assert shape(slope, 14.0, 2.6) == EVERGREEN                                     # nobody plants palms up there
    lots = [shape_of(ground, 170.0 + i, 200.0 + 3 * i, 11.0, None) for i in range(40)]
    assert 20 <= lots.count(PALM) < 40


def test_a_tree_row_is_planted_where_there_is_no_lidar():
    osm = OsmData(lines=[Feature("w1", {"natural": "tree_row"}, line=np.array([[180.0, 100.0], [180.0, 170.0]]))])
    trees = build_tiles(coast(style="tropical"), osm, Coast())[0][(0, 0)].trees
    assert len(trees) == 11 and {t[5] for t in trees} <= {PALM, EVERGREEN}


def test_a_tile_says_which_trees_are_palms_and_an_older_reader_still_reads_it(tmp_path):
    build_all(coast(style="tropical"), coast_map(), Coast(), StreetkitTiles(tmp_path))
    data = (tmp_path / "0_0.tile").read_bytes()
    tile = read_v1_tile(data)
    assert len(tile.trees) == 2 and tile.tree_shapes[1] == 0 and tile.trees[1, 4] < 0    # the needleleaved one is a conifer
    assert tile.tree_shapes[0] in (1, 2) and tile.trees[0, 4] > 0
    assert data[-12:-8] == b"TSHP" and len(data) % 4 == 0
    cut = read_v1_tile(data[:-12])                                                        # what a reader that stops at the trees sees
    assert (cut.trees == tile.trees).all() and not cut.tree_shapes.any()
    assert len(read_tile(tmp_path / "0_0.tile").trees) == 2                               # the exporters' reader
    v2 = encode_tile(tile)
    assert V2_HEADER.unpack_from(v2)[-1] == 1 and v2.endswith(data[-12:])


def test_a_tropical_set_becomes_a_pyramid_that_keeps_its_palms(tmp_path):
    build_all(coast(style="tropical"), coast_map(), Coast(), StreetkitTiles(tmp_path / "v1"))
    below = read_v1_tiles(tmp_path / "v1")[1]
    parent = lod.coarsen(below, 1, 0, 0)
    assert parent.trees.shape == (2, 8) and sorted(parent.tree_shapes) == sorted(below[(0, 0)].tree_shapes)
    assert V2_HEADER.unpack_from(encode_tile(parent))[-1] == 1


def test_a_far_cluster_is_a_palm_when_most_of_its_trees_are():
    row = lambda x, shape: [x, 0.0, 1.0, 12.0, 2.5, 0.3, 0.4, 0.2, shape]
    trees = np.array([row(1, 1), row(2, 1), row(3, 0), row(40, 2)], np.float32)
    assert lod.thin_trees(trees, 2)[:, 8].tolist() == [1, 2] and lod.thin_trees(trees[:, :8], 2).shape == (2, 8)


def test_a_tower_has_a_balcony_a_storey_and_keeps_its_height():
    def faces(levels):
        osm = OsmData(areas=[Feature("w1", {"building": "hotel", "building:levels": levels}, rings=[box(300, 100, 50, 18)])])
        return build_tiles(coast(style="tropical"), osm, Coast())[0][(0, 0)].meshes["buildings"]
    six, nine = faces("6"), faces("9")
    recess = lambda mesh: {round(p[1], 1) for p, c in zip(mesh.positions, mesh.colors) if tuple(c) == tropical_buildings.RECESS}
    assert len(recess(nine)) >= len(recess(six)) + 6                                # a band's foot and its top, three storeys more
    top = lambda mesh: max(p[1] for p in mesh.positions)
    assert abs(top(nine) - top(six) - 3 * 3.2) < 0.01
    x = [p[0] for p in six.positions]
    assert max(x) - min(x) < 50 + 2 * tropical_buildings.LANAI_M + 0.1


def test_a_low_building_gets_a_hipped_roof_unless_the_map_says_otherwise():
    def roof(**tags):
        stats = {}
        build_tiles(coast(style="tropical"), OsmData(areas=[Feature("w1", {"building": "yes", **tags}, rings=[box(300, 100, 30, 18)])]), Coast(), stats=stats)
        return {k for k in stats if k.startswith("roof") and stats[k]}
    assert roof() == {"roof hip"} and roof(**{"roof:shape": "flat"}) == {"roof flat"} and roof(**{"building:levels": "9"}) == {"roof flat"}


def test_walls_follow_the_lidar():
    height = np.zeros((500, 500), np.float32)
    height[382:400, 300:350] = 31.0                                                  # 31 m over a footprint the map calls one storey
    lidar = Lidar(Chunk(height, np.zeros_like(height), 1.0, 0.0, 500.0))
    osm = OsmData(areas=[Feature("w1", {"building": "hotel", "building:levels": "1"}, rings=[box(300, 100, 50, 18)])])
    stats = {}
    mesh = build_tiles(coast(style="tropical"), osm, Coast(), lidar, stats=stats)[0][(0, 0)].meshes["buildings"]
    ys = [p[1] for p in mesh.positions]
    assert stats["height from lidar"] == 1 and 31.0 <= max(ys) - min(ys) < 45.0


def test_the_header_an_app_reads_has_the_tiles_sea():
    text = (Path(__file__).parents[2] / "include/streetkit/tropical.h").read_text()
    assert "kTropicalSeaSrgb[3] = {%d, %d, %d};" % tropical_shore.SEA_FAR in text
    assert f"kTropicalSeaLevel = {tropical_shore.SEA_LEVEL}f;" in text


def test_a_slanting_edge_of_an_area_is_a_blend_and_not_steps():
    east, north = np.meshgrid(np.arange(0.0, 60.0, 2.0), np.arange(60.0, 0.0, -2.0))
    ring = np.array([[5.0, 5.0], [55.0, 20.0], [55.0, 50.0], [5.0, 50.0]])
    share = tropical.share_inside(east, north, ring, 2.0)
    slant = 5.0 + (east - 5.0) * 0.3
    above = (north - slant) * np.cos(np.arctan(0.3))                       # metres from the slanting edge
    near = (np.abs(above) < 2.0) & (east > 8.0) & (east < 52.0)
    assert share[near] == pytest.approx(0.5 + above[near] / 4.0, abs=1e-5)
    assert share[15, 15] == 1.0 and share[0, 0] == 0.0


def test_a_road_is_as_wide_as_its_lanes_with_concrete_along_both_edges():
    assert tropical.way_width({"lanes": "2"}, 4) == pytest.approx(6.6) and tropical.way_width({}, 4) == 4
    assert tropical.way_width({"lanes": "2"}, 9) == 9 and tropical.way_width({"lanes": "many"}, 4) == 4
    quads = np.array(list(tropical.gutter_quads(np.array([(0.0, 0.0), (10.0, 0.0)]), 6.0)))
    off = np.abs(quads[..., 1])
    assert off.min() == pytest.approx(3.0) and off.max() == pytest.approx(3.0 + tropical.GUTTER_M) and {1.0, -1.0} == set(np.sign(quads[..., 1]).ravel())


def test_a_path_is_pale_only_where_it_is_new_concrete():
    assert tropical.way_colour({"highway": "footway", "surface": "concrete"}, True) == tropical.WALK
    assert tropical.way_colour({"highway": "footway", "footway": "sidewalk"}, True) == tropical.WALK
    assert tropical.way_colour({"highway": "footway"}, True) == tropical.OLD_WALK

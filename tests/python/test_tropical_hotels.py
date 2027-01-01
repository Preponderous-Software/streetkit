"""Hotels whose lanais the map describes: hollows inside the outline, railed or behind solid parapets, and only when asked for."""
from types import SimpleNamespace

import numpy as np
import pytest

from streetkit.core import tropical_buildings, tropical_hotels as hotels
from streetkit.core.buildings import GLASS, plan_building
from streetkit.core.lidar import Chunk, Lidar
from streetkit.core.mesh import Mesh

TOWER = {"building": "hotel", "height": "30", "lanai": "open", "building:colour": "#f0e0d0"}
WALL = (240, 224, 208)


def box(w, h):
    return np.array([(0, 0), (w, 0), (w, h), (0, h)], float)


def drawn(ring, tags, lidar=None, holes=()):
    plan = plan_building(np.asarray(ring, float), list(holes), tags, "w1", lidar, lambda e, n: np.zeros(np.shape(e)), np.zeros(2), 0.0)
    tropical_buildings.settle(plan, tags)
    mesh = Mesh()
    tropical_buildings.draw(mesh, plan, tropical_buildings.look_of(plan, tags, "w1", "block", None, False), lambda a, c: False, lambda a, c: False)
    return plan, np.array(mesh.positions), np.array(mesh.normals), np.array(mesh.colors), len(mesh.indices) // 3


def of(colour, colours):
    return (colours == np.array(colour)).all(axis=1)


def test_the_glass_stands_inside_the_outline_and_the_height_is_the_maps():
    _, at, _, colours, _ = drawn(box(60, 20), TOWER)
    assert at[:, 0].min() >= -0.13 and at[:, 0].max() <= 60.13 and -0.13 <= (-at[:, 2]).min() and (-at[:, 2]).max() <= 20.13
    assert at[:, 1].max() == pytest.approx(30 + hotels.PARAPET_M)
    glass = -at[of(hotels.RECESS, colours), 2]
    assert set(np.round(glass, 1)) == {1.5, 18.5}                                      # the two long walls, LANAI_M in


def test_the_levels_say_how_many_storeys_when_they_are_likely():
    assert hotels.storeys(30.0, hotels.LOBBY_M, 10)[0] == 9
    count, storey = hotels.storeys(30.0, hotels.LOBBY_M, 3)                            # three storeys of ten metres each are not
    assert count == 9 and hotels.LIKELY_M[0] < storey < hotels.LIKELY_M[1]


def test_a_band_has_no_railing_and_an_open_lanai_has():
    rails = lambda lanai: of(hotels.RAILING, drawn(box(60, 20), {**TOWER, "lanai": lanai})[3]).sum()
    assert rails("band") == 0 and rails("open") > 0


def test_the_ends_are_plain_unless_the_map_says_otherwise():
    def on_the_end(**tags):
        _, at, normals, colours, _ = drawn(box(60, 20), {**TOWER, **tags})
        return (of(hotels.RAILING, colours) & (normals[:, 0] > 0.9)).any(), (of(GLASS, colours) & (normals[:, 0] > 0.9)).any()
    assert on_the_end() == (False, True) and on_the_end(**{"lanai:ends": "yes"}) == (True, False)


def test_a_curved_front_is_one_wall_with_lanais_all_along():
    turn = np.linspace(0, np.pi / 2, 13)
    outer = [(100 * np.cos(t), 100 * np.sin(t)) for t in turn]
    inner = [(85 * np.cos(t), 85 * np.sin(t)) for t in turn[::-1]]
    ring = np.array(outer + inner)
    has = [w[0] for w in hotels.long_walls(ring, False)]
    assert sum(has) == 24 and not has[12] and not has[25]


def test_a_front_in_pieces_has_lanais_on_the_short_ones_too():
    ring = np.array([(0, 0), (40, 0), (40, 2), (52, 2), (52, 20), (0, 20)], float)
    assert [w[0] for w in hotels.long_walls(ring, False)] == [True, False, True, False, True, False]


def test_a_higher_block_in_the_survey_has_storeys_of_its_own_and_a_machine_room_has_not():
    def panes(extra):
        height = np.zeros((60, 120), np.float32)
        height[10:40, 10:110] = 20.0
        height[15:35, 40:70] = 20.0 + extra
        lidar = Lidar(Chunk(height, np.zeros_like(height), 1.0, 0.0, 60.0))
        tags = {k: v for k, v in TOWER.items() if k != "height"}
        plan, at, _, colours, _ = drawn(box(100, 30) + [10, 20], tags, lidar)
        assert plan.steps
        return (of(hotels.RECESS, colours) & (at[:, 1] > 20.5)).sum()
    assert panes(10.0) > 0 and panes(3.5) == 0


def test_a_hipped_roof_over_wings_rises_to_what_was_measured():
    wings = np.array([(0, 0), (60, 0), (60, 18), (18, 18), (18, 70), (0, 70)], float)
    _, at, _, _, _ = drawn(wings, {**TOWER, "height": "24", "roof:shape": "hipped", "roof:height": "4"})
    assert at[:, 1].max() == pytest.approx(24)
    top = at[at[:, 1] > 23.9]
    assert top[:, 0].min() > 3 and top[:, 0].max() < 57


def test_a_light_well_stays_open():
    well = np.array([(20, 8), (20, 22), (40, 22), (40, 8)], float)
    _, at, normals, _, _ = drawn(box(60, 30), TOWER, holes=[well])
    roof = at[(normals[:, 1] > 0.9) & (np.abs(at[:, 1] - 30) < 0.01)]
    assert {(20.0, 8.0), (40.0, 22.0)} <= {(round(x, 1), round(-z, 1)) for x, _, z in roof}


def test_it_is_as_light_as_the_plain_hotel():
    plain = {k: v for k, v in TOWER.items() if k != "lanai"}
    assert drawn(box(60, 20), TOWER)[4] < 1.5 * drawn(box(60, 20), plain)[4]


def test_without_the_tag_a_hotel_is_what_it_was():
    plan = drawn(box(60, 20), {"building": "hotel", "height": "30"})[0]
    assert plan.special is None


def test_a_hotels_own_rim_is_not_a_row_of_palms():
    height = np.zeros((60, 120), np.float32)
    height[20:40, 20:80] = 30.0
    lidar = Lidar(Chunk(height, np.zeros_like(height), 1.0, 0.0, 60.0))
    height[10, 50], height[41, 50], height[41, 60] = 30.0, 29.0, 12.0                   # a tall palm 10 m off, the rim, a low palm by the wall
    nowhere = lambda e, n: np.zeros(len(e), bool)
    east, north = np.array([50.5, 50.5, 60.5]), 60.0 - np.array([10.5, 41.5, 41.5])
    osm = lambda tags: SimpleNamespace(areas=[SimpleNamespace(tags=tags, rings=[box(60, 20) + [20, 20]])])
    assert hotels.with_edges(nowhere, osm(TOWER), lidar)(east, north).tolist() == [False, True, False]
    assert hotels.with_edges(nowhere, osm({"building": "hotel"}), lidar) is nowhere

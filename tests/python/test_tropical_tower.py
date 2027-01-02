"""A tower with round lanais: a slab, a thin rail and a narrow glass door to a room, where the map's tags put them."""
import numpy as np
import pytest

from streetkit.core import tropical_buildings, tropical_tower as tower
from streetkit.core.buildings import GLASS, plan_building
from streetkit.core.mesh import Mesh

TAGS = {"building": "hotel", "height": "31.5", "roof:shape": "flat", "lanai": "round"}
SHAFT = {"shaft:direction": "180", "shaft:offset": "5", "shaft:width": "10", "shaft:depth": "8", "shaft:height": "37"}
BOX = np.array([(0, 0), (78, 0), (78, 18), (0, 18)], float)


def drawn(tags, party=lambda a, c: False, ring=BOX):
    plan = plan_building(ring, [], tags, "w1", None, lambda e, n: np.zeros(np.shape(e)), np.zeros(2), 0.0)
    tropical_buildings.settle(plan, tags)
    mesh = Mesh()
    tropical_buildings.draw(mesh, plan, tropical_buildings.look_of(plan, tags, "w1", "house", None, False), party, lambda a, c: False)
    return np.array(mesh.positions), np.array(mesh.normals), np.array(mesh.colors)


def of(rgb, colour):
    return (rgb == colour).all(axis=1)


def test_only_when_the_map_says_so():
    at, _, rgb = drawn(TAGS)
    plain = drawn({k: v for k, v in TAGS.items() if k != "lanai"})[0]
    rails = at[of(rgb, tower.RAILING)]
    assert rails[:, 1].min() > tower.GROUND_M and rails[:, 1].max() < 31.5
    assert at[:, 2].max() == pytest.approx(tower.OUT, abs=0.1) and at[:, 0].min() == pytest.approx(-tower.OUT, abs=0.1)
    assert not (plain[:, 2] > 1.4).any()


def test_most_of_a_long_wall_is_wall_and_the_rails_are_thin():
    at, normal, rgb = drawn(TAGS)
    south = normal[:, 2] > 0.99
    glass = at[of(rgb, GLASS) & south]
    widths = np.ptp(glass[:, 0].reshape(-1, 4), axis=1)
    assert widths.max() < 2.1 and widths.sum() / 10 < 0.5 * 78               # ten storeys
    for rail in at[of(rgb, tower.RAILING)].reshape(-1, 4, 3):
        assert min(np.ptp(rail[:, 1]), np.hypot(np.ptp(rail[:, 0]), np.ptp(rail[:, 2]))) < 0.1


def test_light_laid_on_the_glass_at_night_covers_the_sky_it_shows_by_day():
    at, normal, rgb = drawn(TAGS)
    south = normal[:, 2] > 0.99
    depth = lambda colour: np.unique(np.round(at[of(rgb, colour) & south][:, 2], 3))
    glass, day = depth(GLASS), depth(tower.DAY_GLASS)
    assert len(glass) == len(day) == 1 and glass[0] < day[0] < glass[0] + 0.06          # kGlassLift in include/streetkit/night_glass.h


def test_a_shaft_is_a_box_on_the_roof_over_a_strip_with_one_window_a_storey():
    at, normal, rgb = drawn({**TAGS, **SHAFT})
    high = at[at[:, 1] > 33]
    assert high[:, 1].max() == pytest.approx(37) and (high[:, 0].min(), high[:, 0].max()) == pytest.approx((39, 49))     # the right as seen from the south is east
    assert (-high[:, 2]).min() == pytest.approx(0) and (-high[:, 2]).max() == pytest.approx(8)
    strip = (at[:, 0] > 39.5) & (at[:, 0] < 48.5) & (normal[:, 2] > 0.99)
    assert (strip & of(rgb, GLASS)).sum() == 4 * 10 and not (strip & of(rgb, tower.RAILING)).any()


def test_rooms_beside_a_shaft_are_a_single_one_and_then_pairs():
    found = tower.rooms(70.0, tower.Shaft((0.0, -1.0), 2.0, 10.0, 8.0, 37.0))
    left, right = [r for r in found if r[0] < 32], [r for r in found if r[0] > 42]
    assert len(left) + len(right) == len(found)
    for side in (left, right):
        assert [fin for _, fin in side].count(0) == 1 and sum(fin for _, fin in side) == 0 and len(side) == 7
    assert all(tower.WIDE / 2 < at < 70 - tower.WIDE / 2 for at, _ in found)


def test_only_the_end_the_map_names_has_lanais():
    at, _, rgb = drawn({**TAGS, "lanai:ends": "270"})
    rails = at[of(rgb, tower.RAILING)]
    assert rails[:, 0].min() < -1.0 and rails[:, 0].max() < 78.01


def test_a_short_wall_beside_an_end_has_a_window_at_their_corner():
    wider = np.array([(0, -2), (7, -2), (7, 0), (78, 0), (78, 18), (0, 18)], float)
    at, normal, rgb = drawn({**TAGS, "lanai:ends": "270"}, ring=wider)
    corner = at[of(rgb, GLASS) & (normal[:, 2] > 0.99) & (at[:, 2] > 1.9)]
    assert len(corner) == 4 * 10 and corner[:, 0].min() > 0.2 and corner[:, 0].max() < 2.0


def test_a_low_neighbour_does_not_take_its_lanais():
    rails = [of(drawn(TAGS, party)[2], tower.RAILING).sum() for party in (lambda a, c: False, lambda a, c: True)]
    assert rails[0] == rails[1] > 0

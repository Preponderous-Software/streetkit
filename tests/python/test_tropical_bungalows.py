"""Garden bungalows and round lanais of the tropical style: drawn from tags, inside the outline, and only when asked for."""
import numpy as np
import pytest

from streetkit.core import tropical_buildings, tropical_bungalows as bungalows, tropical_garden as garden
from streetkit.core.buildings import GLASS, plan_building
from streetkit.core.mesh import Mesh

HOUSE = {"building": "bungalow", "roof:shape": "hipped", "height": "7.15", "roof:height": "2.2", "direction": "180"}
WING = {"building": "bungalow", "roof:shape": "skillion", "height": "3.6", "roof:height": "1.1", "roof:direction": "90"}


def box(w, h):
    return np.array([(0, 0), (w, 0), (w, h), (0, h)], float)


def flat_ground(e, n):
    return np.zeros(np.shape(e))


def drawn(ring, tags, party=lambda a, c: False):
    plan = plan_building(ring, [], tags, "w1", None, flat_ground, np.zeros(2), 0.0)
    tropical_buildings.settle(plan, tags)
    look = tropical_buildings.look_of(plan, tags, "w1", "house", None, False)
    mesh = Mesh()
    tropical_buildings.draw(mesh, plan, look, party, lambda a, c: False)
    return plan, np.array(mesh.positions), np.array(mesh.normals), np.array(mesh.colors)


def test_a_house_stands_as_high_as_measured_and_inside_its_roof():
    plan, at, _, _ = drawn(box(13, 18), HOUSE)
    assert plan.eave == pytest.approx(4.95) and at[:, 1].max() == pytest.approx(7.15)
    assert at[:, 0].min() >= -1e-6 and at[:, 0].max() <= 13 + 1e-6
    assert (-at[:, 2]).min() >= -1e-6 and (-at[:, 2]).max() <= 18 + 1e-6


def test_the_lanai_is_at_the_end_the_direction_names():
    for bearing, end in (("180", 0.0), ("0", 18.0)):
        _, at, _, rgb = drawn(box(13, 18), {**HOUSE, "direction": bearing})
        panels = (-at[(rgb == bungalows.PANEL).all(axis=1)][:, 2])
        assert np.abs(panels - end).max() < 4.0


def test_a_low_house_has_no_rail():
    _, _, _, rgb = drawn(box(13, 18), {**HOUSE, "height": "3.4", "roof:height": "1.1"})
    assert not (rgb == bungalows.PANEL).all(axis=1).any()


def test_a_wing_falls_towards_its_roof_direction():
    _, at, normal, rgb = drawn(box(5, 14), WING)
    roof = (normal[:, 1] > 0.5) & (at[:, 1] > 2.4)
    assert at[roof & (at[:, 0] > 4.9)][:, 1].max() == pytest.approx(2.5)
    assert at[roof & (at[:, 0] < 0.1)][:, 1].max() == pytest.approx(3.6)


def test_every_shape_has_windows_and_a_u_has_no_lanai_end():
    u = np.array([(0, 0), (24, 0), (24, 24), (15, 24), (15, 11), (9, 11), (9, 24), (0, 24)], float)
    low = {"building": "bungalow", "roof:shape": "hipped", "height": "3.45", "roof:height": "1.1"}
    covered = {"building": "bungalow", "roof:shape": "flat", "height": "3", "roof:direction": "90"}
    for ring, tags in ((u, low), (box(5, 14), covered), (box(5, 14), WING), (box(13, 18), HOUSE)):
        plan, _, _, rgb = drawn(ring, tags)
        assert isinstance(plan.special, bungalows.Bungalow) and (rgb == GLASS).all(axis=1).any()


def test_a_bungalow_without_its_measures_is_an_ordinary_house():
    plan, _, _, _ = drawn(box(13, 18), {"building": "bungalow"})
    assert plan.special is None and plan.style == "hip"


def test_a_tower_has_round_lanais_only_when_the_map_says_so():
    tags = {"building": "hotel", "height": "31.5", "roof:shape": "flat"}
    _, plain, _, _ = drawn(box(78, 18), tags)
    _, at, _, rgb = drawn(box(78, 18), {**tags, "lanai": "round"})
    rails = at[(rgb == bungalows.RAILING).all(axis=1)]
    assert len(rails) and rails[:, 1].min() > bungalows.GROUND_M and rails[:, 1].max() < 31.5
    assert at[:, 2].max() == pytest.approx(bungalows.ROUND_OUT, abs=0.1)        # the long south wall's, half-round
    assert at[:, 0].min() == pytest.approx(-1.3, abs=0.1)                       # the end's, shallower and side by side
    assert not (plain[:, 2] > 1.4).any()


def test_a_walled_terrace_has_a_way_in_at_the_middle():
    tags = {"building": "bungalow", "roof:shape": "flat", "height": "3.6", "roof:direction": "270", "lanai": "walled"}
    _, at, _, rgb = drawn(box(8, 30), tags)
    low = at[(rgb == bungalows.REDWOOD).all(axis=1)]
    front = low[low[:, 0] < 1.0]
    assert low[:, 1].max() == pytest.approx(0.95)
    assert not ((-front[:, 2] > 13.8) & (-front[:, 2] < 16.2)).any()


def test_a_hedge_has_leaves_on_its_long_sides_and_none_far_off_it():
    _, at, _, _ = drawn(box(2, 8), {"building": "hedge"})
    assert 1.02 < at[:, 1].max() < 1.2 and at[:, 0].min() > -0.2 and at[:, 0].max() < 2.2
    assert 4 * 100 < len(at) < 4 * 300


@pytest.mark.parametrize("kind, height", [("parasol", 2.75), ("lamp", 2.58), ("lounger", 0.92), ("cabana", 3.4), ("bed", 0.18), ("paving", 0.15), ("table", 0.85)])
def test_garden_things_stand_on_their_outline(kind, height):
    _, at, _, _ = drawn(box(2, 2), {"building": kind})
    assert at[:, 1].max() == pytest.approx(height) and at[:, 0].min() > -0.01 and at[:, 0].max() < 2.01


def test_a_low_neighbour_does_not_take_a_towers_lanais():
    tags = {"building": "hotel", "height": "31.5", "roof:shape": "flat", "lanai": "round"}
    rails = [(drawn(box(78, 18), tags, party)[3] == bungalows.RAILING).all(axis=1).sum() for party in (lambda a, c: False, lambda a, c: True)]
    assert rails[0] == rails[1] > 0


def test_a_shrub_and_a_planter_stay_low_and_by_their_place():
    for kind in ("shrub", "planter"):
        _, at, _, _ = drawn(box(1, 1), {"building": kind})
        assert 0.5 < at[:, 1].max() < 1.6 and np.abs(at[:, 0] - 0.5).max() < 1.1


def test_lanterns_hang_beside_the_doors_and_chairs_stand_on_the_upper_lanai():
    _, at, _, rgb = drawn(box(13, 18), HOUSE)
    globe, wicker = (rgb == garden.GLOBE).all(axis=1), (rgb == garden.WICKER).all(axis=1)
    assert globe.sum() == 4 * 4                                             # two doors on each storey, four corners a lantern
    assert wicker.any() and at[wicker][:, 1].min() > bungalows.FLOOR_M and at[wicker][:, 1].max() < bungalows.FLOOR_M + 1.2


def test_a_path_light_is_low_and_has_a_globe():
    _, at, _, rgb = drawn(box(0.3, 0.3), {"building": "pathlight"})
    globe = (rgb == garden.GLOBE).all(axis=1)
    assert globe.any() and at[:, 1].max() < 1.0


def test_a_shrub_is_leaves_in_more_than_one_colour():
    _, at, _, rgb = drawn(box(1, 1), {"building": "shrub"})
    assert len(np.unique(rgb, axis=0)) >= 2 and len(at) > 40


def test_the_back_of_a_house_has_wide_windows_over_a_sheltered_terrace():
    _, at, normal, rgb = drawn(box(13, 18), HOUSE)                         # its lanai faces south, so its back is to the north
    glass = (rgb == GLASS).all(axis=1) & (normal[:, 2] < -0.9)
    up, down = glass & (at[:, 1] > bungalows.FLOOR_M), glass & (at[:, 1] < bungalows.FLOOR_M)
    assert (-at[up][:, 2]).min() > (-at[down][:, 2]).max() + 1.5


def test_a_wing_has_its_door_at_the_front_and_sliding_doors_at_the_back():
    tags = {"building": "bungalow", "roof:shape": "skillion", "height": "4.3", "roof:height": "1.8", "roof:direction": "90", "direction": "180"}
    _, at, normal, rgb = drawn(box(5, 14), tags)
    door, glass = (rgb == bungalows.DOOR).all(axis=1), (rgb == GLASS).all(axis=1)
    assert door.any() and (normal[door][:, 2] > 0.9).all()
    assert (glass & (normal[:, 2] < -0.9)).any() and not (glass & (normal[:, 2] > 0.9)).any()


def test_the_screen_has_a_blank_sign():
    _, at, normal, rgb = drawn(box(13, 18), HOUSE)
    sign = (rgb == bungalows.SIGN).all(axis=1)
    assert sign.any() and np.ptp(at[sign][:, 0]) == pytest.approx(bungalows.SIGN_M) and (normal[sign][:, 2] > 0.9).all()


def test_a_house_has_two_rooms_to_a_floor_each_with_its_own_door_at_the_front():
    _, at, normal, rgb = drawn(box(13, 18), HOUSE)
    door = (rgb == bungalows.DOOR).all(axis=1)
    assert (normal[door][:, 2] > 0.9).all()
    for low in (0.0, bungalows.FLOOR_M):
        foot = at[door & (np.abs(at[:, 1] - low) < 0.01)][:, 0]
        assert len(set(np.round(foot, 2))) == 4 and foot.min() + foot.max() == pytest.approx(13, abs=0.01)


@pytest.mark.parametrize("kind, height", [("torches", 2.66), ("rope", 0.62)])
def test_torches_and_ropes_run_along_their_outline(kind, height):
    _, at, normals, _ = drawn(box(3, 0.1), {"building": kind})
    assert at[:, 1].max() == pytest.approx(height) and np.ptp(at[:, 0]) > 2.5 and np.ptp(at[:, 2]) < 0.5
    assert np.allclose(np.linalg.norm(normals, axis=1), 1)

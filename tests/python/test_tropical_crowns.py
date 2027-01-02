"""The trees and hedges a tropical coast gets from the lidar, on a made-up survey."""

import numpy as np
import pytest

from streetkit.core import tropical
from streetkit.core.lidar import Chunk, Lidar
from streetkit.core.mesh import Mesh
from streetkit.core.osm_model import Feature
from streetkit.core.trees import EVERGREEN, PALM
from streetkit.core.tropical_crowns import crowns
from streetkit.core.tropical_hedges import draw, hedges
from streetkit.core.tropical_planting import Roofs, trees
from test_tropical_unchanged import Coast, box, coast, coast_map

SIDE = 120
nowhere = lambda e, n: np.zeros(np.shape(e), bool)
ROWS, COLS = np.mgrid[0:SIDE, 0:SIDE] + 0.5


class Survey:
    """One-metre cells; east runs from 200 and north down from 220."""

    def __init__(self):
        self.h, self.leafy = np.zeros((SIDE, SIDE), np.float32), np.zeros((SIDE, SIDE), np.float32)
        self.noise = np.random.default_rng(1).random((SIDE, SIDE))

    def put(self, where, height, leafy) -> None:
        self.h = np.where(where & (height > self.h), height, self.h).astype(np.float32)
        self.leafy = np.where(where, leafy, self.leafy).astype(np.float32)

    def monkeypod(self, row, col, radius=12.0, height=14.0) -> None:
        """Lumpy and nearly flat, and so dense that few pulses are split but at its rim."""
        away = np.hypot(ROWS - row, COLS - col)
        lumps = 0.9 * np.sin(COLS * 0.9) * np.cos(ROWS * 0.8) + 0.5 * self.noise
        self.put(away < radius, height - 3.0 * (away / radius) ** 2 + lumps, np.where((away > radius - 1.5) | (self.noise > 0.75), 0.5, 0.05))

    def palm(self, row, col, height=15.0) -> None:
        away = np.hypot(ROWS - row, COLS - col)
        self.put(away < 2.9, height * (1 - 0.1 * away), 0.5)

    def lidar(self) -> Lidar:
        return Lidar(Chunk(self.h, self.leafy, 1.0, 200.0, 220.0))


def planted(survey, mapped=(), on_road=lambda e, n: False):
    ground = tropical.ground_of(coast(style="tropical"), coast_map(), Coast())
    return trees(ground, survey.lidar(), list(mapped), nowhere, on_road)


def test_a_wide_dense_crown_is_one_broad_tree_as_wide_as_the_survey_has_it():
    s = Survey()
    s.monkeypod(60, 60)
    (east, north, height, _, radius, shape), = planted(s)
    assert shape == EVERGREEN and radius == pytest.approx(12.0, abs=0.5) and 13 < height < 16
    assert np.hypot(east - 260, north - 160) < 1


def test_palms_side_by_side_stay_palms_and_one_over_a_broad_crown_stands_out_of_it():
    s = Survey()
    for col in (20, 27, 34):
        s.palm(20, col)
    s.monkeypod(70, 60, 9.0, 9.0)
    s.palm(70, 69, 17.0)
    found = planted(s)
    assert [t[5] for t in found].count(PALM) == 4
    wide = [t for t in found if t[5] == EVERGREEN and t[4] > 6]
    assert len(wide) == 1


def test_a_tall_narrow_crown_by_the_sea_is_a_clump_of_palms():
    s = Survey()
    s.monkeypod(60, 60, 5.5, 14.0)
    found = planted(s)
    assert 3 <= len(found) <= 5 and all(t[5] == PALM and t[2] > 8 for t in found)
    at = np.array([t[:2] for t in found])
    assert all(np.hypot(*(a - b)) > 3 for i, a in enumerate(at) for b in at[:i])


def test_a_long_crown_is_a_row_of_trees():
    s = Survey()
    for col in range(20, 60, 2):
        s.monkeypod(40, col, 7.0, 10.0)
    found = crowns(s.lidar(), nowhere)
    assert 2 <= len(found) <= 5 and all(6 < c.radius < 12 for c in found)


def test_a_mapped_tree_gets_the_crown_over_it_and_a_trunk_keeps_off_the_road():
    s = Survey()
    s.monkeypod(60, 60)
    (one,) = planted(s, [Feature("n1", {"natural": "tree"}, point=(261.0, 161.0))])
    assert one[:2] == (261.0, 161.0) and one[4] == pytest.approx(12.0, abs=0.5)
    (moved,) = planted(s, on_road=lambda e, n: abs(e - 260) < 4)
    assert 4 <= abs(moved[0] - 260) < 5.5 and moved[4] == pytest.approx(12.0, abs=0.5)


def test_a_smooth_roof_is_no_tree():
    s = Survey()
    roof = (abs(ROWS - 60) < 8) & (abs(COLS - 60) < 15)
    s.put(roof, 9.0 - 0.3 * abs(ROWS - 60), 0.0)
    assert not crowns(s.lidar(), nowhere)
    s.put(roof, 9.0, 0.5)
    assert not crowns(s.lidar(), Roofs(s.lidar(), [box(245, 151, 30, 18)]))


def test_a_hedge_is_found_and_a_wall_cars_and_scrub_are_not():
    s = Survey()
    line = abs(ROWS - (30 + 0.3 * COLS)) < 1.6
    s.put(line & (COLS > 20) & (COLS < 60), 2.2, np.where(s.noise > 0.7, 0.4, 0.0))
    s.put((abs(ROWS - 80) < 1) & (COLS > 20) & (COLS < 60), 2.0, 0.0)                     # a wall
    s.put((abs(ROWS - 90) < 2) & (COLS > 20) & (COLS < 25), 1.5, 0.4)                     # a car
    s.put((ROWS > 95) & (COLS > 60) & (s.noise > 0.5), 1.0 + 2.4 * s.noise, 0.4)          # scrub
    found = hedges(s.lidar(), nowhere)
    assert 35 < sum(h.long for h in found) < 46
    assert all(h.north > 170 and 1.5 < h.wide < 3.2 and h.height == pytest.approx(2.2, abs=0.01) for h in found)
    assert all(abs(abs(h.along[1] / h.along[0]) - 0.3) < 0.1 for h in found)


def test_a_hedge_stands_on_its_ground_and_costs_little():
    s = Survey()
    s.put((abs(ROWS - 30) < 1) & (COLS > 20) & (COLS < 27), 2.0, 0.4)
    s.put((abs(ROWS - 30) < 1) & (COLS > 20) & (COLS < 40), 2.0, 0.4)
    hedge = hedges(s.lidar(), nowhere)[0]
    mesh = Mesh()
    draw(mesh, hedge, np.array([200.0, 100.0]), lambda e, n: 5.0 + 0.0 * e)
    y = np.array(mesh.positions)[:, 1]
    assert y.min() == pytest.approx(4.7) and 6.9 < y.max() < 7.6
    assert len(mesh.indices) // 3 < 20 * hedge.long


def test_a_hedge_goes_on_under_a_tree_and_not_across_open_ground():
    s = Survey()
    for first, last in ((20, 28), (36, 44)):
        s.put((abs(ROWS - 30) < 1.6) & (COLS > first) & (COLS < last), 1.5, 0.4)
    assert not hedges(s.lidar(), nowhere)                      # two bushes
    s.monkeypod(30, 32, 3.9, 6.0)
    assert sum(h.long for h in hedges(s.lidar(), nowhere)) == pytest.approx(24, abs=2.5)


def test_a_palm_in_a_road_is_left_out():
    s = Survey()
    s.palm(60, 60)
    assert not planted(s, on_road=lambda e, n: abs(e - 260) < 2) and len(planted(s)) == 1

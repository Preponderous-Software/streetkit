import numpy as np
import pytest

from streetkit.mesh import Mesh
from streetkit.core.reconstruct import Plane, Score, reconstruct_roof
from streetkit.core.reconstruct.components import components
from streetkit.core.reconstruct.detect import detect_planes
from streetkit.core.reconstruct.grid import Grid
from streetkit.core.reconstruct.plane import fit_plane

RECT = np.array([[0.0, 0], [12, 0], [12, 8], [0, 8]])
L_SHAPE = np.array([[0.0, 0], [14, 0], [14, 6], [7, 6], [7, 12], [0, 12]])


def sample(shape, ring, density=10.0, noise=0.03, seed=3, keep=None):
    """Lidar-like points over a ring's bounding box: (east, north, height) with the roof `shape(e, n)`."""
    rng = np.random.default_rng(seed)
    lo, hi = ring.min(axis=0), ring.max(axis=0)
    count = int(np.prod(hi - lo) * density)
    e, n = rng.uniform(lo[0], hi[0], count), rng.uniform(lo[1], hi[1], count)
    if keep is not None:
        e, n = e[keep(e, n)], n[keep(e, n)]
    return e, n, shape(e, n) + rng.normal(0, noise, len(e))


def roof_of(shape, ring=RECT, **kw):
    e, n, h = sample(shape, ring, **kw)
    return reconstruct_roof(ring, e, n, h), (e, n, h)


def check(roof, points, faces, rmse=0.12, close=0.9):
    assert roof is not None
    assert roof.face_count == faces
    score = Score.of(roof.height_at(points[0], points[1]), points[2])
    assert score.rmse < rmse and score.close > close


def test_flat_roof_is_one_level_face():
    roof, pts = roof_of(lambda e, n: np.full_like(e, 6.0))
    check(roof, pts, 1)
    assert roof.planes[0].slope_degrees == 0


def test_gable_has_two_slopes_meeting_at_the_ridge():
    roof, pts = roof_of(lambda e, n: 6 + 0.5 * (4 - np.abs(n - 4)))
    check(roof, pts, 2)
    assert sorted(round(p.b, 1) for p in roof.planes) == [-0.5, 0.5]
    assert np.nanmax(roof.height_at(pts[0], pts[1])) == pytest.approx(8, abs=0.15)


def test_hip_has_four_faces():
    roof, pts = roof_of(lambda e, n: 6 + 0.6 * np.minimum(np.minimum(e, 12 - e), np.minimum(n, 8 - n)))
    check(roof, pts, 4, rmse=0.2)


def test_l_shape_with_two_heights_has_a_step():
    ring = L_SHAPE
    roof, pts = roof_of(lambda e, n: np.where(e > 7, 6.0, 9.0), ring, keep=lambda e, n: ~((e > 7) & (n > 6)))
    check(roof, pts, 2, rmse=0.3, close=0.98)   # a step edge is placed within a cell, and a cell is 0.25 m
    assert len(roof.steps) >= 1
    mesh = Mesh()
    roof.add_to(mesh, 0.0, (1, 2, 3), (4, 5, 6))
    ys = np.array(mesh.positions)[:, 1]
    assert ys.min() == pytest.approx(6, abs=0.15) and ys.max() == pytest.approx(9, abs=0.15)


def test_gable_with_a_dormer_keeps_the_dormer_plane():
    slope = lambda e, n: 6 + 0.5 * (4 - np.abs(n - 4))
    dormer = lambda e, n: (e > 4) & (e < 7.5) & (n < 3.5)
    roof, pts = roof_of(lambda e, n: np.where(dormer(e, n), 7.6, slope(e, n)), RECT)
    check(roof, pts, 3, rmse=0.25)
    assert any(abs(p.c - 7.6) < 0.1 and p.slope_degrees == 0 for p in roof.planes)


def test_too_few_points_is_no_roof():
    e, n, h = sample(lambda e, n: np.full_like(e, 6.0), RECT, density=0.5)
    assert reconstruct_roof(RECT, e, n, h) is None


def test_points_near_the_ground_are_no_roof():
    e, n, h = sample(lambda e, n: np.full_like(e, 0.4), RECT)
    assert reconstruct_roof(RECT, e, n, h) is None


def test_a_better_baseline_keeps_the_current_roof():
    e, n, h = sample(lambda e, n: np.full_like(e, 6.0), RECT, noise=0.0)
    assert reconstruct_roof(RECT, e, n, h, baseline=lambda e, n: np.full_like(e, 6.0)) is None
    assert reconstruct_roof(RECT, e, n, h, baseline=lambda e, n: np.full_like(e, 3.0)) is not None


def test_walls_between_faces_point_toward_the_lower_roof():
    ring = L_SHAPE
    roof, _ = roof_of(lambda e, n: np.where(e > 7, 6.0, 9.0), ring, keep=lambda e, n: ~((e > 7) & (n > 6)))
    mesh = Mesh()
    roof.add_to(mesh, 0.0, (1, 2, 3), (4, 5, 6))
    vertical = [i for i, n in enumerate(mesh.normals) if abs(n[1]) < 0.1]
    assert vertical and all(mesh.normals[i][0] > 0.9 for i in vertical)   # the high part is west, so walls face east


def test_fit_plane_recovers_a_slope():
    rng = np.random.default_rng(0)
    e, n = rng.uniform(0, 10, 200) + 5e5, rng.uniform(0, 10, 200) + 4.5e6
    plane = fit_plane(e, n, 3 + 0.2 * (e - 5e5) - 0.1 * (n - 4.5e6))
    assert plane.a == pytest.approx(0.2) and plane.b == pytest.approx(-0.1)
    assert plane.angle_to(Plane(0.2, -0.1, 0)) == pytest.approx(0, abs=1e-6)


def test_components_split_equal_labels_that_do_not_touch():
    cells = np.array([[0, 0, 1, 0], [0, 0, 1, 0]])
    assert len(set(components(cells).ravel())) == 3


def test_detect_planes_finds_each_roof_sheet():
    pts = sample(lambda e, n: 6 + 0.5 * (4 - np.abs(n - 4)), RECT)
    planes, members = detect_planes(Grid.over(RECT, 0.5), *pts)
    assert len(planes) == 2 and sum(len(m) for m in members) > 0.85 * len(pts[0])

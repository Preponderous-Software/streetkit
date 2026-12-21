"""The 3DBAG benchmark's geometry: rasterising roofs, reading a CityJSON feature and pairing footprints, on a
hand-made building. No network."""

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

spec = importlib.util.spec_from_file_location("bench_3dbag", Path(__file__).parents[2] / "tools" / "bench_3dbag.py")
bench = importlib.util.module_from_spec(spec)
sys.modules["bench_3dbag"] = bench
spec.loader.exec_module(bench)

SQUARE = np.array([[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]])


def gable(eave: float, ridge: float) -> np.ndarray:
    """A 10 m square with a ridge along y = 5: two sloping triangle pairs, as (n, 3, 3)."""
    def tri(*pts):
        return np.array(pts, float)
    return np.array([tri((0, 0, eave), (10, 0, eave), (10, 5, ridge)), tri((0, 0, eave), (10, 5, ridge), (0, 5, ridge)),
                     tri((0, 10, eave), (10, 5, ridge), (10, 10, eave)), tri((0, 10, eave), (0, 5, ridge), (10, 5, ridge))])


def test_a_gable_is_sampled_at_its_slope():
    window = bench.Window.around(SQUARE)
    top = bench.fill_roof(window, gable(3.0, 7.0))
    e, n = window.centres()
    expected = 3.0 + 4.0 * (1 - np.abs(n - 5.0) / 5.0)
    inside = bench.footprint_mask(window, SQUARE)
    assert np.allclose(top[inside], expected[inside], atol=1e-6)


def test_walls_do_not_count_as_roof():
    wall = np.array([[[0, 0, 0], [10, 0, 0], [10, 0, 5.0]]])
    assert np.isnan(bench.fill_roof(bench.Window.around(SQUARE), wall)).all()


def feature(vertices, roof_surfaces, ground=2.0):
    """A CityJSON feature of one building with one part: a flat footprint and the given roof surfaces."""
    scale = 0.001
    verts = np.array(vertices, float)
    return {"id": "b1", "transform": {"scale": [scale] * 3, "translate": [100.0, 200.0, 0.0]},
            "vertices": np.round(verts / scale).astype(int).tolist(),
            "CityObjects": {
                "b1": {"type": "Building", "children": ["b1-0"], "geometry": [{"lod": "0", "type": "MultiSurface", "boundaries": [[[0, 1, 2, 3]]]}],
                       "attributes": {"b3_h_maaiveld": ground, "b3_dak_type": "slanted", "b3_volume_lod22": 400.0}},
                "b1-0": {"type": "BuildingPart", "geometry": [{
                    "lod": "2.2", "type": "Solid", "boundaries": [roof_surfaces],
                    "semantics": {"surfaces": [{"type": "GroundSurface"}, {"type": "RoofSurface"}],
                                  "values": [[1] * len(roof_surfaces)]}}]}}}


def test_a_cityjson_feature_becomes_a_footprint_and_roof_above_its_ground():
    flat_roof = [[[4, 5, 6, 7]]]
    vertices = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0), (0, 0, 8), (10, 0, 8), (10, 10, 8), (0, 10, 8)]
    bag = bench.read_bag(feature(vertices, flat_roof), lambda x, y: (x + 1000, y + 2000))
    assert bag.ground == 2.0 and bag.volume == 400.0
    assert bag.footprint.min(axis=0).tolist() == pytest.approx([1100, 2200])
    assert np.allclose(bag.roof[:, :, 2], 6.0)   # 8 m NAP over 2 m of ground
    window = bench.Window.around(bag.footprint)
    top = bench.fill_roof(window, bag.roof)
    assert np.nanmax(top) == pytest.approx(6.0) and (~np.isnan(top)).sum() == window.cols * window.rows


def test_a_hole_in_a_roof_surface_stays_open():
    outer, hole = np.array([[0, 0, 5.0], [10, 0, 5], [10, 10, 5], [0, 10, 5]]), np.array([[4, 4, 5.0], [6, 4, 5], [6, 6, 5], [4, 6, 5]])
    pts, tris = bench.triangulate(outer, [hole])
    triangles = np.dstack([pts[tris], np.full(tris.shape, 5.0)])
    top = bench.fill_roof(bench.Window.around(SQUARE), triangles)
    e, n = bench.Window.around(SQUARE).centres()
    assert np.isnan(top[(abs(e - 5) < 0.9) & (abs(n - 5) < 0.9)]).all() and not np.isnan(top[(e < 3) & (n < 3)]).any()


def bag_of(ring, roof):
    return bench.Bag("b", ring, roof, 0.0, "slanted", 0.0)


def test_footprints_pair_one_to_one_by_overlap():
    shifted = SQUARE + [1.0, 0.0]
    far = SQUARE + [100.0, 0.0]
    pairs = bench.match([("a", SQUARE), ("b", far)], [bag_of(shifted, gable(3, 7)), bag_of(far, gable(3, 7))])
    assert [(i, j) for i, j, _ in pairs] == [(1, 1), (0, 0)]
    assert pairs[1][2] == pytest.approx(9 / 11, abs=0.02)


def test_the_same_roof_scores_zero_error_and_a_taller_one_scores_its_difference():
    window = bench.Window.around(SQUARE)
    bag = bag_of(SQUARE, gable(3.0, 7.0))
    same = bench.compare(SQUARE, "a", bag, bench.fill_roof(window, gable(3.0, 7.0)), window, 0.0)
    assert same.rmse == pytest.approx(0, abs=1e-6) and same.volume_error == pytest.approx(0, abs=1e-6)
    taller = bench.compare(SQUARE, "a", bag, bench.fill_roof(window, gable(4.0, 8.0)), window, 0.0)
    assert taller.rmse == pytest.approx(1.0) and taller.eave_error == pytest.approx(1.0)

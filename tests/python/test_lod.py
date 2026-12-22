import numpy as np
import pytest

from streetkit.core import lod
from streetkit.core.buildings import GLASS
from streetkit.core.lod import BUILDINGS, MeshData, TileContent


def facing_out(mesh: MeshData) -> bool:
    """Every triangle's winding agrees with the normals its vertices carry."""
    t = mesh.indices.reshape(-1, 3)
    p = mesh.positions.astype(np.float64)[t]
    geometric = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    stored = mesh.normals[t[:, 0]].astype(np.float64)
    return bool(((geometric * stored).sum(axis=1) > 0).all())


def slab(samples: int, cell: float, height) -> TileContent:
    """A tile of flat or sloping ground: height(x, z) metres."""
    side = np.arange(-1, samples + 1) * cell
    x, z = np.meshgrid(side, side)
    return TileContent(0, 0, 0, (samples - 1) * cell, cell, samples, height(x, z).astype(np.float32),
                       np.full((samples, samples, 3), 90, np.uint8))


def test_skirts_hang_outward_from_every_edge():
    t = slab(5, 2.0, lambda x, z: 3.0 + 0 * x)
    t.error = 1.0
    skirt = lod.skirt(t)
    assert facing_out(skirt) and len(skirt) == 4 * 2 * 5
    assert skirt.positions[:, 1].min() == pytest.approx(3.0 - lod.skirt_depth(t))   # as deep as the cell, 2 m


@pytest.mark.parametrize("clockwise", [False, True])
def test_a_box_faces_out_whatever_way_the_footprint_turns(clockwise):
    ring = np.array([(0, 0), (10, 0), (10, 6), (0, 6)], np.float32)
    box = lod._prism(ring[::-1] if clockwise else ring, 0.0, 5.0, np.array([200, 100, 50]), np.array([60, 60, 60]))
    assert facing_out(box)
    assert box.positions[:, 1].max() == 5.0 and (box.normals[:, 1] == 127).sum() == 4


def building(width=10.0, depth=6.0, eave=5.0) -> tuple:
    """A box with a roof, a window and a trim strip, and its footprint, as format v1 draws a building."""
    ring = np.array([(0, 0), (width, 0), (width, depth), (0, depth)], np.float32)
    wall = lod._prism(ring, 0.0, eave, np.array([200, 100, 50]), np.array([60, 60, 60]))
    window = lod._prism(np.array([(2, -0.03), (3.2, -0.03), (3.2, -0.03), (2, -0.03)], np.float32), 1.0, 2.7, np.array(GLASS), np.array(GLASS))
    return lod.merge_meshes([(wall, 0, 0), (window, 0, 0)]), ring


def test_facade_detail_goes_at_level_one_and_the_walls_and_roof_stay():
    mesh, _ = building()
    plain = lod.without_facade_detail(mesh)
    assert (plain.colours == np.array(GLASS, np.uint8)).all(axis=1).sum() == 0
    assert len(plain) == len(lod._prism(building()[1], 0.0, 5.0, np.array([0, 0, 0]), np.array([0, 0, 0])))
    assert facing_out(plain)


def test_a_small_building_is_dropped_and_a_big_one_boxed_at_the_roof_height():
    big, big_ring = building(10, 6, 5.0)       # 60 m2
    small, small_ring = building(5, 5, 3.0)    # 25 m2, under the 40 m2 floor
    mesh = lod.merge_meshes([(big, 0, 0), (small, 50, 0)])
    boxes, kept, deviation = lod.box_buildings(mesh, [big_ring, small_ring + [50, 0]], lod.BOX_MIN_AREA, lambda x, z: 0.0)
    assert len(kept) == 1 and kept[0].shape == (4, 2)
    assert boxes.positions[:, 1].max() == pytest.approx(5.0) and deviation == pytest.approx(0.0, abs=1e-5)
    assert facing_out(boxes)


def test_trees_thin_into_clusters_and_then_vanish():
    row = [[x, 0.0, 1.0, h, 2.0, 0.3, 0.4, 0.2] for x, h in [(1, 4), (2, 8), (3, 12), (40, 9)]]
    trees = np.array(row, np.float32)
    assert len(lod.thin_trees(trees, 1)) == 3                                   # the 4 m tree goes
    clusters = lod.thin_trees(trees, 2)
    assert len(clusters) == 2 and clusters[0, 3] == 12 and clusters[0, 4] == pytest.approx(np.sqrt(12), abs=1e-3)
    assert len(lod.thin_trees(trees, 3)) == 0


def test_a_far_cluster_is_a_cone_when_most_of_its_trees_are_conifers():
    def tree(x, crown):
        return [x, 0.0, 1.0, 10.0, crown, 0.3, 0.4, 0.2]
    mostly = np.array([tree(1, -2.0), tree(2, -2.0), tree(3, 2.0), tree(40, 2.0)], np.float32)   # two cones of three, one ball alone
    clusters = lod.thin_trees(mostly, 2)
    assert clusters[0, 4] < 0 and clusters[1, 4] > 0 and abs(clusters[0, 4]) == pytest.approx(np.sqrt(12), abs=1e-3)
    half = np.array([tree(1, -2.0), tree(2, 2.0)], np.float32)                                    # a tie is round
    assert lod.thin_trees(half, 2)[0, 4] > 0


def test_the_coarser_ground_is_every_other_sample_and_exact_on_a_slope(monkeypatch):
    monkeypatch.setattr(lod, "COARSE_TERRAIN_LEVEL", 99)   # the full count at every level
    below = {}
    for ix in range(2):
        for iy in range(2):
            n = 5
            t = slab(n, 2.0, lambda x, z, ix=ix, iy=iy: 0.05 * (x + 8.0 * ix) - 0.02 * (z + 8.0 * (1 - iy)))
            t.ix, t.iy = ix, iy
            below[(ix, iy)] = t
    parent = lod.coarsen(below, 1, 0, 0)
    assert parent.cell == 4.0 and parent.size == 16.0 and parent.samples == 5 and parent.children == 15
    assert parent.heights[1, 1] == pytest.approx(below[(0, 1)].heights[1, 1])          # its north-west corner
    assert parent.heights[2, 3] == pytest.approx(below[(0, 1)].heights[2 * 1 + 1, 2 * 2 + 1])
    assert parent.error == 2.0   # a slope loses nothing; the floor is half the cell


def test_the_ground_has_a_quarter_of_the_samples_from_the_coarse_terrain_level_and_keeps_that_count_above(monkeypatch):
    monkeypatch.setattr(lod, "COARSE_TERRAIN_LEVEL", 2)
    below = {}
    for ix in range(2):
        for iy in range(2):
            t = slab(5, 4.0, lambda x, z, ix=ix, iy=iy: 0.05 * (x + 16.0 * ix) - 0.02 * (z + 16.0 * (1 - iy)))
            t.level, t.ix, t.iy = 1, ix, iy
            below[(ix, iy)] = t
    parent = lod.coarsen(below, 2, 0, 0)
    assert parent.samples == 3 and parent.size == 32.0 and parent.cell == 16.0
    assert parent.heights.shape == (5, 5) and parent.colours.shape == (3, 3, 3)
    for row in range(3):
        for col in range(3):
            assert parent.heights[1 + row, 1 + col] == pytest.approx(0.05 * 16 * col - 0.02 * 16 * row, abs=1e-4)
    assert (parent.colours == 90).all()
    assert parent.error == 4.0   # the slope is exact; the floor is half the cell the children's sample count would give
    parent.level = 2
    above = lod.coarsen({(0, 0): parent}, 3, 0, 0)
    assert above.samples == 3 and above.cell == 32.0
    assert above.error == 8.0   # 64 m over the 4 cells the full count would have: a floor of 8, not 16


def test_level_one_is_the_first_to_have_fewer_samples():
    below = {(ix, iy): slab(5, 2.0, lambda x, z: 0 * x) for ix in range(2) for iy in range(2)}
    for (ix, iy), t in below.items():
        t.ix, t.iy = ix, iy
    parent = lod.coarsen(below, 1, 0, 0)
    assert lod.COARSE_TERRAIN_LEVEL == 1 and parent.samples == 3 and parent.cell == 8.0 and parent.size == 16.0


def test_a_bump_in_the_ground_shows_in_the_error_of_a_coarse_tile(monkeypatch):
    monkeypatch.setattr(lod, "COARSE_TERRAIN_LEVEL", 2)
    t = slab(5, 4.0, lambda x, z: 0 * x)
    t.level = 1
    t.heights[1 + 1, 1 + 1] = 6.0   # one sample a level-2 tile skips
    parent = lod.coarsen({(0, 0): t}, 2, 0, 0)
    assert parent.error >= 6.0


def test_a_missing_quadrant_clears_its_bit():
    t = slab(5, 2.0, lambda x, z: 0 * x)
    assert lod.coarsen({(0, 0): t}, 1, 0, 0).children == 1


def test_a_tile_keeps_the_biggest_boxes_that_fit_its_vertex_budget(monkeypatch):
    monkeypatch.setattr(lod, "BOX_VERTEX_BUDGET", 5 * 4 * 2)   # two four-cornered boxes
    meshes, rings = [], []
    for k, side in enumerate((8.0, 12.0, 10.0)):
        mesh, ring = building(side, side, 4.0)
        meshes.append((mesh, 30 * k, 0))
        rings.append(ring + [30 * k, 0])
    boxes, kept, _ = lod.box_buildings(lod.merge_meshes(meshes), rings, lod.BOX_MIN_AREA, lambda x, z: 0.0)
    assert sorted(float(r[:, 0].max() - r[:, 0].min()) for r in kept) == [10.0, 12.0]

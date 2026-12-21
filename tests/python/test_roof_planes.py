"""Roof points and plane roofs in the build, from synthetic lidar: no network, no laspy."""

import json

import numpy as np
import pytest

from streetkit.adapters import roof_points_file
from streetkit.build import build_all
from streetkit.core import buildings as B
from streetkit.core.area import Area
from streetkit.core.lidar import Chunk, Lidar
from streetkit.core.mesh import Mesh
from streetkit.core.osm_model import Feature, OsmData
from streetkit.core.roof_planes import plan_height_at, with_plane_roof
from streetkit.core.roof_points import Returns, RoofPoints, collect, footprint_bounds
from test_ports import FlatGround, GridProjection, MemorySink

RING = np.array([[100.0, 200], [112, 200], [112, 208], [100, 208]])
ORIGIN = np.zeros(2)


def slope(e, n):
    """A roof that rises 0.4 m for every metre east: one plane the grid's flat, gabled and hipped roofs cannot fit."""
    return 5.0 + 0.4 * (e - 100)


def grid_lidar(roof) -> Lidar:
    """A one-metre height grid over RING's surroundings, with `roof(e, n)` standing on RING."""
    es, ns = 90 + np.arange(32) + 0.5, 220 - np.arange(32) - 0.5
    ge, gn = np.meshgrid(es, ns)
    height = np.where((ge > 100) & (ge < 112) & (gn > 200) & (gn < 208), roof(ge, gn), 0.0)
    return Lidar(Chunk(height.astype(np.float32), np.zeros_like(height, np.float32), 1.0, 90.0, 220.0))


def returns(roof, ground_z=1500.0, density=10.0, seed=4) -> list[Returns]:
    """Ground returns everywhere in 80 to 130, east, and last returns on the roof, at the ground's height plus the roof's."""
    rng = np.random.default_rng(seed)
    count = int(40 * 40 * density)
    e, n = rng.uniform(90, 130, count), rng.uniform(190, 230, count)
    on_roof = (e > 100) & (e < 112) & (n > 200) & (n < 208)
    z = np.where(on_roof, ground_z + roof(e, n), ground_z)
    ground_hits = ~on_roof | (rng.random(count) < 0.0)
    ground = Returns(e[ground_hits], n[ground_hits], z[ground_hits], np.ones(ground_hits.sum(), bool))
    roof_hits = on_roof
    last = Returns(e[roof_hits], n[roof_hits], z[roof_hits], np.zeros(roof_hits.sum(), bool))
    return [ground, last]


def roof_points(roof) -> RoofPoints:
    return collect(returns(roof), [RING], footprint_bounds([RING]))


def planned(roof) -> B.Plan:
    return B.plan_building(RING, [], {"building": "house"}, "w1", grid_lidar(roof), lambda e, n: np.zeros_like(e), ORIGIN, 0.0)


def test_roof_points_are_heights_above_the_ground_over_footprints_only():
    points = roof_points(slope)
    assert len(points) > 500
    assert np.all((points.east > 99) & (points.east < 113) & (points.north > 199) & (points.north < 209))
    e, n, h = points.near(RING, 0.0)
    assert np.abs(h - slope(e, n)).max() < 0.05      # the 1500 m ground is gone


def test_the_ground_under_a_roof_comes_from_the_ground_around_it():
    e, n, h = roof_points(lambda e, n: np.full_like(e, 6.0)).near(RING, 0.0)
    assert len(h) and np.abs(h - 6.0).max() < 0.05


def test_the_file_round_trips_and_is_the_same_bytes_twice(tmp_path):
    points = roof_points(slope)
    roof_points_file.write(tmp_path / "a.bin", points)
    roof_points_file.write(tmp_path / "b.bin", points)
    assert (tmp_path / "a.bin").read_bytes() == (tmp_path / "b.bin").read_bytes()
    back = roof_points_file.read(tmp_path / "a.bin")
    assert len(back) == len(points)
    assert np.abs(back.east - points.east).max() < 0.006 and np.abs(back.height - points.height).max() < 0.006


def test_an_empty_file_reads_back_empty(tmp_path):
    roof_points_file.write(tmp_path / "e.bin", RoofPoints.of([], [], []))
    assert len(roof_points_file.read(tmp_path / "e.bin")) == 0


def test_a_plane_roof_replaces_a_grid_roof_that_fits_worse():
    plan, lidar = planned(slope), grid_lidar(slope)
    assert plan.roof is None
    better = with_plane_roof(plan, RING, ORIGIN, roof_points(slope), lidar)
    assert better.roof is not None and better.steps == []
    heights = better.roof.height_at(np.array([102.0, 110.0]), np.array([204.0, 204.0]))
    assert heights == pytest.approx(slope(np.array([102.0, 110.0]), 0), abs=0.15)
    assert 4.9 < better.eave < 5.3          # the low wall: where the slope meets the western edge


def test_a_roof_the_grid_already_fits_is_kept():
    flat = lambda e, n: np.full_like(e, 6.0)
    plan = planned(flat)
    assert with_plane_roof(plan, RING, ORIGIN, roof_points(flat), grid_lidar(flat)) is plan


def test_a_plan_the_points_did_not_see_is_kept():
    plan = B.plan_building(RING, [], {"building": "house"}, "w1", None, lambda e, n: np.zeros_like(e), ORIGIN, 0.0)
    assert with_plane_roof(plan, RING, ORIGIN, RoofPoints.of([], [], []), grid_lidar(slope)) is plan


def test_a_plane_roof_is_drawn_with_walls_up_to_it():
    plan = with_plane_roof(planned(slope), RING, ORIGIN, roof_points(slope), grid_lidar(slope))
    mesh = Mesh()
    look = B.Look((200, 190, 180), (120, 110, 100), (240, 240, 240), "house")
    assert B.draw(mesh, plan, look, lambda a, b: False, lambda a, b: False) > 40
    tops = np.array(mesh.positions)[:, 1]
    assert tops.max() == pytest.approx(plan.ground + 5.0 + 0.4 * 12, abs=0.3)


def test_plan_height_at_reads_a_gable():
    plan = B.Plan(RING.copy(), [], 0.0, 0.0, 4.0, "gable", pitch=0.5, angle=0.0, rects=[(100.0, 200.0, 112.0, 208.0)])
    h = plan_height_at(plan, np.array([106.0, 106.0]), np.array([200.5, 204.0]))
    assert h[1] == pytest.approx(4.0 + 0.5 * 4, abs=0.01) and h[0] < h[1]


def test_the_build_draws_plane_roofs_only_when_it_has_points():
    area = Area("fake", 2.0, 1.0, 100.0, 2, 10.0).projected_by(GridProjection())
    corner = np.array([850.0, 1750.0])
    osm = OsmData()
    osm.areas.append(Feature("w1", {"building": "house"}, rings=[np.vstack([RING + corner, RING[:1] + corner])]))
    lidar = Lidar(Chunk(np.zeros((400, 400), np.float32), np.zeros((400, 400), np.float32), 1.0, 800.0, 2200.0))
    rng = np.random.default_rng(1)
    e, n = rng.uniform(950, 962, 2000), rng.uniform(1950, 1958, 2000)
    points = RoofPoints.of(e, n, slope(e - 850, n))
    plain = build_all(area, osm, FlatGround(), MemorySink(), lidar=lidar)
    planes = build_all(area, osm, FlatGround(), MemorySink(), lidar=lidar, roof_points=points)
    assert "roof planes" not in plain and planes["roof planes"] == 1
    assert plain["buildings"] == planes["buildings"] == 1


def test_roofs_in_area_json_is_grid_or_planes(tmp_path):
    path = tmp_path / "area.json"
    base = {"name": "a", "centre_lat": 52.37, "centre_lon": 4.90, "tile_size_m": 100, "tiles_across": 2, "cell_m": 10}
    path.write_text(json.dumps(base))
    assert Area.load(path).roofs == "grid"
    path.write_text(json.dumps({**base, "roofs": "planes"}))
    assert Area.load(path).roofs == "planes"
    path.write_text(json.dumps({**base, "roofs": "voxels"}))
    with pytest.raises(ValueError):
        Area.load(path)

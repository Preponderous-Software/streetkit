"""Mountain terrain: rock by slope and from OSM, only where the area asks for it."""

import json

import numpy as np
import pytest

from streetkit.core.area import Area
from streetkit.core.osm_model import Feature, OsmData
from streetkit.core.terrain import BARE_ROCK, ROCK, SCREE, ROCK_FULL, ROCK_FROM, paint_slopes, slope_degrees, value_noise
from streetkit.core.tiles import GRASS, Tile, painted_areas, terrain_grids


class Ramp:
    """Ground that rises `rise` metres per metre going east."""
    spacing = 2.0

    def __init__(self, rise):
        self.rise = rise

    def height(self, east, north):
        return np.asarray(east, float) * self.rise


def area(terrain=""):
    return Area("t", 0, 0, 100.0, 1, 2.0, terrain=terrain)


def test_slope_is_the_angle_of_the_ground():
    grid = np.tile(np.arange(6, dtype=float), (6, 1))   # one metre per cell eastwards
    assert slope_degrees(grid, 1.0) == pytest.approx(np.full((4, 4), 45.0))
    assert slope_degrees(grid, 2.0) == pytest.approx(np.full((4, 4), np.degrees(np.arctan(0.5))))


def test_flat_ground_stays_as_painted_and_a_cliff_face_turns_to_rock():
    for rise, rocky in ((0.0, False), (np.tan(np.radians(ROCK_FULL + 3)), True)):
        _, _, colours = terrain_grids(area("mountain"), Tile(0, 0), [], Ramp(rise), 0.0)
        assert (colours == np.array(GRASS)).all() != rocky
        assert (colours[..., 0] > colours[..., 1] + 30).all() == rocky   # sandstone is red where meadow is green


def test_the_slope_blends_in_between_the_thresholds():
    middle = np.tan(np.radians((ROCK_FROM + ROCK_FULL) / 2))
    _, _, colours = terrain_grids(area("mountain"), Tile(0, 0), [], Ramp(middle), 0.0)
    assert (colours[..., 0] > GRASS[0] + 10).all() and (colours[..., 0] < ROCK[0] - 10).all()   # neither meadow nor sandstone


def test_an_area_without_terrain_never_colours_by_slope():
    steep = Ramp(5.0)
    _, _, colours = terrain_grids(area(), Tile(0, 0), [], steep, 0.0)
    assert (colours == np.array(GRASS)).all()
    rock = OsmData(areas=[Feature("w", {"natural": "bare_rock"}, rings=[np.array([(0, 0), (50, 0), (50, 50), (0, 50)], float)])])
    assert painted_areas(rock) == []


def test_rock_is_deterministic_and_varied():
    _, h1, c1 = terrain_grids(area("mountain"), Tile(0, 0), [], Ramp(3.0), 0.0)
    _, _, c2 = terrain_grids(area("mountain"), Tile(0, 0), [], Ramp(3.0), 0.0)
    assert (c1 == c2).all()
    assert len({tuple(c) for c in c1.reshape(-1, 3)}) > 20


def test_noise_agrees_wherever_two_tiles_meet():
    e, n = np.array([100.0, 200.5]), np.array([7.0, -3.2])
    assert (value_noise(e, n, 7.0) == value_noise(e.copy(), n.copy(), 7.0)).all()
    assert ((value_noise(e, n, 7.0) >= 0) & (value_noise(e, n, 7.0) < 1)).all()


def test_water_stays_water_on_a_slope():
    water = np.full((3, 3, 3), (72, 108, 138), np.uint8)
    ground = np.fromfunction(lambda r, c: c * 5.0, (5, 5))
    paint_slopes(water, ground, np.zeros((3, 3)), np.zeros((3, 3)), 1.0)
    assert (water == np.array((72, 108, 138))).all()


def test_mapped_rock_is_painted_over_a_park_on_mountain_terrain():
    square = lambda x0, x1: np.array([(x0, 0), (x1, 0), (x1, 100), (x0, 100)], float)
    osm = OsmData(areas=[Feature("p", {"leisure": "park"}, rings=[square(0, 100)]),
                         Feature("r", {"natural": "bare_rock"}, rings=[square(40, 60)]),
                         Feature("s", {"natural": "scree"}, rings=[square(80, 100)])])
    painted = painted_areas(osm, "mountain")
    assert len(painted) == 3
    _, _, colours = terrain_grids(area("mountain"), Tile(0, 0), painted, Ramp(0.0), 0.0)
    # tile (0, 0) is the 100 m square whose north-west corner is at north 100; columns run east
    assert tuple(colours[10, 10]) == (100, 148, 76)
    assert tuple(colours[10, 25]) == BARE_ROCK
    assert tuple(colours[10, 45]) == SCREE


def test_a_mapped_cliff_is_a_strip_of_rock_along_it():
    cliff = Feature("c", {"natural": "cliff"}, line=np.array([(20.0, 10.0), (80.0, 10.0)]))
    painted = painted_areas(OsmData(lines=[cliff]), "mountain")
    assert len(painted) == 1
    _, _, colours = terrain_grids(area("mountain"), Tile(0, 0), painted, Ramp(0.0), 0.0)
    assert tuple(colours[45, 25]) == BARE_ROCK    # 10 m north of the south edge: row 45 of 51
    assert tuple(colours[30, 25]) == GRASS


def test_area_json_names_the_terrain(tmp_path):
    path = tmp_path / "area.json"
    base = {"name": "a", "centre_lat": 40.0, "centre_lon": -105.3, "tile_size_m": 500, "tiles_across": 1, "cell_m": 2}
    path.write_text(json.dumps({**base, "terrain": "mountain"}))
    assert Area.load(path).terrain == "mountain"
    path.write_text(json.dumps(base))
    assert Area.load(path).terrain == ""
    path.write_text(json.dumps({**base, "terrain": "swamp"}))
    with pytest.raises(ValueError, match="terrain"):
        Area.load(path)


def test_a_stray_dem_pixel_is_flattened_but_a_sheer_face_is_not():
    from streetkit.core.terrain import despike
    ground = np.fromfunction(lambda r, c: r * 0.5 + c * 0.2, (9, 9))
    spiked = ground.copy()
    spiked[4, 4] += 40.0                       # a needle
    assert despike(spiked, 1.0)[4, 4] == pytest.approx(ground[4, 4], abs=0.5)
    cliff = np.where(np.arange(9) < 4, 0.0, 9.0)[None, :].repeat(9, axis=0)   # nine metres in one cell: nearly vertical
    assert (despike(cliff, 1.0) == cliff).all()
    assert (despike(spiked, 1.0)[0] == spiked[0]).all()      # the border row is only read


def test_a_one_metre_cell_gives_a_tile_five_hundred_and_one_samples_across():
    big = Area("t", 0, 0, 500.0, 1, 1.0, terrain="mountain")
    samples, heights, colours = terrain_grids(big, Tile(0, 0), [], Ramp(0.0), 0.0)
    assert samples == 501 and heights.shape == (503, 503) and colours.shape == (501, 501, 3)


def test_the_sandstone_is_banded_along_beds_that_dip_east():
    from streetkit.core.terrain import BED_DIP, bedding
    import math
    east = np.linspace(0.0, 200.0, 4000)
    flat = bedding(east, np.full_like(east, 1900.0))
    assert flat.max() - flat.min() > 0.2                      # the bands show
    along_a_bed = bedding(east, 1900.0 - east * math.tan(math.radians(BED_DIP)))
    assert np.ptp(along_a_bed) < 1e-9                         # a bed is one brightness all along its length
    assert bedding(np.array([10.0]), np.array([5.0])) == pytest.approx(bedding(np.array([10.0]), np.array([5.0])))


def test_dry_ground_is_tan_mottled_and_agrees_across_tiles():
    import numpy as np
    from streetkit.core.terrain import DRY_GRASS, ground_colours
    east, north = np.meshgrid(np.arange(0, 200, 1.0), np.arange(0, 200, 1.0))
    dry = ground_colours(east, north, "dry", (112, 142, 84))
    assert dry[..., 0].mean() > dry[..., 2].mean() + 30          # tan, not green or grey
    assert dry.std(axis=(0, 1)).min() > 2                         # mottled, not flat
    assert abs(dry[..., 0].mean() - DRY_GRASS[0]) < 40
    again = ground_colours(east[50:, 50:], north[50:, 50:], "dry", (112, 142, 84))
    assert np.array_equal(again, dry[50:, 50:])                   # a tile cut anywhere gets the same colours
    lawn = ground_colours(east, north, "", (112, 142, 84))
    assert (lawn == np.array([112, 142, 84], np.float32)).all()


def test_area_json_rejects_an_unknown_ground(tmp_path):
    import json
    import pytest
    from streetkit.core.area import Area
    base = {"name": "t", "centre_lat": 40.0, "centre_lon": -105.0, "tile_size_m": 100, "cell_m": 1}
    (tmp_path / "area.json").write_text(json.dumps(base | {"ground": "dry"}))
    assert Area.load(tmp_path / "area.json").ground == "dry"
    (tmp_path / "area.json").write_text(json.dumps(base | {"ground": "mud"}))
    with pytest.raises(ValueError):
        Area.load(tmp_path / "area.json")

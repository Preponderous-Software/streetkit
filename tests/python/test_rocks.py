import json

import numpy as np
import pytest

from streetkit.core.area import Area
from streetkit.core.rocks import raise_grid


def grid(shape=(20, 20)):
    return np.zeros(shape, np.float32), np.zeros(shape, np.float32), np.zeros(shape, bool), np.zeros(shape, bool)


def test_a_fin_one_cell_wide_inside_the_outline_keeps_its_height():
    height, leafy, inside, clear = grid()
    height[4:16, 10] = 30.0
    inside[2:18, 5:15] = True
    assert (raise_grid(height, leafy, inside, clear)[5:15, 10] == 30.0).all()


def test_nothing_is_raised_away_from_mapped_rock_or_on_a_path():
    height, leafy, inside, clear = grid()
    height[:, 1] = height[:, 10] = 20.0
    inside[:, 9:12] = True
    clear[8:12, :] = True
    out = raise_grid(height, leafy, inside, clear)
    assert (out[:, 1] == 0).all() and (out[9:11, 10] == 0).all() and out[2, 10] == 20.0


def test_a_low_leafy_juniper_is_not_stone_and_a_lone_spike_is_cut():
    height, leafy, inside, clear = grid()
    inside[:] = True
    height[3:6, 3:6], leafy[3:6, 3:6] = 5.0, 0.9
    height[12, 12] = 60.0
    out = raise_grid(height, leafy, inside, clear)
    assert (out[3:6, 3:6] == 0).all() and out[12, 12] < 1.0


def test_the_key_is_opt_in_and_needs_mountain_terrain(tmp_path):
    base = {"name": "x", "centre_lat": 38.9, "centre_lon": -104.9, "tile_size_m": 500, "tiles_across": 1, "cell_m": 1}
    path = tmp_path / "area.json"
    path.write_text(json.dumps(base))
    assert Area.load(path, None).rock_surface == ""
    path.write_text(json.dumps({**base, "rock_surface": "lidar"}))
    with pytest.raises(ValueError, match="mountain"):
        Area.load(path, None)


def test_teeth_on_a_crest_come_down_and_the_crest_stays():
    height, leafy, inside, clear = grid((30, 40))
    height[14:17, 5:35] = 30.0
    height[15, 12], height[15, 20:22] = 45.0, 42.0
    inside[10:21, 3:37] = True
    crest = raise_grid(height, leafy, inside, clear)[15, 7:33]
    assert crest.max() < 31.0 and crest.min() > 29.0


def test_a_thin_fin_running_across_the_grid_keeps_its_height():
    height, leafy, inside, clear = grid((30, 30))
    for i in range(5, 25):
        height[i, i] = height[i, i + 1] = 25.0
    inside[2:28, 2:28] = True
    out = raise_grid(height, leafy, inside, clear)
    assert min(out[i, i] for i in range(8, 22)) > 24.0

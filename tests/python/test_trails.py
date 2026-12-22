"""Trails: width and colour by kind, difficulty and surface, only where the area is a mountain."""

import numpy as np
import pytest

from streetkit.core.area import Area
from streetkit.core.osm_model import Feature, OsmData
from streetkit.core.roads import CONCRETE
from streetkit.core.tiles import build_tiles
from streetkit.core.trails import DIRT, MIN_WIDTH, trail_style


class FlatDem:
    spacing = 10.0

    def height(self, east, north):
        return np.asarray(east, np.float64) * 0.0 + 1500.0


def test_a_path_is_a_narrow_line_of_dirt_and_a_track_is_wider():
    path_width, path_colour = trail_style({"highway": "path"})
    track_width, track_colour = trail_style({"highway": "track"})
    assert path_colour == DIRT and path_width < 1.5 < track_width and track_colour != path_colour


def test_harder_trails_are_narrower_and_rockier():
    widths, reds = [], []
    for scale in ("hiking", "mountain_hiking", "demanding_mountain_hiking", "alpine_hiking", "difficult_alpine_hiking"):
        width, (r, g, b) = trail_style({"highway": "path", "sac_scale": scale})
        widths.append(width)
        reds.append(r - g)       # the more of the sandstone shows, the redder against green
    assert widths == sorted(widths, reverse=True) and reds == sorted(reds) and widths[0] > widths[-1]
    assert min(widths) >= MIN_WIDTH


def test_a_named_surface_beats_the_kind_of_way():
    assert trail_style({"highway": "path", "surface": "asphalt"})[1] == (92, 92, 94)
    assert trail_style({"highway": "path", "surface": "no-such-surface"})[1] == DIRT


def paths(terrain, tags, monkeypatch):
    monkeypatch.setattr(Area, "centre_utm", lambda self: (50.0, 50.0))
    area = Area("t", 0.0, 0.0, 100.0, 1, 10.0, terrain=terrain)
    osm = OsmData(lines=[Feature("w", {"highway": "path", **tags}, line=np.array([(10.0, 50.0), (90.0, 50.0)]))])
    tiles, _ = build_tiles(area, osm, FlatDem())
    mesh = tiles[(0, 0)].meshes["paths"]
    xs = np.array(mesh.positions)
    return xs[:, 2].max() - xs[:, 2].min(), tuple(mesh.colors[0])


def test_a_town_keeps_its_grey_paths_and_a_mountain_gets_trails(monkeypatch):
    town_width, town_colour = paths("", {"sac_scale": "alpine_hiking"}, monkeypatch)
    trail_width, trail_colour = paths("mountain", {}, monkeypatch)
    hard_width, hard_colour = paths("mountain", {"sac_scale": "alpine_hiking"}, monkeypatch)
    assert town_width == pytest.approx(1.5, abs=0.6) and town_colour == CONCRETE
    assert trail_colour == DIRT and trail_width < town_width
    assert hard_width < trail_width and hard_colour != trail_colour

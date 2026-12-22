"""Trails for a mountain area: width and colour by the kind of way, how hard it is (sac_scale) and what it is made of
(surface). A town's paths are concrete; a trail is a worn line of dirt, and a harder one is narrower and rockier."""

from __future__ import annotations

import numpy as np

from .terrain import BARE_ROCK

TRAIL_HIGHWAYS = ("path", "footway", "track", "steps", "bridleway")
DIRT = (196, 166, 124)
WIDTHS = {"path": 1.3, "footway": 1.7, "track": 3.2, "steps": 1.6, "bridleway": 2.2}
COLOURS = {"track": (206, 182, 142), "steps": (150, 134, 116), "bridleway": (200, 172, 130)}
SURFACES = {"paved": (112, 112, 110), "asphalt": (92, 92, 94), "concrete": (150, 148, 142), "paving_stones": (140, 136, 130),
            "dirt": DIRT, "ground": DIRT, "earth": DIRT, "unpaved": DIRT, "gravel": (170, 160, 142), "fine_gravel": (176, 166, 148), "compacted": (164, 148, 120),
            "rock": BARE_ROCK, "rocky": BARE_ROCK, "grass": (112, 134, 84), "sand": (200, 180, 140)}
# sac_scale: how much narrower the trail is than usual, and how much of the rock around it shows in its colour.
HARDER = {"mountain_hiking": (0.85, 0.15), "demanding_mountain_hiking": (0.7, 0.4), "alpine_hiking": (0.6, 0.7),
          "demanding_alpine_hiking": (0.5, 0.85), "difficult_alpine_hiking": (0.5, 0.85)}
MIN_WIDTH = 0.5


def trail_style(tags: dict) -> tuple[float, tuple]:
    """(width in metres, sRGB colour) of a trail from its OSM tags."""
    highway = tags.get("highway")
    base = SURFACES.get(tags.get("surface"), COLOURS.get(highway, DIRT))
    narrower, rocky = HARDER.get(tags.get("sac_scale"), (1.0, 0.0))
    rgb = np.array(base, float) * (1 - rocky) + np.array(BARE_ROCK, float) * rocky
    return max(WIDTHS[highway] * narrower, MIN_WIDTH), tuple(int(round(c)) for c in rgb)

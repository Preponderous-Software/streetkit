"""Mountain terrain: ground colour from the slope, and the rock OSM maps. A steep face is rock whatever the map says
grows there, so with `"terrain": "mountain"` the colour of a terrain sample turns to sandstone as its slope steepens.
Everything here is deterministic: noise is hashed from world coordinates, so two tiles agree along their shared edge."""

from __future__ import annotations

import math

import numpy as np

from .mesh import ribbon_stations

TERRAINS = ("", "mountain")
GROUNDS = ("", "dry")                  # the ground's base colour: "" lawn green, "dry" the tan grass of the foothills
DRY_GRASS = (178, 160, 112)            # cured grama and needle grass
DRY_SCRUB = (128, 130, 86)             # the darker green of scrub oak and yucca patches in it
DRY_SCRUB_SCALE, DRY_FINE_SCALE = 38.0, 6.0   # metres: the size of scrub patches, and of the finer mottling
ROCK = (204, 154, 122)                 # sandstone
BARE_ROCK = (196, 148, 118)
SCREE = (170, 152, 136)
WATER = (72, 108, 138)
ROCK_FROM, ROCK_FULL = 28.0, 42.0     # degrees: the slope where rock starts to show through, and where it is all rock
SPIKE_CELLS = 6.0                     # a sample this many cells off the median of its neighbours is a DEM fault, not a face
CLIFF_WIDTH = 6.0                     # metres of rock painted along a mapped cliff
BED_DIP = 25.0                        # degrees the sandstone's beds dip toward the east
BED_BROAD, BED_FINE, BED_JOINT = 7.0, 2.6, 4.1   # metres between beds: broad bands, fine bands, thin dark joints
BED_JOINT_WIDTH = 0.08                # a joint is this share of a bed to each side of its line, so it stays thin
OSM_ROCK = {"bare_rock": BARE_ROCK, "scree": SCREE, "cliff": BARE_ROCK}


def slope_degrees(heights: np.ndarray, cell: float) -> np.ndarray:
    """The slope of every sample inside a height grid that has one extra sample all round."""
    dx = (heights[1:-1, 2:] - heights[1:-1, :-2]) / (2 * cell)
    dz = (heights[2:, 1:-1] - heights[:-2, 1:-1]) / (2 * cell)
    return np.degrees(np.arctan(np.hypot(dx, dz)))


def despike(heights: np.ndarray, cell: float) -> np.ndarray:
    """The heights with every sample that stands further than SPIKE_CELLS cells from the median of its four neighbours
    set to that median. A DEM's nodata pit or stray pixel would otherwise be a needle or a hole in a cliff; a real face,
    even a vertical one, steps by about a cell, so it is never touched. The border row only serves the neighbours."""
    near = np.stack([heights[:-2, 1:-1], heights[2:, 1:-1], heights[1:-1, :-2], heights[1:-1, 2:]])
    median = np.median(near, axis=0)
    inner = heights[1:-1, 1:-1]
    out = heights.copy()
    out[1:-1, 1:-1] = np.where(np.abs(inner - median) > SPIKE_CELLS * cell, median, inner)
    return out


def lattice_noise(ix: np.ndarray, iy: np.ndarray) -> np.ndarray:
    """A fixed pseudo-random number in [0, 1) for each integer lattice point: the same wherever and whenever it is asked."""
    h = (ix.astype(np.int64) * 73856093) ^ (iy.astype(np.int64) * 19349663)
    h = (h ^ (h >> 13)) * 1274126177 & 0xFFFFFFFF
    return (h ^ (h >> 16)) % 65536 / 65536.0


def value_noise(east: np.ndarray, north: np.ndarray, scale: float) -> np.ndarray:
    """Smooth noise in [0, 1) that varies over about `scale` metres."""
    x, y = east / scale, north / scale
    x0, y0 = np.floor(x), np.floor(y)
    fx, fy = x - x0, y - y0
    fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    a, b = lattice_noise(x0, y0), lattice_noise(x0 + 1, y0)
    c, d = lattice_noise(x0, y0 + 1), lattice_noise(x0 + 1, y0 + 1)
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


def rock_tone(east: np.ndarray, north: np.ndarray, height: np.ndarray, climb: float = 0.0) -> np.ndarray:
    """The sandstone colour of each sample: lighter or darker by noise, and banded by the beds of rock it lies across.
    `climb` moves the noise with height: without it the noise depends on the plan position alone and draws vertical
    stripes down a tall face."""
    x, y = (east + climb * height, north + climb * height) if climb else (east, north)
    shade = 1.0 + 0.16 * (value_noise(x, y, 7.0) - 0.5) + 0.10 * (value_noise(x, y, 1.7) - 0.5)
    return np.array(ROCK, np.float32) * (shade * bedding(east, height))[..., None].astype(np.float32)


def bedding(east: np.ndarray, height: np.ndarray) -> np.ndarray:
    """A brightness factor from the sandstone's layers. The beds dip toward the east, so a bed is the set of points whose
    height plus east * tan(dip) is the same: bands that slope down the face like the real slabs' lines, a broad one
    and a finer one, with a thin dark joint between some beds."""
    along = height + east * math.tan(math.radians(BED_DIP))
    broad, fine = np.sin(along * (2 * np.pi / BED_BROAD)), np.sin(along * (2 * np.pi / BED_FINE) + 1.3)
    joint = np.clip(1.0 - np.abs(((along / BED_JOINT) % 1.0) - 0.5) / BED_JOINT_WIDTH, 0.0, 1.0)
    return 1.0 + 0.12 * broad + 0.07 * fine - 0.22 * joint


def paint_slopes(colours: np.ndarray, heights: np.ndarray, east: np.ndarray, north: np.ndarray, cell: float) -> None:
    """Turns the colour of steep ground to rock, in place. Water stays water. `heights` has the border row."""
    slope = slope_degrees(heights, cell)
    share = np.clip((slope - ROCK_FROM) / (ROCK_FULL - ROCK_FROM), 0.0, 1.0)
    share = share * share * (3 - 2 * share)
    share[(colours == np.array(WATER, np.uint8)).all(axis=-1)] = 0.0
    rock = rock_tone(east, north, heights[1:-1, 1:-1])
    mixed = colours.astype(np.float32) * (1 - share[..., None]) + rock * share[..., None]
    colours[:] = np.clip(np.rint(mixed), 0, 255).astype(np.uint8)


def cliff_ring(line: np.ndarray) -> np.ndarray | None:
    """A mapped cliff as the outline of a strip of rock CLIFF_WIDTH metres wide along it, or None for a degenerate line."""
    stations = ribbon_stations(line, CLIFF_WIDTH)
    if stations is None:
        return None
    pts, side = stations
    half = side * (CLIFF_WIDTH / 2)
    return np.vstack([pts + half, (pts - half)[::-1]])


def ground_colours(east: np.ndarray, north: np.ndarray, ground: str, lawn: tuple) -> np.ndarray:
    """The base colour of each point before anything is painted on it: `lawn` everywhere, or for "dry" tan grass
    mottled with patches of darker scrub. Hashed from world coordinates, so two tiles agree along their shared edge."""
    if ground != "dry":
        return np.broadcast_to(np.array(lawn, np.float32), east.shape + (3,)).copy()
    patch = value_noise(east, north, DRY_SCRUB_SCALE)
    scrub = np.clip((patch - 0.55) / 0.25, 0.0, 1.0) * 0.8                 # a patch where the broad noise is high
    fine = value_noise(east + 1000.0, north - 1000.0, DRY_FINE_SCALE)
    tone = 0.92 + 0.16 * fine                                              # each few metres a little lighter or darker
    base = np.array(DRY_GRASS, np.float32) * (1 - scrub[..., None]) + np.array(DRY_SCRUB, np.float32) * scrub[..., None]
    return base * tone[..., None]

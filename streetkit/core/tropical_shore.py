"""The sea of a tropical coast ("style": "tropical"): turquoise over sand near the land, deeper blue outward, dark patches
of reef, wet sand at the water's edge and lava rock where the shore is steep. No depths are known: the colour goes by the
distance from the shore, so the shallows are painted and not surveyed. Everything is a function of the position alone, from
fields made once for the whole area, so tiles agree along their edges and with the overview."""

from __future__ import annotations

import functools
import math
from dataclasses import dataclass

import numpy as np

from .mesh import points_in_ring
from .terrain import slope_degrees, value_noise

SEA_LEVEL = 0.7               # metres above the elevation model's zero: below this is water
SEA_FAR = (18, 86, 138)       # the open sea, which an app continues to the horizon (include/streetkit/tropical.h)
# The water's colour by metres from the shore; between two of them it is mixed.
DEPTHS = [(0.0, (176, 206, 192)), (12.0, (134, 192, 184)), (45.0, (90, 172, 174)), (120.0, (56, 148, 168)),
          (260.0, (36, 122, 160)), (520.0, (24, 100, 148)), (900.0, SEA_FAR)]
SEA_REACH = DEPTHS[-1][0]
REEF = (22, 84, 104)
REEF_FROM, REEF_FULL, REEF_TO, REEF_END = 50.0, 130.0, 330.0, 560.0   # metres from the shore where patches of reef begin, peak and end
ROCK_REEF_M = 110.0           # round a rocky shore the water is dark with rock out to here
EDGE_FADE_M = 350.0           # the shallows narrow to nothing over this much of the area's edge, to meet the open sea
SAND, SAND_PALE = (208, 188, 152), (218, 202, 172)
WET_SAND = (177, 154, 120)
FOAM = (236, 244, 238)
SHORE_SAND_M = 14.0           # an unmapped shore is sand this far from the water, give or take
SAND_TOP = 3.4                # and no higher than this many metres above the sea
WET_TOP = 1.2                 # metres above SEA_LEVEL that the sand is dry from, give or take; damp below, wettest at the water
WASH_M = 0.2                  # the water thins out over this height each side of SEA_LEVEL
LAVA, LAVA_WARM = (52, 46, 44), (88, 70, 60)
LAVA_REACH_M = 60.0           # rock this near the sea is lava
LAVA_SPILL_M = 95.0           # and the low shore this near a rocky one is broken rock too, where the map has no sand
LAVA_FROM, LAVA_FULL = 24.0, 36.0   # degrees: where the slope of a shore starts to be rock, and is all rock
FIELD_SIDE = 1250             # cells a side of the area's fields, at most


def distance_to(mask: np.ndarray, cell: float, reach: float) -> np.ndarray:
    """Metres from each cell to the nearest set cell, no more than `reach`. Exact between cell centres: along the columns
    first, then the best of the row's neighbours."""
    rows = mask.shape[0]
    up = np.full(mask.shape, np.inf, np.float32)
    run = np.full(mask.shape[1], np.inf, np.float32)
    for r in range(rows):
        run = np.where(mask[r], 0.0, run + 1.0)
        up[r] = run
    run = np.full(mask.shape[1], np.inf, np.float32)
    for r in range(rows - 1, -1, -1):
        run = np.where(mask[r], 0.0, run + 1.0)
        up[r] = np.minimum(up[r], run)
    steps = min(int(math.ceil(reach / cell)), mask.shape[1] - 1)
    column = up * up
    best = column.copy()
    for k in range(1, steps + 1):
        best[:, k:] = np.minimum(best[:, k:], column[:, :-k] + k * k)
        best[:, :-k] = np.minimum(best[:, :-k], column[:, k:] + k * k)
    return np.minimum(np.sqrt(best) * cell, reach).astype(np.float32)


@dataclass(frozen=True)
class Field:
    """A smooth function of the position over the area: a grid of samples, read bilinearly."""
    west: float
    north: float
    cell: float
    values: np.ndarray           # rows from the north

    def at(self, east: np.ndarray, north: np.ndarray) -> np.ndarray:
        rows, cols = self.values.shape
        x = np.clip((np.asarray(east, float) - self.west) / self.cell, 0, cols - 1)
        y = np.clip((self.north - np.asarray(north, float)) / self.cell, 0, rows - 1)
        c, r = np.minimum(x.astype(int), cols - 2), np.minimum(y.astype(int), rows - 2)
        u, v = x - c, y - r
        z = self.values
        return (z[r, c] * (1 - u) + z[r, c + 1] * u) * (1 - v) + (z[r + 1, c] * (1 - u) + z[r + 1, c + 1] * u) * v


class Grid:
    """The points an area's fields are sampled at."""

    def __init__(self, area):
        self.west, self.south, self.east, self.north = area.bounds()
        span = max(self.east - self.west, self.north - self.south)
        self.cell = max(area.cell, math.ceil(span / FIELD_SIDE))
        cols, rows = int(math.ceil((self.east - self.west) / self.cell)) + 1, int(math.ceil((self.north - self.south) / self.cell)) + 1
        self.gx, self.gy = np.meshgrid(self.west + np.arange(cols) * self.cell, self.north - np.arange(rows) * self.cell)

    def heights(self, dem) -> np.ndarray:
        return dem.height(self.gx.reshape(-1), self.gy.reshape(-1)).reshape(self.gx.shape)

    def field(self, values: np.ndarray) -> Field:
        return Field(self.west, self.north, self.cell, values.astype(np.float32))

    def inside(self, rings: list) -> np.ndarray:
        """Which points lie in any of the rings."""
        mask = np.zeros(self.gx.shape, bool)
        for ring in rings:
            (w, s), (e, n) = ring.min(axis=0), ring.max(axis=0)
            c0, c1 = max(0, int((w - self.west) // self.cell)), int((e - self.west) // self.cell) + 2
            r0, r1 = max(0, int((self.north - n) // self.cell)), int((self.north - s) // self.cell) + 2
            if c1 <= 0 or r1 <= 0 or c0 >= mask.shape[1] or r0 >= mask.shape[0]:
                continue
            window = (slice(r0, r1), slice(c0, c1))
            mask[window] |= points_in_ring(self.gx[window], self.gy[window], ring)
        return mask


@dataclass(frozen=True)
class Shore:
    """Where the water, the sand and the rock of an area's coast are."""
    offshore: Field              # metres from the land, 0 on it
    inland: Field                # metres from the water, 0 in it
    rocky: Field                 # 0..1: how much of the ground is steep rock
    rock_near: Field             # metres from a rocky shore
    bounds: tuple


@functools.lru_cache(maxsize=2)
def shore_of(area, dem) -> Shore | None:
    """The coast of an area, or None where it has no sea. Made once and shared by every tile and the overview."""
    grid = Grid(area)
    heights = grid.heights(dem)
    water = heights < SEA_LEVEL
    if not water.any():
        return None
    offshore = distance_to(~water, grid.cell, SEA_REACH) if not water.all() else np.full(water.shape, SEA_REACH)
    inland = distance_to(water, grid.cell, 4 * LAVA_REACH_M)
    slope = slope_degrees(np.pad(heights, 1, mode="edge"), grid.cell)
    steep = np.clip((slope - LAVA_FROM) / (LAVA_FULL - LAVA_FROM), 0.0, 1.0) * (inland <= LAVA_REACH_M) * ~water
    # One steep cell is the face of a wall or a dune: a rocky shore has many together.
    dense = mean_near(steep, max(1, int(round(16.0 / grid.cell))))
    rocky = np.clip((dense - 0.16) / 0.22, 0.0, 1.0)
    rock = rocky > 0.5
    rock_near = distance_to(rock, grid.cell, 2 * ROCK_REEF_M) if rock.any() else np.full(water.shape, 2 * ROCK_REEF_M)
    return Shore(grid.field(offshore), grid.field(inland), grid.field(rocky), grid.field(rock_near), area.bounds())


def mean_near(values: np.ndarray, radius: int) -> np.ndarray:
    """The mean over the square of cells within `radius` of each."""
    side = 2 * radius + 1
    total = np.pad(np.pad(values, radius, mode="edge").cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    return (total[side:, side:] - total[:-side, side:] - total[side:, :-side] + total[:-side, :-side]) / side ** 2


def mottle(east: np.ndarray, north: np.ndarray, scale: float) -> np.ndarray:
    """Cloudy noise in [0, 1) that varies over about `scale` metres: three layers of value noise, each finer and turned from
    the last, so that no edge of a patch follows the grid."""
    total, x, y = 0.0, east, north
    for weight, size, angle in ((0.55, scale, 0.6), (0.3, scale / 2.1, 1.7), (0.15, scale / 4.7, 2.9)):
        c, s = math.cos(angle), math.sin(angle)
        total = total + weight * value_noise(x * c - y * s, x * s + y * c, size)
    return total


def mix(a: np.ndarray, b, share: np.ndarray) -> np.ndarray:
    return a * (1 - share[..., None]) + np.asarray(b, np.float32) * share[..., None]


def step(x: np.ndarray, start: float, end: float) -> np.ndarray:
    t = np.clip((x - start) / (end - start), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def water_colour(shore: Shore, east: np.ndarray, north: np.ndarray) -> np.ndarray:
    """The colour of the sea at each point, whether or not there is sea there."""
    off, rock = shore.offshore.at(east, north), shore.rock_near.at(east, north)
    west, south, right, top = shore.bounds
    margin = np.minimum.reduce([east - west, right - east, north - south, top - north])
    edge = 1.0 - np.clip(margin / EDGE_FADE_M, 0.0, 1.0)
    # The bottom is uneven, so the bands of colour wander; further out than the shallows nothing is left of that.
    wander = 0.6 + 0.8 * mottle(east, north, 110.0)
    depth = off * wander * (1.0 + 14.0 * edge * edge) + SEA_REACH * step(off, 0.6 * SEA_REACH, SEA_REACH)
    at = [d for d, _ in DEPTHS]
    colour = np.stack([np.interp(depth, at, [c[k] for _, c in DEPTHS]) for k in range(3)], axis=-1).astype(np.float32)

    patches = mottle(east - 300.0, north + 900.0, 74.0)
    belt = step(off, REEF_FROM, REEF_FULL) * (1.0 - step(off, REEF_TO, REEF_END))
    broken = 0.72 + 0.5 * (mottle(east, north, 13.0) - 0.3)                    # coral heads with sand between them
    reef = step(patches, 0.50, 0.70) * belt * 0.5 * broken
    beside_rock = step(patches, 0.22, 0.50) * (1.0 - step(rock, 0.45 * ROCK_REEF_M, ROCK_REEF_M)) * 0.75 * broken
    colour = mix(colour, REEF, np.maximum(reef, beside_rock) * (1.0 - edge))
    calm = step(depth, 0.5 * SEA_REACH, SEA_REACH)          # the open sea is one flat colour, the one an app carries on with
    swell = 1.0 + (0.07 * (mottle(east, north, 47.0) - 0.5) + 0.05 * (mottle(east, north, 9.0) - 0.5)) * (1.0 - calm)
    return colour * swell[..., None].astype(np.float32)


def sand_colour(east: np.ndarray, north: np.ndarray, above_sea: np.ndarray) -> np.ndarray:
    """Golden sand, paler where it is dry and dark where the waves have just been."""
    pale = mottle(east, north, 15.0)
    colour = mix(np.broadcast_to(np.array(SAND, np.float32), east.shape + (3,)), SAND_PALE, pale)
    dry_from = SEA_LEVEL + WET_TOP * (0.75 + 0.5 * mottle(east + 70.0, north, 26.0))
    return mix(colour, WET_SAND, 1.0 - step(above_sea, SEA_LEVEL + 0.25, dry_from))


def lava_colour(east: np.ndarray, north: np.ndarray, above_sea: np.ndarray) -> np.ndarray:
    """Dark, broken rock: black with rusty brown in it, and darkest where it is wet."""
    x, y = east + 0.8 * above_sea, north + 0.8 * above_sea
    colour = mix(np.broadcast_to(np.array(LAVA, np.float32), east.shape + (3,)), LAVA_WARM, value_noise(x, y, 6.0))
    shade = 0.8 + 0.4 * value_noise(x + 50.0, y, 2.6)
    return colour * (shade * (0.75 + 0.25 * step(above_sea, SEA_LEVEL, SEA_LEVEL + 1.5)))[..., None].astype(np.float32)


def paint_shore(colours: np.ndarray, shore: Shore | None, above_sea: np.ndarray, east: np.ndarray, north: np.ndarray,
                beach: np.ndarray) -> None:
    """The rock, the sand and the water of the coast over the ground's own colours, in place. `beach` is 0..1 where the map
    has sand."""
    if shore is None:
        return
    ground = colours.astype(np.float32)
    inland = shore.inland.at(east, north)
    ragged = SHORE_SAND_M * (0.6 + 0.8 * value_noise(east, north, 24.0))
    strip = (1.0 - step(inland, ragged - 3.0, ragged + 3.0)) * (above_sea < SAND_TOP)
    spill = (1.0 - step(shore.rock_near.at(east, north), 0.6 * LAVA_SPILL_M, LAVA_SPILL_M)) * strip * (1.0 - beach)
    rocky = np.maximum(shore.rocky.at(east, north) * (inland <= LAVA_REACH_M + 10.0), spill)
    ground = mix(ground, sand_colour(east, north, above_sea), np.maximum(strip, beach * (inland < 4 * LAVA_REACH_M - 1.0)))
    ground = mix(ground, lava_colour(east, north, above_sea), rocky)
    water = above_sea < SEA_LEVEL + WASH_M
    if water.any():
        e, n = east[water], north[water]
        off = shore.offshore.at(e, n)
        sea = water_colour(shore, e, n)
        foam = (1.0 - step(off, 1.0, 7.0 + 6.0 * value_noise(e, n, 18.0))) * 0.55      # the last of a wave on the sand
        thin = 1.0 - step(above_sea[water], SEA_LEVEL - WASH_M, SEA_LEVEL + WASH_M)     # the sand shows through the last of it
        ground[water] = mix(ground[water], mix(sea, FOAM, foam), thin)
    colours[:] = np.clip(np.rint(ground), 0, 255).astype(np.uint8)

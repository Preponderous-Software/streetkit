"""Heights of everything standing on the ground, as the one-metre grid the build reads.

    page 0: height of the highest return above the ground, uint16 centimetres (0 where bare)
    page 1: share of the cell's returns that came from a pulse split by leaves, uint8 percent

The build measures each building's walls and roof and each tree's height from these grids (`Lidar`). The ground
under a roof has no returns of its own, so it is filled in from the surrounding ground cells. Where the grids come
from is an adapter's business (usgs_lidar); how they are stored is another's (ndsm_tiff).
"""

from __future__ import annotations

import numpy as np

from .area import Area
from .mesh import points_in_ring

CELL = 1.0
MARGIN = 4.0          # the DEM's margin, so both grids line up
FILE = "lidar-ndsm.tif"
CHUNK = 5000.0   # a city's grid is kept in squares this wide, like its elevation


def grid_bounds(area: Area) -> tuple[float, float, float, float]:
    w, s, e, n = area.bounds()
    return w - MARGIN, s - MARGIN, e + MARGIN, n + MARGIN


def fill_holes(values: np.ndarray, known: np.ndarray, rounds: int = 400) -> np.ndarray:
    """Spreads known cells into unknown ones, a ring at a time, averaging the known neighbours. For small gaps."""
    v, k = np.where(known, values, 0.0).astype(np.float64), known.copy()
    for _ in range(rounds):
        if k.all():
            break
        total, count = np.zeros_like(v), np.zeros_like(v)
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
            total += np.roll(np.roll(np.where(k, v, 0), dy, 0), dx, 1)
            count += np.roll(np.roll(k, dy, 0), dx, 1)
        grow = ~k & (count > 0)
        v[grow] = total[grow] / count[grow]
        k |= grow
    return v


def fill_gaps(values: np.ndarray, known: np.ndarray) -> np.ndarray:
    """Every unknown cell from the known cells around it, however wide the gap: the ground under a large roof. Halves
    the grid until every coarse cell is known, then fills each level from the one above it, so it costs a few passes
    over the grid whatever the gap."""
    if known.all() or not known.any():
        return np.where(known, values, 0.0).astype(np.float64)
    h, w = values.shape
    ph, pw = h + h % 2, w + w % 2
    v = np.zeros((ph, pw))
    k = np.zeros((ph, pw))
    v[:h, :w] = np.where(known, values, 0.0)
    k[:h, :w] = known
    total = v.reshape(ph // 2, 2, pw // 2, 2).sum(axis=(1, 3))
    count = k.reshape(ph // 2, 2, pw // 2, 2).sum(axis=(1, 3))
    coarse = fill_gaps(np.where(count > 0, total / np.maximum(count, 1), 0.0), count > 0)
    up = np.repeat(np.repeat(coarse, 2, axis=0), 2, axis=1)[:h, :w]
    return np.where(known, values, up)


def city_chunks(area: Area) -> dict:
    """The CHUNK squares that hold any of a city's tiles, each with the boxes of those tiles."""
    size = area.tile_size
    out: dict = {}
    for ix, iy in area.tiles():
        box = (ix * size, iy * size, (ix + 1) * size, (iy + 1) * size)
        for ce in range(int(np.floor(box[0] / CHUNK)), int(np.floor((box[2] - 1e-6) / CHUNK)) + 1):
            for cn in range(int(np.floor(box[1] / CHUNK)), int(np.floor((box[3] - 1e-6) / CHUNK)) + 1):
                out.setdefault((ce, cn), []).append(box)
    return out


def chunk_name(ce: int, cn: int) -> str:
    return f"lidar-{ce}-{cn}.tif"


class Chunk:
    """One grid, sampled at the nearest cell."""

    def __init__(self, height: np.ndarray, leafy: np.ndarray, cell: float, west: float, north: float):
        self.height, self.leafy = height, leafy
        self.cell, self.w, self.n = cell, west, north
        self.e = self.w + self.height.shape[1] * self.cell
        self.s = self.n - self.height.shape[0] * self.cell

    def index(self, east, north):
        col = np.clip(((np.asarray(east) - self.w) / self.cell).astype(int), 0, self.height.shape[1] - 1)
        row = np.clip(((self.n - np.asarray(north)) / self.cell).astype(int), 0, self.height.shape[0] - 1)
        return row, col

    def holds(self, east, north):
        east, north = np.asarray(east), np.asarray(north)
        return (east >= self.w) & (east < self.e) & (north > self.s) & (north <= self.n)


class Lidar:
    """The grids of an area: one for a small area, one a CHUNK square for a city. Heights are metres above
    the ground; a point no grid holds reads as bare ground with no leaves."""

    def __init__(self, *chunks: Chunk):
        self.chunks = list(chunks)
        first = self.chunks[0]
        self.cell = first.cell
        if len(self.chunks) == 1:   # the arrays themselves, for code that reads one grid whole
            self.height, self.leafy, self.w, self.n = first.height, first.leafy, first.w, first.n

    def index(self, east, north):
        return self.chunks[0].index(east, north)

    def sample(self, east, north):
        east, north = np.atleast_1d(np.asarray(east, np.float64)), np.atleast_1d(np.asarray(north, np.float64))
        h, lf = np.zeros(east.shape, np.float32), np.zeros(east.shape, np.float32)
        for c in self.chunks:
            inside = c.holds(east, north) if len(self.chunks) > 1 else np.ones(east.shape, bool)
            if inside.any():
                r, col = c.index(east[inside], north[inside])
                h[inside], lf[inside] = c.height[r, col], c.leafy[r, col]
        return h, lf

    def at(self, east, north):
        return self.sample(east, north)[0]

    def cells_in(self, ring: np.ndarray, inset: float = 0.0):
        """East, north, height and leafiness of every cell centre inside a ring, at least `inset` from its edge."""
        e0, n0 = ring.min(axis=0)
        e1, n1 = ring.max(axis=0)
        w = self.chunks[0].w
        top = self.chunks[0].n
        es = w + (np.arange(np.floor((e0 - w) / self.cell), np.ceil((e1 - w) / self.cell)) + 0.5) * self.cell
        ns = top - (np.arange(np.floor((top - n1) / self.cell), np.ceil((top - n0) / self.cell)) + 0.5) * self.cell
        ge, gn = np.meshgrid(es, ns)
        ge, gn = ge.ravel(), gn.ravel()
        inside = points_in_ring(ge, gn, ring)
        if inset > 0 and inside.any():
            inside &= edge_distance(ge, gn, ring) >= inset
        ge, gn = ge[inside], gn[inside]
        h, lf = self.sample(ge, gn)
        return ge, gn, h, lf


def edge_distance(px: np.ndarray, py: np.ndarray, ring: np.ndarray) -> np.ndarray:
    """Distance from each point to the nearest edge of a ring."""
    best = np.full(px.shape, np.inf)
    for a, b in zip(ring, np.roll(ring, -1, axis=0)):
        d = b - a
        length2 = float(d @ d) or 1e-12
        u = np.clip(((px - a[0]) * d[0] + (py - a[1]) * d[1]) / length2, 0, 1)
        best = np.minimum(best, np.hypot(px - (a[0] + u * d[0]), py - (a[1] + u * d[1])))
    return best

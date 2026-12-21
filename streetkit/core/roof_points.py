"""The lidar points that stand over building footprints, kept so roofs can be fitted to the points themselves.

The one-metre height grid (lidar.py) loses what plane fitting needs: several returns a metre, at their own heights.
A project that asks for `"roofs": "planes"` in area.json keeps these points as well, in `FILE` beside the grid. Only
last returns that are neither ground nor noise, within a metre of a building footprint and at least `MIN_HEIGHT`
above the ground, are kept, so the file is smaller than the points of a survey, though not small (24 MB for Old Town's four square kilometres).
Heights are above the ground, measured as the grid's are (the ground under a roof is filled in from the cells
around it), so a roof from the points and a roof from the grid share one scale.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np

from .lidar import CELL, fill_gaps
from .mesh import clean_ring, points_in_ring
from .osm_model import OsmData
from .reconstruct.fit import MIN_HEIGHT

FILE = "lidar-roofs.bin"
REACH_CELLS = 1      # cells beyond a footprint whose points are kept: eaves overhang the wall


@dataclass(frozen=True)
class Returns:
    """Some lidar returns in the area's projection. `ground` marks class 2; the rest are neither ground nor noise,
    and every one is a pulse's last return."""
    east: np.ndarray
    north: np.ndarray
    z: np.ndarray
    ground: np.ndarray


@dataclass(frozen=True)
class RoofPoints:
    """Points as (east, north, height above ground), sorted by east so a footprint's strip is found by bisection."""
    east: np.ndarray
    north: np.ndarray
    height: np.ndarray

    @staticmethod
    def of(east, north, height) -> "RoofPoints":
        order = np.argsort(east, kind="stable")
        return RoofPoints(np.asarray(east, np.float64)[order], np.asarray(north, np.float64)[order],
                          np.asarray(height, np.float64)[order])

    def __len__(self) -> int:
        return len(self.east)

    def near(self, ring: np.ndarray, margin: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """East, north and height of the points within the ring's bounding box, grown by `margin`."""
        (w, s), (e, n) = ring.min(axis=0) - margin, ring.max(axis=0) + margin
        lo, hi = np.searchsorted(self.east, [w, e])
        keep = (self.north[lo:hi] >= s) & (self.north[lo:hi] <= n)
        return self.east[lo:hi][keep], self.north[lo:hi][keep], self.height[lo:hi][keep]


def building_rings(osm: OsmData) -> list[np.ndarray]:
    """Every building and building part outline of a map."""
    return [clean_ring(ring) for f in osm.areas if "building" in f.tags or "building:part" in f.tags for ring in f.rings]


def footprint_bounds(rings: list[np.ndarray]) -> tuple[float, float, float, float]:
    """West, south, east, north of the footprints, whole metres, with room for the cells around them."""
    low = np.min([ring.min(axis=0) for ring in rings], axis=0)
    high = np.max([ring.max(axis=0) for ring in rings], axis=0)
    reach = (REACH_CELLS + 1) * CELL
    return (float(np.floor(low[0] - reach)), float(np.floor(low[1] - reach)),
            float(np.ceil(high[0] + reach)), float(np.ceil(high[1] + reach)))


def footprint_cells(rings: list[np.ndarray], bounds: tuple[float, float, float, float]) -> np.ndarray:
    """A (rows, columns) mask of the grid cells over `bounds` that lie within REACH_CELLS of a footprint. Row 0 is
    the northern row, as in the height grid."""
    w, s, e, n = bounds
    nx, ny = int(round((e - w) / CELL)), int(round((n - s) / CELL))
    mask = np.zeros((ny, nx), bool)
    for ring in rings:
        (x0, y0), (x1, y1) = ring.min(axis=0), ring.max(axis=0)
        col0, col1 = max(int((x0 - w) // CELL), 0), min(int((x1 - w) // CELL) + 1, nx)
        row0, row1 = max(int((n - y1) // CELL), 0), min(int((n - y0) // CELL) + 1, ny)
        if col0 >= col1 or row0 >= row1:
            continue
        cols, rows = np.meshgrid(np.arange(col0, col1), np.arange(row0, row1))
        inside = points_in_ring(w + (cols + 0.5) * CELL, n - (rows + 0.5) * CELL, ring)
        mask[row0:row1, col0:col1] |= inside
    padded = np.pad(mask, REACH_CELLS)
    near = np.zeros_like(mask)
    size = 2 * REACH_CELLS + 1
    for dy in range(size):
        for dx in range(size):
            near |= padded[dy:dy + ny, dx:dx + nx]
    return near


def collect(batches: Iterable[Returns], rings: list[np.ndarray], bounds: tuple[float, float, float, float]) -> RoofPoints:
    """The roof points over `rings` from every batch of returns inside `bounds`."""
    w, s, e, n = bounds
    nx, ny = int(round((e - w) / CELL)), int(round((n - s) / CELL))
    wanted = footprint_cells(rings, bounds)
    ground_sum, ground_count = np.zeros(nx * ny), np.zeros(nx * ny, np.int32)
    kept = []
    for batch in batches:
        inside = (batch.east >= w) & (batch.east < e) & (batch.north >= s) & (batch.north < n)
        cell = ((n - batch.north[inside]) / CELL).astype(np.int64) * nx + ((batch.east[inside] - w) / CELL).astype(np.int64)
        z, ground = batch.z[inside], batch.ground[inside]
        np.add.at(ground_sum, cell[ground], z[ground])
        np.add.at(ground_count, cell[ground], 1)
        over = ~ground & wanted.ravel()[cell]
        kept.append((batch.east[inside][over], batch.north[inside][over], z[over], cell[over]))
    known = (ground_count > 0).reshape(ny, nx)
    surface = fill_gaps((ground_sum / np.maximum(ground_count, 1)).reshape(ny, nx), known).ravel()
    if not kept:
        return RoofPoints.of([], [], [])
    east, north, z, cell = (np.concatenate(part) for part in zip(*kept))
    height = z - surface[cell]
    tall = height >= MIN_HEIGHT
    return RoofPoints.of(east[tall], north[tall], height[tall])

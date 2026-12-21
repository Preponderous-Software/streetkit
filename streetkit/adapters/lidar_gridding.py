"""Airborne lidar points as the one-metre height grid of core/lidar.py. Every point-cloud adapter shares this: what
differs between surveys is the CRS of their points and which classes mean noise, and the adapter says both."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..core.lidar import CELL, fill_gaps, fill_holes

GROUND = 2             # the ASPRS code for ground; USGS and AHN both use it
POINTS_AT_A_TIME = 2_000_000


class HeightGrid:
    """Accumulates points, already in the grid's CRS, into cells over `bounds` (west, south, east, north)."""

    def __init__(self, bounds: tuple[float, float, float, float], noise: tuple[int, ...]):
        self.bounds, self.noise = bounds, noise
        w, s, e, n = bounds
        self.nx, self.ny = int(round((e - w) / CELL)), int(round((n - s) / CELL))
        cells = self.nx * self.ny
        self.top = np.full(cells, -np.inf, np.float32)
        self.ground_sum, self.ground_count = np.zeros(cells), np.zeros(cells, np.int32)
        self.returns, self.split = np.zeros(cells, np.int32), np.zeros(cells, np.int32)

    def add(self, x, y, z, classes, number_of_returns) -> None:
        w, s, e, n = self.bounds
        keep = (x >= w) & (x < e) & (y >= s) & (y < n) & ~np.isin(classes, self.noise)
        if not keep.any():
            return
        i = ((n - y[keep]) / CELL).astype(np.int64) * self.nx + ((x[keep] - w) / CELL).astype(np.int64)
        z, c = np.asarray(z, np.float64)[keep], classes[keep]
        np.maximum.at(self.top, i, z.astype(np.float32))
        np.add.at(self.returns, i, 1)
        np.add.at(self.split, i, (np.asarray(number_of_returns)[keep] > 1).astype(np.int32))
        g = c == GROUND
        np.add.at(self.ground_sum, i[g], z[g])
        np.add.at(self.ground_count, i[g], 1)

    def result(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(height above ground in metres, share of returns from split pulses, cells with any return)."""
        shape = (self.ny, self.nx)
        ground = fill_gaps((self.ground_sum / np.maximum(self.ground_count, 1)).reshape(shape),
                           (self.ground_count > 0).reshape(shape))
        seen = (self.returns > 0).reshape(shape)
        surface = fill_holes(self.top.reshape(shape), seen, rounds=3)   # a missed metre here and there, not a gap
        height = np.clip(surface - ground, 0, None)
        height[~seen & ~np.isfinite(surface)] = 0
        leafy = np.where(seen, self.split.reshape(shape) / np.maximum(self.returns.reshape(shape), 1), 0)
        return height, leafy, seen


def grid_files(files: list[Path], bounds: tuple[float, float, float, float], epsg: int, source_epsg: int,
               noise: tuple[int, ...]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Grids LAS or LAZ files whose points are in `source_epsg` onto `bounds` in `epsg`. Needs the `lidar` group
    (laspy). Files are read a couple of million points at a time, so a large survey tile needs little memory."""
    import laspy
    from pyproj import Transformer

    to_grid = Transformer.from_crs(source_epsg, epsg, always_xy=True)
    grid = HeightGrid(bounds, noise)
    for path in files:
        with laspy.open(path) as reader:
            for points in reader.chunk_iterator(POINTS_AT_A_TIME):
                x, y = to_grid.transform(np.asarray(points.x), np.asarray(points.y))
                grid.add(x, y, points.z, np.asarray(points.classification), points.number_of_returns)
    return grid.result()

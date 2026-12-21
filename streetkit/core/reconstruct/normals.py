"""Surface normals of a point cloud from principal components of the points around each raster cell."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .grid import Grid

MIN_POINTS = 8          # points in a cell's 3x3 neighbourhood below which no normal is estimated
FLAT_ENOUGH = 0.10      # metres of rms scatter along the normal above which a neighbourhood is not one plane


@dataclass(frozen=True)
class CellNormals:
    """Per cell: unit normal pointing up (NaN where the points are too few or not on one plane) and the centroid
    of the neighbourhood's points."""
    normal: np.ndarray      # (rows, cols, 3)
    centroid: np.ndarray    # (rows, cols, 3)

    def planar(self) -> np.ndarray:
        return ~np.isnan(self.normal[..., 0])


def _box_sum(a: np.ndarray) -> np.ndarray:
    """Sum over each cell's 3x3 neighbourhood (zero beyond the edge)."""
    pad = np.pad(a, [(1, 1), (1, 1)] + [(0, 0)] * (a.ndim - 2))
    rows, cols = a.shape[:2]
    return sum(pad[dr:dr + rows, dc:dc + cols] for dr in range(3) for dc in range(3))


def cell_normals(grid: Grid, east: np.ndarray, north: np.ndarray, height: np.ndarray) -> CellNormals:
    row, col = grid.locate(east, north)
    centred = np.column_stack([east - grid.west, north - grid.south, height])
    count = np.zeros((grid.rows, grid.cols))
    first = np.zeros((grid.rows, grid.cols, 3))
    second = np.zeros((grid.rows, grid.cols, 3, 3))
    np.add.at(count, (row, col), 1)
    np.add.at(first, (row, col), centred)
    np.add.at(second, (row, col), centred[:, :, None] * centred[:, None, :])
    count, first, second = _box_sum(count), _box_sum(first), _box_sum(second)
    ok = count >= MIN_POINTS
    n = np.maximum(count, 1)[..., None]
    mean = first / n
    cov = second / n[..., None] - mean[..., :, None] * mean[..., None, :]
    cov[~ok] = np.eye(3)
    values, vectors = np.linalg.eigh(cov)
    normal = vectors[..., :, 0]
    normal = normal * np.where(normal[..., 2:3] < 0, -1.0, 1.0)
    ok &= np.sqrt(np.maximum(values[..., 0], 0)) < FLAT_ENOUGH
    normal[~ok] = np.nan
    return CellNormals(normal, mean + np.array([grid.west, grid.south, 0.0]))

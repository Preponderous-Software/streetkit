"""A raster over a footprint's bounding box. Row 0 is the southern edge, so rows count north like the map."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Grid:
    west: float
    south: float
    cell: float
    rows: int
    cols: int

    @staticmethod
    def over(ring: np.ndarray, cell: float, pad: float = 0.0) -> "Grid":
        lo, hi = ring.min(axis=0) - pad, ring.max(axis=0) + pad
        cols, rows = (int(np.ceil(v / cell)) + 1 for v in hi - lo)
        return Grid(float(lo[0]), float(lo[1]), cell, rows, cols)

    def locate(self, east: np.ndarray, north: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Row and column of the cell holding each point, clipped to the grid."""
        row = np.clip(((north - self.south) / self.cell).astype(np.int64), 0, self.rows - 1)
        col = np.clip(((east - self.west) / self.cell).astype(np.int64), 0, self.cols - 1)
        return row, col

    def centres(self) -> tuple[np.ndarray, np.ndarray]:
        """East and north of every cell centre, each shaped (rows, cols)."""
        e = self.west + (np.arange(self.cols) + 0.5) * self.cell
        n = self.south + (np.arange(self.rows) + 0.5) * self.cell
        return np.meshgrid(e, n)

    def corner(self, row: np.ndarray, col: np.ndarray) -> np.ndarray:
        """East, north of grid corners (corner (r, c) is the south-west corner of cell (r, c))."""
        return np.column_stack([self.west + np.asarray(col) * self.cell, self.south + np.asarray(row) * self.cell])

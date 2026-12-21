"""A block grid: palette indices in the order y (up), z (south), x (east), one block a metre."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class VoxelGrid:
    blocks: np.ndarray        # (height, length, width) uint8 indices into palette; 0 is air
    palette: tuple[str, ...]
    x0: int                   # world block of the grid's north-west-bottom corner
    y0: int
    z0: int

    @property
    def shape(self) -> tuple[int, int, int]:
        return self.blocks.shape

    def solid_count(self) -> int:
        return int(np.count_nonzero(self.blocks))


def merge(grids: list[VoxelGrid]) -> VoxelGrid:
    """One grid covering all of them. Where grids overlap, the later one's solid blocks win."""
    palette = grids[0].palette
    x0, y0, z0 = (min(getattr(g, a) for g in grids) for a in ("x0", "y0", "z0"))
    x1 = max(g.x0 + g.shape[2] for g in grids)
    y1 = max(g.y0 + g.shape[0] for g in grids)
    z1 = max(g.z0 + g.shape[1] for g in grids)
    blocks = np.zeros((y1 - y0, z1 - z0, x1 - x0), np.uint8)
    for g in grids:
        height, length, width = g.shape
        view = blocks[g.y0 - y0:g.y0 - y0 + height, g.z0 - z0:g.z0 - z0 + length, g.x0 - x0:g.x0 - x0 + width]
        np.copyto(view, g.blocks, where=g.blocks != 0)
    return VoxelGrid(blocks, palette, x0, y0, z0)

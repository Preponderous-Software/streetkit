"""Ground columns of a tile: a surface block chosen by the ground paint, topsoil under it, stone below that."""

from __future__ import annotations

import numpy as np

from .block_palette import BlockPalette, nearest_block
from .tile_reader import TileData


def block_centre_heights(tile: TileData, blocks: int) -> np.ndarray:
    """The ground height at the centre of each one-metre block, bilinear between the grid's samples."""
    samples = tile.samples
    u = (np.arange(blocks) + 0.5) / tile.cell
    i0 = np.minimum(u.astype(int), samples - 2)
    frac = u - i0
    grid = tile.heights[1:-1, 1:-1].astype(np.float64)
    rows = grid[i0] * (1 - frac)[:, None] + grid[i0 + 1] * frac[:, None]
    return rows[:, i0] * (1 - frac)[None, :] + rows[:, i0 + 1] * frac[None, :]


def surface_blocks(tile: TileData, blocks: int, palette: BlockPalette) -> np.ndarray:
    """The surface block name of each one-metre block, from the nearest ground paint sample."""
    nearest = np.minimum(np.round((np.arange(blocks) + 0.5) / tile.cell).astype(int), tile.samples - 1)
    paint = tile.colours[nearest][:, nearest]
    colours, inverse = np.unique(paint.reshape(-1, 3), axis=0, return_inverse=True)
    names = np.array(nearest_block(palette.ground, colours), dtype=object)
    return names[inverse.reshape(blocks, blocks)]


def fill_columns(blocks: np.ndarray, y0: int, surface_y: np.ndarray, surface_ids: np.ndarray, topsoil_ids: np.ndarray,
                 deep_id: int, topsoil_depth: int, fill_depth: int) -> None:
    """Writes the ground into `blocks` (y, z, x) whose bottom layer is y0. `surface_y` is each column's top layer."""
    depth = surface_y[None] - (y0 + np.arange(blocks.shape[0]))[:, None, None]
    blocks[depth == 0] = np.broadcast_to(surface_ids, blocks.shape)[depth == 0]
    topsoil = (depth >= 1) & (depth <= topsoil_depth)
    blocks[topsoil] = np.broadcast_to(topsoil_ids, blocks.shape)[topsoil]
    blocks[(depth > topsoil_depth) & (depth <= fill_depth)] = deep_id

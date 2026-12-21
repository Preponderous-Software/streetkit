"""Trees as blocks: a log for the trunk and an ellipsoid of leaves for the crown."""

from __future__ import annotations

import numpy as np

from .block_palette import BlockPalette, nearest_block
from .tile_to_glb import CROWN_BASE_SHARE, SRGB_GAMMA, TRUNK_SHARE

TRUNK_TO_CROWN_CENTRE = 0.7   # the trunk runs up to this share of the height, so the crown has a stem to sit on


def place_trees(blocks: np.ndarray, y0: int, ground_layer: np.ndarray, trees: np.ndarray, palette: BlockPalette,
                ids: dict[str, int]) -> None:
    """Leaves go only into air, so a tree never eats a wall; trunks stand on the ground column below them."""
    size = ground_layer.shape[0]
    srgb = (np.clip(trees[:, 5:8], 0, 1) ** (1 / SRGB_GAMMA) * 255).astype(np.uint8)
    leaf_blocks = nearest_block(palette.leaves, srgb)
    for (x, _, z, height, crown, *_), leaf in zip(trees, leaf_blocks):
        column_x, column_z = int(np.clip(np.floor(x), 0, size - 1)), int(np.clip(np.floor(z), 0, size - 1))
        base = int(ground_layer[column_z, column_x]) + 1 - y0
        _place_trunk(blocks, base, column_x, column_z, height, ids[palette.log])
        _place_crown(blocks, base, x, z, height, crown, ids[leaf])


def _place_trunk(blocks, base: int, x: int, z: int, height: float, log_id: int) -> None:
    top = base + max(int(height * TRUNK_TO_CROWN_CENTRE), 1)
    column = blocks[max(base, 0):top, z, x]
    column[column == 0] = log_id


def _place_crown(blocks, base: int, x: float, z: float, height: float, radius: float, leaf_id: int) -> None:
    bottom, top = height * CROWN_BASE_SHARE, height
    centre_y, half = base + (bottom + top) / 2, (top - bottom) / 2
    if half < 0.5 or radius < 0.5:
        return
    ys = np.arange(max(int(np.floor(centre_y - half)), 0), min(int(np.ceil(centre_y + half)) + 1, blocks.shape[0]))
    zs = np.arange(max(int(np.floor(z - radius)), 0), min(int(np.ceil(z + radius)) + 1, blocks.shape[1]))
    xs = np.arange(max(int(np.floor(x - radius)), 0), min(int(np.ceil(x + radius)) + 1, blocks.shape[2]))
    if not (len(ys) and len(zs) and len(xs)):
        return
    gy, gz, gx = np.meshgrid(ys + 0.5, zs + 0.5, xs + 0.5, indexing="ij")
    inside = ((gx - x) / radius) ** 2 + ((gz - z) / radius) ** 2 + ((gy - centre_y) / half) ** 2 <= 1.0
    region = blocks[ys[0]:ys[-1] + 1, zs[0]:zs[-1] + 1, xs[0]:xs[-1] + 1]
    region[inside & (region == 0)] = leaf_id

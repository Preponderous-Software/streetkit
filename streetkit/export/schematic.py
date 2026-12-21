"""Sponge Schematic v3 (.schem): gzip NBT that WorldEdit, FAWE and most block-game tools import."""

from __future__ import annotations

import gzip
from pathlib import Path

import numpy as np

from .nbt import ByteArray, Int, IntArray, Short, encode_root
from .voxel_grid import VoxelGrid

DATA_VERSION = 3953      # Minecraft 1.21; newer versions upgrade the blocks on load
MAX_PALETTE = 127        # block indices are written as one-byte varints
MAX_SIDE = 32767         # width, height and length are signed shorts


class SchematicWriter:
    extension = ".schem"

    def write(self, grid: VoxelGrid, path: Path, attribution: str) -> None:
        raw = encode_root("", {"Schematic": schematic_fields(grid, attribution)})
        with open(path, "wb") as handle, gzip.GzipFile(fileobj=handle, mode="wb", mtime=0) as zipped:
            zipped.write(raw)


def schematic_fields(grid: VoxelGrid, attribution: str) -> dict:
    height, length, width = grid.shape
    if max(height, length, width) > MAX_SIDE:
        raise ValueError(f"{width}x{height}x{length} blocks do not fit a schematic; write tiles, not a merged region")
    used = np.unique(grid.blocks)
    if len(used) > MAX_PALETTE:
        raise ValueError("too many block types for a one-byte palette")
    remap = np.zeros(256, np.uint8)
    remap[used] = np.arange(len(used), dtype=np.uint8)
    # Sponge orders blocks x fastest, then z, then y, which is this grid's C order.
    data = remap[grid.blocks].tobytes()
    return {
        "Version": Int(3),
        "DataVersion": Int(DATA_VERSION),
        "Width": Short(width), "Height": Short(height), "Length": Short(length),
        "Offset": IntArray((grid.x0, grid.y0, grid.z0)),
        "Metadata": {"Name": "streetkit", "Author": "streetkit", "Attribution": attribution},
        "Blocks": {"Palette": {grid.palette[i]: Int(n) for n, i in enumerate(used)}, "Data": ByteArray(data)},
    }

"""A plain numpy archive for engines without a schematic reader.

Arrays: `blocks` uint8 (height, length, width), indexed [y, z, x], y up, z south, x east; `palette` the block names,
indexed by the values in `blocks` (0 is air); `origin` int32 (x, y, z), the world block of blocks[0, 0, 0];
`attribution` the data terms that must travel with the world."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .voxel_grid import VoxelGrid


class NpzWriter:
    extension = ".npz"

    def write(self, grid: VoxelGrid, path: Path, attribution: str) -> None:
        np.savez_compressed(path, blocks=grid.blocks, palette=np.array(grid.palette),
                            origin=np.array([grid.x0, grid.y0, grid.z0], np.int32), attribution=np.array(attribution))

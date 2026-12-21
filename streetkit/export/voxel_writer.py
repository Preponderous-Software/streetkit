"""The port every voxel file format implements."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from .voxel_grid import VoxelGrid


class VoxelWriter(Protocol):
    extension: str

    def write(self, grid: VoxelGrid, path: Path, attribution: str) -> None:
        """Writes the grid to `path`, carrying `attribution` inside the file."""

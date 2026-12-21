"""Voxelises a built tile set and writes it as schematics or numpy archives."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from .block_palette import VANILLA, BlockPalette
from .npz_world import NpzWriter
from .schematic import SchematicWriter
from .tile_reader import read_tile, read_tile_set
from .voxel_grid import VoxelGrid, merge
from .voxel_writer import VoxelWriter
from .voxels import VoxelConfig, voxelise_tile

WRITERS: dict[str, VoxelWriter] = {"schem": SchematicWriter(), "npz": NpzWriter()}

ATTRIBUTION = ("Contains map data from OpenStreetMap, (c) OpenStreetMap contributors, available under the Open Database "
               "License 1.0 (https://www.openstreetmap.org/copyright). A world made from it must carry this notice.")


@dataclass
class VoxelReport:
    files: list[Path]
    tiles: int
    solid_blocks: int
    size: tuple[int, int, int]      # width (x), height (y), length (z) of the whole area, in blocks
    min_y: int                      # the lowest and highest block layers used
    max_y: int
    bytes_written: int


def export_voxels(tiles_dir: Path, out_dir: Path, format_name: str, keys: list[tuple[int, int]] | None = None,
                  merged: bool = False, config: VoxelConfig = VoxelConfig(), palette: BlockPalette = VANILLA) -> VoxelReport:
    manifest, paths = read_tile_set(tiles_dir)
    wanted = keys if keys is not None else manifest.keys
    missing = [key for key in wanted if key not in manifest.keys]
    if missing:
        raise ValueError(f"tiles not in the set: {missing}")
    by_key = dict(zip(manifest.keys, paths))
    grids = {key: voxelise_tile(read_tile(by_key[key]), palette, config) for key in wanted}
    placed = place_in_world(grids, int(round(manifest.tile_size)), config)
    writer = WRITERS[format_name]
    out_dir.mkdir(parents=True, exist_ok=True)
    outputs = {"region": merge(list(placed.values()))} if merged else {f"{ix}_{iy}": g for (ix, iy), g in placed.items()}
    files = []
    for name, grid in outputs.items():
        files.append(out_dir / (name + writer.extension))
        writer.write(grid, files[-1], ATTRIBUTION)
    whole = merge(list(placed.values())) if not merged else outputs["region"]
    height, length, width = whole.shape
    return VoxelReport(files, len(placed), sum(g.solid_count() for g in placed.values()), (width, height, length),
                       whole.y0, whole.y0 + height - 1, sum(f.stat().st_size for f in files))


def place_in_world(grids: dict[tuple[int, int], VoxelGrid], tile_size: int, config: VoxelConfig) -> dict[tuple[int, int], VoxelGrid]:
    """Gives every grid the same height range, shifted so the area's lowest ground block sits at config.base_y, and a
    horizontal position: x grows east from the set's west edge, z grows south from its north edge."""
    low = min(g.y0 for g in grids.values())
    high = max(g.y0 + g.shape[0] for g in grids.values())
    shift = config.base_y - (low + config.fill_depth - 1)
    if low + shift < config.min_y or high - 1 + shift > config.max_y:
        raise ValueError(f"the area spans {high - low} layers, which cannot fit blocks {config.min_y}..{config.max_y} with "
                         f"its lowest ground at {config.base_y}: it would use {low + shift}..{high - 1 + shift}")
    west = min(ix for ix, _ in grids)
    north = max(iy for _, iy in grids)
    placed = {}
    for (ix, iy), grid in grids.items():
        blocks = np.pad(grid.blocks, ((grid.y0 - low, high - grid.y0 - grid.shape[0]), (0, 0), (0, 0)))
        placed[(ix, iy)] = replace(grid, blocks=blocks, x0=(ix - west) * tile_size, y0=low + shift,
                                   z0=(north - iy) * tile_size)
    return placed

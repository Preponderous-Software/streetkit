"""Voxelises one built tile at one block a metre. y is measured in layers above the tile set's datum; the caller
shifts the grid into the game's height range (see voxel_export.py)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .block_palette import VANILLA, BlockPalette, nearest_block
from .tile_reader import TileData, TileMeshData
from .voxel_grid import VoxelGrid
from .voxel_meshes import (ROOF_MIN_NORMAL_Y, covered_columns, interior_ranges, paint_top_down, surface_samples,
                           triangle_colours, triangle_normals, triangles_of)
from .voxel_terrain import block_centre_heights, fill_columns, surface_blocks
from .voxel_trees import place_trees

GLASS_RGB = (78, 92, 106)   # the colour streetkit's building generator gives windows (core/buildings.py)


@dataclass(frozen=True)
class VoxelConfig:
    fill_depth: int = 8       # layers of ground kept below each surface block, surface included
    topsoil_depth: int = 3    # of those, the layers right under the surface that are dirt rather than stone
    base_y: int = 64          # world height of the area's lowest ground block
    min_y: int = -64          # the game's lowest and highest block layers (a vanilla overworld)
    max_y: int = 319


def voxelise_tile(tile: TileData, palette: BlockPalette = VANILLA, config: VoxelConfig = VoxelConfig()) -> VoxelGrid:
    size = int(round(tile.size))
    ids = palette.ids()
    surface_y = np.floor(block_centre_heights(tile, size)).astype(int)
    surface = surface_blocks(tile, size, palette)
    meshes = {m.kind: triangles_of(m) for m in tile.meshes}
    for kind, block in (("paths", palette.path), ("roads", palette.road)):
        if kind in meshes:
            surface[paint_top_down(meshes[kind], size)] = block
    top = _top_layer(surface_y, meshes.get("buildings"), tile.trees)
    y0 = int(surface_y.min()) - config.fill_depth + 1
    blocks = np.zeros((top - y0, size, size), np.uint8)
    topsoil = np.vectorize(lambda name: palette.topsoil.get(name, palette.default_topsoil), otypes=[object])(surface)
    lookup = np.vectorize(ids.__getitem__, otypes=[np.uint8])
    fill_columns(blocks, y0, surface_y, lookup(surface), lookup(topsoil), ids[palette.deep],
                 config.topsoil_depth, config.fill_depth - 1)
    for mesh in tile.meshes:
        if mesh.kind == "buildings":
            _place_buildings(blocks, y0, surface_y, mesh, palette, ids)
    if len(tile.trees):
        place_trees(blocks, y0, surface_y, tile.trees, palette, ids)
    return VoxelGrid(blocks, palette.names(), 0, y0, 0)


def _place_buildings(blocks: np.ndarray, y0: int, surface_y: np.ndarray, mesh: TileMeshData, palette: BlockPalette,
                     ids: dict[str, int]) -> None:
    size = blocks.shape[1]
    corners = triangles_of(mesh)
    x, z, first, end = interior_ranges(covered_columns(corners, size), surface_y)
    for xi, zi, a, b in zip(x, z, first, end):
        blocks[max(a - y0, 0):max(b - y0, 0), zi, xi] = ids[palette.interior]
    points, owner = surface_samples(corners)
    colours = triangle_colours(mesh)
    glass = (colours == GLASS_RGB).all(axis=1)
    is_roof = triangle_normals(corners)[:, 1] >= ROOF_MIN_NORMAL_Y
    block_ids = np.array([ids[name] for name in _triangle_blocks(colours, is_roof, palette)], np.uint8)
    block_ids[glass] = ids[palette.glass]
    cells = np.floor(points).astype(int)
    cells[:, 1] -= y0
    inside = ((cells >= 0).all(axis=1) & (cells[:, 0] < size) & (cells[:, 2] < size) & (cells[:, 1] < blocks.shape[0]))
    order = np.argsort(glass[owner[inside]], kind="stable")   # panes last, so a wall never paints over its windows
    cells, owner = cells[inside][order], owner[inside][order]
    blocks[cells[:, 1], cells[:, 2], cells[:, 0]] = block_ids[owner]


def _top_layer(surface_y: np.ndarray, buildings: np.ndarray | None, trees: np.ndarray) -> int:
    """One above the highest layer anything occupies."""
    tops = [int(surface_y.max())]
    if buildings is not None:
        tops.append(int(np.floor(buildings[..., 1].max())))
    if len(trees):
        tops.append(int(np.ceil((trees[:, 1] + trees[:, 3]).max())))
    return max(tops) + 1


def _triangle_blocks(colours: np.ndarray, is_roof: np.ndarray, palette: BlockPalette) -> list[str]:
    walls = nearest_block(palette.walls, colours)
    roofs = nearest_block(palette.roofs, colours)
    return [roof if up else wall for wall, roof, up in zip(walls, roofs, is_roof)]

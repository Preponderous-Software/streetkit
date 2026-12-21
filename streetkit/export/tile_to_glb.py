"""Turns one tile into a .glb. The tile-local frame is kept as is: x east, y up, z south, metres, origin at the
tile's north-west corner at the datum. That is already a right-handed, Y-up glTF frame, so no axes are swapped."""

from __future__ import annotations

import numpy as np

from .glb import GlbBuilder
from .tile_reader import TileData

SRGB_GAMMA = 2.2          # the viewer decodes colours with the same power, so the export matches it
TRUNK_SIDES = 4
CROWN_SIDES = 6
TRUNK_COLOUR = (0.12, 0.07, 0.04)
TRUNK_SHARE = 0.35        # of a tree's height
CROWN_BASE_SHARE = 0.25   # where the crown starts, as a share of the height
TRUNK_RADIUS = 0.06       # in crown radii; a trunk is a thin post


def tile_to_glb(tile: TileData) -> bytes:
    glb = GlbBuilder()
    glb.add_mesh("terrain", *terrain_mesh(tile), extras={"kind": "terrain"})
    for mesh in tile.meshes:
        glb.add_mesh(mesh.kind, mesh.positions, mesh.normals, linear(mesh.colours), mesh.indices, {"kind": mesh.kind})
    if len(tile.trees):
        glb.add_mesh("trees", *tree_mesh(tile.trees), extras={"kind": "trees", "count": len(tile.trees)})
    return glb.build()


def linear(srgb: np.ndarray) -> np.ndarray:
    return (srgb.astype(np.float32) / 255.0) ** SRGB_GAMMA


def terrain_mesh(tile: TileData):
    """The height grid as two triangles per cell, counter-clockwise seen from above, with normals taken across the
    border row so neighbouring tiles shade without a seam."""
    n, cell = tile.samples, tile.cell
    heights = tile.heights
    cols, rows = np.meshgrid(np.arange(n, dtype=np.float32) * cell, np.arange(n, dtype=np.float32) * cell)
    positions = np.stack([cols, heights[1:-1, 1:-1], rows], axis=-1).reshape(-1, 3)
    dx = (heights[1:-1, 2:] - heights[1:-1, :-2]) / (2 * cell)
    dz = (heights[2:, 1:-1] - heights[:-2, 1:-1]) / (2 * cell)
    normals = np.stack([-dx, np.ones_like(dx), -dz], axis=-1)
    normals = (normals / np.linalg.norm(normals, axis=-1, keepdims=True)).reshape(-1, 3)
    return positions, normals, linear(tile.colours.reshape(-1, 3)), _grid_indices(n)


def _grid_indices(n: int) -> np.ndarray:
    ids = np.arange(n * n, dtype=np.uint32).reshape(n, n)
    nw, ne, sw, se = ids[:-1, :-1], ids[:-1, 1:], ids[1:, :-1], ids[1:, 1:]
    return np.stack([nw, sw, ne, ne, sw, se], axis=-1).reshape(-1)


def tree_mesh(trees: np.ndarray):
    """One merged mesh: a four-sided trunk and a six-sided double cone for the crown of every tree."""
    template_positions, template_normals, is_crown, template_indices = _tree_template()
    x, y, z, height, crown, r, g, b = (trees[:, i, None] for i in range(8))
    scale = np.concatenate([crown, height, crown], axis=-1)[:, None, :]
    positions = template_positions[None] * scale + np.concatenate([x, y, z], axis=-1)[:, None, :]
    crown_colour = np.concatenate([r, g, b], axis=-1)[:, None, :]
    trunk_colour = np.asarray(TRUNK_COLOUR, np.float32)[None, None, :]
    colours = np.where(is_crown[None, :, None], crown_colour, trunk_colour)
    normals = np.broadcast_to(template_normals[None], positions.shape)
    offsets = (np.arange(len(trees), dtype=np.uint32) * len(template_positions))[:, None]
    indices = template_indices[None] + offsets
    return (positions.reshape(-1, 3), normals.reshape(-1, 3), np.broadcast_to(colours, positions.shape).reshape(-1, 3),
            indices.reshape(-1))


def _tree_template():
    """A unit tree: x and z in crown radii, y in tree heights. Returns positions, normals, is-crown flags, indices."""
    ring = lambda sides, radius, y: [(radius * np.cos(a), y, radius * np.sin(a))
                                     for a in np.linspace(0, 2 * np.pi, sides, endpoint=False)]
    trunk = ring(TRUNK_SIDES, TRUNK_RADIUS, 0.0) + ring(TRUNK_SIDES, TRUNK_RADIUS, TRUNK_SHARE)
    trunk_indices = [i for s in range(TRUNK_SIDES) for i in _trunk_side(s, (s + 1) % TRUNK_SIDES)]
    middle = CROWN_BASE_SHARE + (1 - CROWN_BASE_SHARE) * 0.4
    crown = ring(CROWN_SIDES, 1.0, middle) + [(0.0, 1.0, 0.0), (0.0, CROWN_BASE_SHARE, 0.0)]
    first = len(trunk)
    top, bottom = first + CROWN_SIDES, first + CROWN_SIDES + 1
    crown_indices = []
    for s in range(CROWN_SIDES):
        a, b = first + s, first + (s + 1) % CROWN_SIDES
        crown_indices += [b, a, top, a, b, bottom]
    positions = np.array(trunk + crown, np.float32)
    outward = positions.copy()
    outward[len(trunk):, 1] -= middle
    outward[:len(trunk), 1] = 0.0
    normals = outward / np.maximum(np.linalg.norm(outward, axis=1, keepdims=True), 1e-6)
    return (positions, normals.astype(np.float32), np.arange(len(positions)) >= first,
            np.array(trunk_indices + crown_indices, np.uint32))


def _trunk_side(s: int, t: int) -> list[int]:
    """Two outward-facing triangles; the ring runs from +x towards +z, and the top ring follows the bottom one."""
    return [s, TRUNK_SIDES + s, t, t, TRUNK_SIDES + s, TRUNK_SIDES + t]

"""Rasterises a tile's meshes into blocks: roads and paths paint the ground, buildings become solids."""

from __future__ import annotations

import numpy as np

from .tile_reader import TileMeshData

SURFACE_SPACING = 0.5       # metres between the samples that mark a triangle's blocks; half a block leaves no gaps
ROOF_MIN_NORMAL_Y = 0.35    # triangles tilted up at least this much are roof, the rest wall
COLUMN_OFFSET = (0.0013, 0.0007)   # shifts column centres off the grid so a ray never lands exactly on a shared edge
FLAT_TRIANGLE = 1e-3        # triangles whose normal has a smaller y component are walls to a vertical ray


def triangles_of(mesh: TileMeshData) -> np.ndarray:
    """(t, 3, 3) corner positions."""
    return mesh.positions[mesh.indices.reshape(-1, 3)]


def triangle_colours(mesh: TileMeshData) -> np.ndarray:
    return mesh.colours[mesh.indices.reshape(-1, 3)[:, 0]]


def triangle_normals(corners: np.ndarray) -> np.ndarray:
    cross = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    length = np.linalg.norm(cross, axis=-1, keepdims=True)
    return cross / np.maximum(length, 1e-12)


def covered_columns(corners: np.ndarray, size: int) -> list[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """For each triangle that is not a vertical wall: the (x, z) columns whose centre lies inside it, and the height
    of the triangle's plane there. Returns (x, z, y) arrays per triangle, skipping those that cover no column."""
    normals = triangle_normals(corners)
    found = []
    for tri, normal in zip(corners, normals):
        if abs(normal[1]) < FLAT_TRIANGLE:
            continue
        x_range = _column_range(tri[:, 0].min(), tri[:, 0].max(), size)
        z_range = _column_range(tri[:, 2].min(), tri[:, 2].max(), size)
        if not len(x_range) or not len(z_range):
            continue
        px, pz = np.meshgrid(x_range + 0.5 + COLUMN_OFFSET[0], z_range + 0.5 + COLUMN_OFFSET[1])
        inside = _inside(tri, px, pz)
        if not inside.any():
            continue
        px, pz = px[inside], pz[inside]
        y = tri[0, 1] - (normal[0] * (px - tri[0, 0]) + normal[2] * (pz - tri[0, 2])) / normal[1]
        found.append((np.floor(px).astype(int), np.floor(pz).astype(int), y))
    return found


def _column_range(low: float, high: float, size: int) -> np.ndarray:
    first = max(int(np.floor(low - 0.5)), 0)
    last = min(int(np.floor(high - 0.5)) + 1, size - 1)
    return np.arange(first, last + 1)


def _inside(tri: np.ndarray, px: np.ndarray, pz: np.ndarray) -> np.ndarray:
    """Whether points lie in the triangle's plan (x, z) projection, with either winding."""
    (ax, az), (bx, bz), (cx, cz) = tri[:, [0, 2]]
    d1 = (px - bx) * (az - bz) - (ax - bx) * (pz - bz)
    d2 = (px - cx) * (bz - cz) - (bx - cx) * (pz - cz)
    d3 = (px - ax) * (cz - az) - (cx - ax) * (pz - az)
    negative = (d1 < 0) | (d2 < 0) | (d3 < 0)
    positive = (d1 > 0) | (d2 > 0) | (d3 > 0)
    return ~(negative & positive)


def paint_top_down(corners: np.ndarray, size: int) -> np.ndarray:
    """A (size, size) mask of the columns whose centre a mesh's up-facing triangles cover."""
    mask = np.zeros((size, size), bool)
    up = triangle_normals(corners)[:, 1] > 0
    for x, z, _ in covered_columns(corners[up], size):
        mask[z, x] = True
    return mask


def surface_samples(corners: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Points spread over the triangles at SURFACE_SPACING. Returns (points (n, 3), triangle index (n,))."""
    edges = np.stack([corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 1], corners[:, 0] - corners[:, 2]], axis=1)
    steps = np.ceil(np.linalg.norm(edges, axis=-1).max(axis=1) / SURFACE_SPACING).astype(int).clip(1)
    points, owners = [], []
    for step in np.unique(steps):
        members = np.flatnonzero(steps == step)
        i, j = np.meshgrid(np.arange(step + 1), np.arange(step + 1))
        keep = (i + j) <= step
        a, b = (i[keep] / step)[None, :, None], (j[keep] / step)[None, :, None]
        tri = corners[members]
        origin, u, v = tri[:, 0, None], (tri[:, 1] - tri[:, 0])[:, None], (tri[:, 2] - tri[:, 0])[:, None]
        points.append((origin + a * u + b * v).reshape(-1, 3))
        owners.append(np.repeat(members, keep.sum()))
    return np.concatenate(points), np.concatenate(owners)


def interior_ranges(columns: list[tuple[np.ndarray, np.ndarray, np.ndarray]], ground_layer: np.ndarray):
    """Solid spans from the columns' crossings with the roof and floor triangles, as (x, z, first layer, end layer).

    A column crossed an even number of times is closed: spans run between crossings in pairs. An odd count means the
    mesh has no floor there, so the ground closes it."""
    size = ground_layer.shape[0]
    flat = np.concatenate([x + z * size for x, z, _ in columns]) if columns else np.empty(0, int)
    heights = np.concatenate([y for _, _, y in columns]) if columns else np.empty(0)
    count = np.bincount(flat, minlength=size * size)
    odd = np.flatnonzero(count % 2 == 1)
    flat = np.concatenate([flat, odd])
    heights = np.concatenate([heights, ground_layer.reshape(-1)[odd] + 1.0])
    order = np.lexsort((heights, flat))
    flat, heights = flat[order], heights[order]
    start = np.concatenate([[0], np.cumsum(np.bincount(flat, minlength=size * size))])[flat]
    rank = np.arange(len(flat)) - start
    lower = rank % 2 == 0
    layers = np.floor(heights).astype(int)
    return flat[lower] % size, flat[lower] // size, layers[lower], layers[np.flatnonzero(lower) + 1]

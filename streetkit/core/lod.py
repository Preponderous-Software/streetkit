"""Levels of detail for tile format v2 (docs/TILES-v2.md): builds a tile from the four tiles below it.

A parent has the same number of terrain samples as a child and twice the cell, so it holds four children's ground at
half the resolution, except at COARSE_TERRAIN_LEVEL, which has a quarter of the samples (the levels above keep that count). What stands on the ground is simplified by level: facade detail goes first, then buildings
become boxes and shrink to the large ones, trees thin out into clusters and then vanish, and so do the narrow ribbons
of paths and roads. Pure: numpy arrays in, numpy arrays out, no files.

Coordinates are a tile's own, as in format v1: x runs east from the north-west corner, z south, y is metres above the
datum. Each coarser tile's `error` is a conservative bound in metres on how far it strays from level 0.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .buildings import GLASS, triangulate
from .mesh import points_in_ring
from .tiles import GRASS

BUILDINGS, ROADS, PATHS, SKIRT = 0, 1, 2, 3
KINDS = (BUILDINGS, ROADS, PATHS)

ROOF_SLOPE = 0.3               # a face whose normal rises more than this is a roof, one within it is a wall
FACADE_DETAIL_HEIGHT = 0.5     # walls shorter than this (cornices, trim) are detail, like the windows
BOX_MIN_AREA = 40.0            # m2 of footprint kept at level 2; each level above asks four times more
BOX_VERTICES_PER_CORNER = 5        # a box has four wall vertices and one roof vertex for each corner of its footprint
BOX_FOUNDATION = 0.5           # boxes start this far below the wall's lowest point, so a slope shows no gap
COARSE_TERRAIN_LEVEL = 1      # from here a tile has a quarter of the ground samples of the level below it; the levels above keep that count
TREE_MIN_HEIGHT = 6.0          # trees thinner than this are dropped at level 1
TREE_CLUSTER = 8.0             # metres: level 2 merges the trees of each such square into one
LAST_TREE_LEVEL = 2
BOX_VERTEX_BUDGET = 30000      # vertices of boxes a tile keeps, the biggest footprints first, so levels stay about as heavy as each other
ROOF_COVERAGE = 0.95           # a tile's building error holds for this share of its roof area; spires and towers are the rest


@dataclass
class MeshData:
    positions: np.ndarray      # (n, 3) float32
    normals: np.ndarray        # (n, 3) int8, scaled to 127
    colours: np.ndarray        # (n, 3) uint8
    indices: np.ndarray        # (m,) uint32, three a triangle

    @staticmethod
    def empty() -> "MeshData":
        return MeshData(np.zeros((0, 3), np.float32), np.zeros((0, 3), np.int8), np.zeros((0, 3), np.uint8), np.zeros(0, np.uint32))

    def __len__(self) -> int:
        return len(self.positions)


@dataclass
class TileContent:
    level: int
    ix: int
    iy: int
    size: float
    cell: float
    samples: int
    heights: np.ndarray        # (samples + 2)^2 float32, rows from the north, one extra sample all round
    colours: np.ndarray        # (samples, samples, 3) uint8
    meshes: dict = field(default_factory=dict)       # kind -> MeshData
    footprints: list = field(default_factory=list)   # (k, 2) float32 x, z
    trees: np.ndarray = field(default_factory=lambda: np.zeros((0, 8), np.float32))   # x y z height crown r g b
    tree_shapes: np.ndarray | None = None            # one uint8 a tree, as the tile stores them; None when all are 0
    error: float = 0.0
    children: int = 0
    min_height: float = 0.0
    max_height: float = 0.0


def merge_meshes(parts: list) -> MeshData:
    """Concatenates (mesh, dx, dz) parts, moving each by its offset."""
    parts = [(m, dx, dz) for m, dx, dz in parts if len(m)]
    if not parts:
        return MeshData.empty()
    positions, indices, base = [], [], 0
    for m, dx, dz in parts:
        moved = m.positions.copy()
        moved[:, 0] += dx
        moved[:, 2] += dz
        positions.append(moved)
        indices.append(m.indices + np.uint32(base))
        base += len(m)
    return MeshData(np.concatenate(positions), np.concatenate([m.normals for m, _, _ in parts]),
                    np.concatenate([m.colours for m, _, _ in parts]), np.concatenate(indices))


def keep_triangles(mesh: MeshData, keep: np.ndarray) -> MeshData:
    """The mesh with only the triangles where `keep` is true, and only the vertices they use."""
    triangles = mesh.indices.reshape(-1, 3)[keep]
    if len(triangles) == 0:
        return MeshData.empty()
    used = np.unique(triangles)
    return MeshData(mesh.positions[used], mesh.normals[used], mesh.colours[used],
                    np.searchsorted(used, triangles).astype(np.uint32).reshape(-1))


def _vertical(mesh: MeshData, triangles: np.ndarray) -> np.ndarray:
    return np.abs(mesh.normals[triangles[:, 0], 1]) < ROOF_SLOPE * 127


def without_facade_detail(mesh: MeshData) -> MeshData:
    """Level 1 buildings: roofs and walls. Windows (glass faces) and trim (walls too short to be storeys) go."""
    if not len(mesh):
        return mesh
    triangles = mesh.indices.reshape(-1, 3)
    glass = (mesh.colours[triangles[:, 0]] == np.array(GLASS, np.uint8)).all(axis=1)
    y = mesh.positions[:, 1][triangles]
    thin = y.max(axis=1) - y.min(axis=1) < FACADE_DETAIL_HEIGHT
    return keep_triangles(mesh, ~(_vertical(mesh, triangles) & (glass | thin)))


class _Triangles:
    """The triangles of a building mesh by centroid, for finding the ones near a footprint without a pass over all."""

    def __init__(self, mesh: MeshData):
        triangles = mesh.indices.reshape(-1, 3)
        corners = mesh.positions[triangles]                      # (T, 3, 3)
        self.centre = corners.mean(axis=1)
        self.corners = corners
        self.roof = mesh.normals[triangles[:, 0], 1] > ROOF_SLOPE * 127
        self.wall = _vertical(mesh, triangles)
        self.colour = mesh.colours[triangles[:, 0]]
        self.order = np.argsort(self.centre[:, 0], kind="stable")
        self.sorted_x = self.centre[self.order, 0]

    def near(self, low: np.ndarray, high: np.ndarray) -> np.ndarray:
        """Indices of the triangles whose centroid lies in the box [low, high] on x and z."""
        slab = self.order[np.searchsorted(self.sorted_x, low[0]):np.searchsorted(self.sorted_x, high[0], side="right")]
        z = self.centre[slab, 2]
        return slab[(z >= low[1]) & (z <= high[1])]


def _distance_to_edges(points: np.ndarray, ring: np.ndarray) -> np.ndarray:
    a, b = ring, np.roll(ring, -1, axis=0)
    d = b - a
    t = ((points[:, None, :] - a) * d).sum(axis=2) / np.maximum((d * d).sum(axis=1), 1e-9)
    nearest = a + np.clip(t, 0, 1)[..., None] * d
    return np.linalg.norm(points[:, None, :] - nearest, axis=2).min(axis=1)


def _ring_area(ring: np.ndarray) -> float:
    x, z = ring[:, 0].astype(np.float64), ring[:, 1].astype(np.float64)
    return 0.5 * float((x * np.roll(z, -1) - np.roll(x, -1) * z).sum())


def _open(ring: np.ndarray) -> np.ndarray:
    return ring[:-1] if len(ring) > 1 and np.array_equal(ring[0], ring[-1]) else ring


def _prism(ring: np.ndarray, ground: float, top: float, wall: np.ndarray, roof: np.ndarray) -> MeshData:
    """A box over the footprint: walls from `ground` to `top`, and a flat roof, all facing out."""
    n = len(ring)
    a, b = ring.astype(np.float64), np.roll(ring, -1, axis=0).astype(np.float64)
    along = b - a
    length = np.linalg.norm(along, axis=1)
    real = length > 1e-4
    sign = 1.0 if _ring_area(ring) > 0 else -1.0
    out = np.stack([along[:, 1], -along[:, 0]], axis=1) / np.maximum(length, 1e-9)[:, None] * sign
    height = top - ground
    # The corner order (a low, b low, b high) turns towards (-ez, ex) * height: flip the quad when it faces in.
    faces_out = (-along[:, 1] * out[:, 0] + along[:, 0] * out[:, 1]) > 0
    positions = np.zeros((n, 4, 3))
    positions[:, 0] = np.column_stack([a[:, 0], np.full(n, ground), a[:, 1]])
    positions[:, 1] = np.column_stack([b[:, 0], np.full(n, ground), b[:, 1]])
    positions[:, 2] = np.column_stack([b[:, 0], np.full(n, top), b[:, 1]])
    positions[:, 3] = np.column_stack([a[:, 0], np.full(n, top), a[:, 1]])
    quad = np.where(faces_out[:, None], [0, 1, 2, 0, 2, 3], [0, 2, 1, 0, 3, 2])
    indices = (np.arange(n)[:, None] * 4 + quad)[real].reshape(-1)
    normals = np.zeros((n, 4, 3), np.int8)
    normals[:] = np.round(np.column_stack([out[:, 0], np.zeros(n), out[:, 1]]) * 127).astype(np.int8)[:, None, :]
    wall_mesh = MeshData(positions.reshape(-1, 3).astype(np.float32), normals.reshape(-1, 3),
                         np.tile(wall, (n * 4, 1)), indices.astype(np.uint32))
    cap, triangles = triangulate(ring.astype(np.float64))
    if not triangles or height <= 0:
        return wall_mesh
    tri = np.array(triangles)
    p = cap[tri]
    flip = (p[:, 1, 1] - p[:, 0, 1]) * (p[:, 2, 0] - p[:, 0, 0]) - (p[:, 1, 0] - p[:, 0, 0]) * (p[:, 2, 1] - p[:, 0, 1]) < 0
    tri[flip] = tri[flip][:, [0, 2, 1]]
    roof_mesh = MeshData(np.column_stack([cap[:, 0], np.full(len(cap), top), cap[:, 1]]).astype(np.float32),
                         np.tile(np.array([0, 127, 0], np.int8), (len(cap), 1)), np.tile(roof, (len(cap), 1)),
                         tri.reshape(-1).astype(np.uint32))
    return merge_meshes([(wall_mesh, 0, 0), (roof_mesh, 0, 0)]) if len(roof_mesh) else wall_mesh


def _merge_parts(parts: list) -> MeshData:
    return merge_meshes([(m, 0, 0) for m in parts])


def _covering_deviation(deviations: np.ndarray, weights: np.ndarray) -> float:
    """The smallest deviation that holds for ROOF_COVERAGE of the weight."""
    order = np.argsort(deviations, kind="stable")
    reached = np.cumsum(weights[order]) >= ROOF_COVERAGE * weights.sum()
    return float(deviations[order][np.argmax(reached)])


def _biggest_within_budget(footprints: list, min_area: float) -> list:
    """The footprints of at least `min_area` m2, biggest first, as many as BOX_VERTEX_BUDGET vertices of boxes allow."""
    rings = [_open(r) for r in footprints]
    rings = [(abs(_ring_area(r)), i, r) for i, r in enumerate(rings) if len(r) >= 3]
    rings = sorted((t for t in rings if t[0] >= min_area), key=lambda t: (-t[0], t[1]))
    chosen, used = [], 0
    for _, _, ring in rings:
        used += BOX_VERTICES_PER_CORNER * len(ring)
        if used > BOX_VERTEX_BUDGET:
            break
        chosen.append(ring)
    return chosen


def box_buildings(mesh: MeshData, footprints: list, min_area: float, ground_at) -> tuple:
    """Each footprint of at least `min_area` m2 as a box at the mean height of its roof. Returns (mesh, the footprints
    kept, how far in metres the roof strays from its box over ROOF_COVERAGE of the roof area of all the boxes). A footprint
    with no roof in the mesh is dropped."""
    index = _Triangles(mesh) if len(mesh) else None
    boxes, kept, strays, weights = [], [], [], []
    for ring in _biggest_within_budget(footprints, min_area):
        if index is None:
            break
        near = index.near(ring.min(axis=0) - 0.7, ring.max(axis=0) + 0.7)
        centres = index.centre[near][:, [0, 2]]
        roofs = near[index.roof[near] & points_in_ring(centres[:, 0], centres[:, 1], ring)]
        if len(roofs) == 0:
            continue
        spans = index.corners[roofs]
        u, v = spans[:, 1] - spans[:, 0], spans[:, 2] - spans[:, 0]
        flat_area = np.abs(u[:, 0] * v[:, 2] - u[:, 2] * v[:, 0]) + 1e-6   # as seen from above
        top = float((spans[:, :, 1].mean(axis=1) * flat_area).sum() / flat_area.sum())
        strays.append(np.abs(spans[:, :, 1] - top).max(axis=1))
        weights.append(flat_area)
        walls = near[index.wall[near]]
        beside = walls[_distance_to_edges(index.centre[walls][:, [0, 2]], ring) < 0.7] if len(walls) else walls
        ground = float(index.corners[beside][:, :, 1].min()) if len(beside) else float(min(ground_at(x, z) for x, z in ring))
        roof_rgb = np.round(index.colour[roofs].mean(axis=0)).astype(np.uint8)
        wall_rgb = np.round(index.colour[beside].mean(axis=0)).astype(np.uint8) if len(beside) else roof_rgb
        boxes.append(_prism(ring, ground - BOX_FOUNDATION, top, wall_rgb, roof_rgb))
        kept.append(ring.astype(np.float32))
    deviation = _covering_deviation(np.concatenate(strays), np.concatenate(weights)) if strays else 0.0
    return _merge_parts(boxes), kept, deviation


def paint_ribbons(colours: np.ndarray, ribbons: MeshData, cell: float) -> None:
    """Paints the quads of a road or path mesh (four vertices each) into the ground colours, over the samples they cover.
    A ribbon is narrower than a coarse tile's cell is wide, so as colour it costs no mesh at all."""
    if not len(ribbons):
        return
    quads = ribbons.positions.reshape(-1, 4, 3)[:, :, [0, 2]].astype(np.float64)
    rgb = ribbons.colours[::4]
    n = colours.shape[0]
    first = np.maximum(np.ceil(quads.min(axis=1) / cell), 0).astype(np.int64)
    last = np.minimum(np.floor(quads.max(axis=1) / cell), n - 1).astype(np.int64)
    span = np.maximum(last - first + 1, 0)
    count = span[:, 0] * span[:, 1]
    if not count.any():
        return
    quad = np.repeat(np.arange(len(quads)), count)
    within = np.arange(len(quad)) - np.repeat(np.cumsum(count) - count, count)
    col = first[quad, 0] + within % span[quad, 0]
    row = first[quad, 1] + within // span[quad, 0]
    point = np.column_stack([col, row]) * cell
    corners = quads[quad]
    side = np.stack([(np.roll(corners, -1, axis=1)[:, k, 0] - corners[:, k, 0]) * (point[:, 1] - corners[:, k, 1])
                     - (np.roll(corners, -1, axis=1)[:, k, 1] - corners[:, k, 1]) * (point[:, 0] - corners[:, k, 0]) for k in range(4)])
    inside = (side >= -1e-6).all(axis=0) | (side <= 1e-6).all(axis=0)
    colours[row[inside], col[inside]] = rgb[quad[inside]]


def thin_trees(trees: np.ndarray, level: int) -> np.ndarray:
    """Level 1: trees of at least 6 m. Level 2: one tree for each 8 m square, as tall as the tallest and as wide as the
    crowns together, a cone if most of its trees are conifers. Above: none, the ground colour carries the woods.
    `trees` may have a ninth column, the tree's shape: a cluster takes the one most of its trees have."""
    if level > LAST_TREE_LEVEL or len(trees) == 0:
        return trees[:0]
    if level == 1:
        return trees[trees[:, 3] >= TREE_MIN_HEIGHT]
    cells = np.floor(trees[:, [0, 2]] / TREE_CLUSTER).astype(np.int64)
    _, group, count = np.unique(cells, axis=0, return_inverse=True, return_counts=True)
    group = group.reshape(-1)
    merged = np.zeros((len(count), trees.shape[1]), np.float64)
    np.add.at(merged, group, trees.astype(np.float64))
    mean = merged / count[:, None]
    mean[:, 3] = np.maximum.reduceat(trees[np.argsort(group, kind="stable"), 3], np.cumsum(count) - count)
    crown_sq = np.zeros(len(count))
    np.add.at(crown_sq, group, trees[:, 4].astype(np.float64) ** 2)
    mean[:, 4] = np.minimum(np.sqrt(crown_sq), TREE_CLUSTER * 0.75)
    conifers = np.zeros(len(count))
    np.add.at(conifers, group, (trees[:, 4] < 0).astype(np.float64))
    mean[conifers * 2 > count, 4] *= -1   # a conifer's crown is negative: a cluster is one when most of its trees are
    if trees.shape[1] > 8:
        votes = np.zeros((len(count), int(trees[:, 8].max()) + 1), np.int64)
        np.add.at(votes, (group, trees[:, 8].astype(np.int64)), 1)
        mean[:, 8] = votes.argmax(axis=1)
    return mean.astype(np.float32)


def _with_shapes(t: TileContent) -> np.ndarray:
    """A tile's trees with their shapes as a ninth column."""
    shapes = np.zeros(len(t.trees), np.float32) if t.tree_shapes is None else t.tree_shapes
    return np.column_stack([t.trees, shapes]).astype(np.float32)


def _fill_forward(a: np.ndarray, axis: int) -> np.ndarray:
    """Replaces NaNs by the nearest earlier value along the axis."""
    valid = ~np.isnan(a)
    shape = [1] * a.ndim
    shape[axis] = a.shape[axis]
    last = np.maximum.accumulate(np.where(valid, np.arange(a.shape[axis]).reshape(shape), 0), axis=axis)
    filled = np.take_along_axis(a, last, axis=axis)
    return np.where(valid | np.isnan(filled), a, filled)


def fill_holes(a: np.ndarray) -> np.ndarray:
    """Replaces NaNs by the nearest value along rows, then columns (where a quadrant has no tile)."""
    out = a.copy()
    for axis in (1, 0):
        out = _fill_forward(out, axis)
        out = np.flip(_fill_forward(np.flip(out, axis), axis), axis)
    return np.nan_to_num(out, nan=0.0)


def _place(target: np.ndarray, source: np.ndarray, row: int, col: int) -> None:
    """Copies source into target with its corner at (row, col), keeping what falls inside."""
    r0, c0 = max(row, 0), max(col, 0)
    r1, c1 = min(row + source.shape[0], target.shape[0]), min(col + source.shape[1], target.shape[1])
    if r0 < r1 and c0 < c1:
        target[r0:r1, c0:c1] = source[r0 - row:r1 - row, c0 - col:c1 - col]


def _bilinear_double(a: np.ndarray) -> np.ndarray:
    """The grid at twice the resolution, linear between samples."""
    n = a.shape[0]
    fine = np.empty((2 * n - 1, 2 * n - 1), np.float32)
    fine[::2, ::2] = a
    fine[1::2, ::2] = (a[:-1] + a[1:]) / 2
    fine[::2, 1::2] = (a[:, :-1] + a[:, 1:]) / 2
    fine[1::2, 1::2] = (a[:-1, :-1] + a[:-1, 1:] + a[1:, :-1] + a[1:, 1:]) / 4
    return fine


def terrain_step(level: int, child_cells: int) -> int:
    """How many of the finer level's samples one sample of this level spans: 2, except at COARSE_TERRAIN_LEVEL, which has
    a quarter of the samples (half a side) when the child's cells divide by 2."""
    return 4 if level == COARSE_TERRAIN_LEVEL and child_cells % 2 == 0 else 2


def _block_mean(total: np.ndarray, count: np.ndarray, step: int) -> tuple:
    """Sums of step x step blocks of the (rows, cols) arrays, which are as large as the blocks need."""
    rows = total.shape[0] // step
    shape = (rows, step, rows, step) + total.shape[2:]
    return total.reshape(shape).sum(axis=(1, 3)), count.reshape(rows, step, rows, step).sum(axis=(1, 3))


def coarser_terrain(below: dict, level: int, ix: int, iy: int, samples: int) -> tuple:
    """(heights, colours, deviation): the ground of the tile at (level, ix, iy) from the tiles `below` it, every other
    sample (every fourth at COARSE_TERRAIN_LEVEL, see terrain_step), and how far (metres) its surface lies from the finer
    one, by linear interpolation. `samples` is the finer tiles' count."""
    n = samples - 1
    step = terrain_step(level, n)
    margin = step                                  # fine samples kept all round: the ring one coarse sample out
    span = 2 * n + 1 + 2 * margin
    out = 2 * n // step + 1                        # samples of the result a side
    mosaic = np.full((span, span), np.nan, np.float32)
    colour = np.full((step * out, step * out, 3), np.nan, np.float32)
    for cx in range(2 * ix - 1, 2 * ix + 3):
        for cy in range(2 * iy - 1, 2 * iy + 3):
            tile = below.get((cx, cy))
            if tile is None:
                continue
            row, col = margin + (2 * iy + 1 - cy) * n - 1, margin + (cx - 2 * ix) * n - 1   # where the tile's own ring begins
            _place(mosaic, tile.heights, row, col)
            if 2 * ix <= cx <= 2 * ix + 1 and 2 * iy <= cy <= 2 * iy + 1:
                _place(colour, tile.colours.astype(np.float32), row - margin + 1, col - margin + 1)
    known = ~np.isnan(mosaic)
    heights = fill_holes(mosaic)
    coarse = heights[::step, ::step]
    fine = coarse
    for _ in range(step // 2):
        fine = _bilinear_double(fine)
    inside = (slice(margin, margin + 2 * n + 1),) * 2
    seen = known[inside]
    deviation = float(np.abs(fine[inside] - heights[inside])[seen].max()) if seen.any() else 0.0
    count = (~np.isnan(colour[:, :, 0])).astype(np.float32)
    total, weight = _block_mean(np.nan_to_num(colour), count, step)
    mean = total / np.maximum(weight, 1)[..., None]
    mean[weight == 0] = GRASS
    return coarse.astype(np.float32), np.round(mean).astype(np.uint8), deviation


def ground_sampler(heights: np.ndarray, size: float):
    """A function of tile-local (x, z) giving the nearest ground sample's height."""
    n = heights.shape[0] - 2
    scale = (n - 1) / size
    return lambda x, z: float(heights[1 + int(np.clip(round(z * scale), 0, n - 1)), 1 + int(np.clip(round(x * scale), 0, n - 1))])


def coarsen(below: dict, level: int, ix: int, iy: int) -> TileContent:
    """The tile (level, ix, iy) from the tiles of the level under it, `below`: {(ix, iy): TileContent}."""
    quadrants = {q: below.get((2 * ix + (q & 1), 2 * iy + (q >> 1))) for q in range(4)}
    kids = {q: t for q, t in quadrants.items() if t is not None}
    sample = next(iter(kids.values()))
    heights, colours, terrain_deviation = coarser_terrain(below, level, ix, iy, sample.samples)
    size, samples = sample.size * 2, heights.shape[0] - 2
    cell = size / (samples - 1)

    def offsets(t):
        return (t.ix - 2 * ix) * t.size, (2 * iy + 1 - t.iy) * t.size
    mesh = lambda kind: merge_meshes([(t.meshes.get(kind, MeshData.empty()), *offsets(t)) for t in kids.values()])
    footprints = [r + np.array(offsets(t), np.float32) for t in kids.values() for r in t.footprints]
    trees = np.concatenate([_with_shapes(t) + np.array([offsets(t)[0], 0, offsets(t)[1], 0, 0, 0, 0, 0, 0], np.float32) for t in kids.values()])

    meshes, building_deviation = {}, 0.0
    if level == 1:
        meshes[BUILDINGS] = without_facade_detail(mesh(BUILDINGS))
    else:
        boxes, footprints, building_deviation = box_buildings(mesh(BUILDINGS), footprints, BOX_MIN_AREA * 4 ** (level - 2),
                                                              ground_sampler(heights, size))
        meshes[BUILDINGS] = boxes
    if level == 1:
        paint_ribbons(colours, mesh(ROADS), cell)
        paint_ribbons(colours, mesh(PATHS), cell)
    meshes = {k: m for k, m in meshes.items() if len(m)}

    child_error = max(t.error for t in kids.values())
    # The floor is half the cell the tile would have with the full sample count, so that fewer samples raise the error only
    # by the ground they really lose (terrain_deviation), not by the wider cell.
    full_cells = (sample.samples - 1) * (2 if sample.level >= COARSE_TERRAIN_LEVEL else 1)
    floor = size / full_cells / 2
    error = max(floor, max(terrain_deviation, building_deviation) + child_error)
    thinned = thin_trees(trees, level)
    return TileContent(level, ix, iy, size, cell, samples, heights, colours, meshes, footprints, thinned[:, :8],
                       thinned[:, 8].astype(np.uint8), error, sum(1 << q for q in kids))


def height_range(t: TileContent) -> tuple:
    """Lowest and highest metres above the datum of anything the tile draws."""
    ground = t.heights[1:-1, 1:-1]
    low, high = float(ground.min()), float(ground.max())
    for m in t.meshes.values():
        if len(m):
            low, high = min(low, float(m.positions[:, 1].min())), max(high, float(m.positions[:, 1].max()))
    if len(t.trees):
        low, high = min(low, float(t.trees[:, 1].min())), max(high, float((t.trees[:, 1] + t.trees[:, 3]).max()))
    return low, high


def skirt_depth(t: TileContent) -> float:
    return max(t.cell, t.error)


def skirt(t: TileContent) -> MeshData:
    """A wall hanging from each edge of the ground, as deep as the tile's cell or error, whichever is more, so that the
    crack between this tile and a neighbour of another level is covered from the side."""
    n = t.samples
    ground = t.heights[1:-1, 1:-1]
    along = np.arange(n) * (t.size / (n - 1))
    depth = skirt_depth(t)
    edges = [(ground[0, :], t.colours[0, :], along, np.zeros(n), (0, 0, -1)),
             (ground[-1, :], t.colours[-1, :], along, np.full(n, t.size), (0, 0, 1)),
             (ground[:, 0], t.colours[:, 0], np.zeros(n), along, (-1, 0, 0)),
             (ground[:, -1], t.colours[:, -1], np.full(n, t.size), along, (1, 0, 0))]
    positions, normals, colours, indices = [], [], [], []
    for k, (y, rgb, x, z, out) in enumerate(edges):
        top = np.column_stack([x, y, z])
        positions += [top, top - [0, depth, 0]]
        normals += [np.tile(np.array(out, np.int8) * 127, (2 * n, 1))]
        colours += [rgb, rgb]
        a = k * 2 * n + np.arange(n - 1)
        quad = np.column_stack([a, a + n, a + n + 1, a, a + n + 1, a + 1])
        corner = np.array([top[0], top[0] - [0, depth, 0], top[1] - [0, depth, 0]])
        facing = np.cross(corner[1] - corner[0], corner[2] - corner[0]) @ np.array(out, np.float64)
        indices.append((quad if facing > 0 else quad[:, [0, 2, 1, 3, 5, 4]]).reshape(-1))
    return MeshData(np.concatenate(positions).astype(np.float32), np.concatenate(normals), np.concatenate(colours).astype(np.uint8),
                    np.concatenate(indices).astype(np.uint32))

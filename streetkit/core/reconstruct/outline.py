"""From a raster of plane labels to polygons: the boundaries between labels are traced once, simplified once, and
shared by the faces on both sides, so neighbouring faces meet along the same line."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..mesh import points_in_ring, signed_area
from .grid import Grid

SIMPLIFY = 0.3       # metres a boundary may move when its staircase is straightened
SNAP = 0.6           # metres within which a boundary against the outside is pulled onto the footprint
SMALLEST_RING = 0.4  # square metres


@dataclass(frozen=True)
class Seam:
    """A boundary polyline with one plane on its left and another (or -1, the outside) on its right."""
    points: np.ndarray
    left: int
    right: int
    start: int       # corner ids of its two ends, which neighbouring seams share
    end: int


@dataclass(frozen=True)
class Outline:
    faces: dict       # plane index -> polygons, each [outer ring (counter-clockwise), *holes (clockwise)]
    seams: list


def trace(cells: np.ndarray, grid: Grid, footprint: np.ndarray) -> Outline:
    seams = _simplified(_chains(cells), grid, footprint)
    return Outline(_faces(seams), [s for s in seams if s.left >= 0 and s.right >= 0])


def _boundary_edges(cells: np.ndarray):
    """Edges between cells of different labels as (from corner, to corner, left label, right label). Edges run east
    or north; corners are numbered row * (cols + 1) + col."""
    padded = np.pad(cells, 1, constant_values=-1)
    rows, cols = cells.shape
    stride = cols + 1
    south, north = padded[:-1, 1:-1], padded[1:, 1:-1]
    r, c = np.nonzero(south != north)
    horizontal = np.column_stack([r * stride + c, r * stride + c + 1, north[r, c], south[r, c]])
    west, east = padded[1:-1, :-1], padded[1:-1, 1:]
    r, c = np.nonzero(west != east)
    vertical = np.column_stack([r * stride + c, (r + 1) * stride + c, west[r, c], east[r, c]])
    return np.concatenate([horizontal, vertical])


def _chains(cells: np.ndarray) -> list:
    """Boundaries as (corner ids, left label, right label): they run between corners where three or more regions
    meet, or all the way round a region that touches no other."""
    edges = _boundary_edges(cells)
    at: dict[int, list[int]] = {}
    for i, (u, v, _, _) in enumerate(edges):
        at.setdefault(int(u), []).append(i)
        at.setdefault(int(v), []).append(i)
    seen: set[int] = set()
    chains = []

    def walk(start: int, first: int) -> None:
        corner, edge = start, first
        u, v, left, right = (int(x) for x in edges[edge])
        forward = u == start
        labels = (left, right) if forward else (right, left)
        path = [start]
        while True:
            seen.add(edge)
            u, v = int(edges[edge][0]), int(edges[edge][1])
            corner = v if u == corner else u
            path.append(corner)
            if corner == start or len(at[corner]) != 2:
                break
            edge = next(e for e in at[corner] if e != edge)
        chains.append((path, *labels))

    nodes = [c for c, es in at.items() if len(es) != 2]
    for start in nodes + [int(edges[i][0]) for i in range(len(edges))]:
        for edge in at.get(start, []):
            if edge not in seen:
                walk(start, edge)
    return chains


def _simplified(chains: list, grid: Grid, footprint: np.ndarray) -> list[Seam]:
    stride = grid.cols + 1
    corner_xy = lambda ids: grid.corner(np.array(ids) // stride, np.array(ids) % stride)
    pulled = {}
    for ids, left, right in chains:
        if left < 0 or right < 0:
            for i, p in zip(ids, _toward(corner_xy(ids), footprint)):
                pulled[i] = p
    seams = []
    for ids, left, right in chains:
        xy = corner_xy(ids)
        xy = np.array([pulled.get(i, p) for i, p in zip(ids, xy)])
        seams.append(Seam(_straighten(xy), left, right, ids[0], ids[-1]))
    return seams


def _toward(points: np.ndarray, ring: np.ndarray) -> np.ndarray:
    """Points within SNAP of the ring moved onto it; others unchanged."""
    best, best_d = points.copy(), np.full(len(points), SNAP)
    for a, b in zip(ring, np.roll(ring, -1, axis=0)):
        d = b - a
        u = np.clip(((points - a) @ d) / max(float(d @ d), 1e-12), 0, 1)
        on = a + u[:, None] * d
        dist = np.linalg.norm(points - on, axis=1)
        closer = dist < best_d
        best[closer], best_d[closer] = on[closer], dist[closer]
    return best


def _straighten(points: np.ndarray) -> np.ndarray:
    if np.array_equal(points[0], points[-1]) and len(points) > 3:
        mid = int(np.linalg.norm(points - points[0], axis=1).argmax())
        return np.concatenate([_douglas_peucker(points[:mid + 1]), _douglas_peucker(points[mid:])[1:]])
    return _douglas_peucker(points)


def _douglas_peucker(points: np.ndarray) -> np.ndarray:
    keep = np.zeros(len(points), dtype=bool)
    keep[[0, -1]] = True
    stack = [(0, len(points) - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        a, d = points[i], points[j] - points[i]
        length = float(np.hypot(*d))
        rel = points[i + 1:j] - a
        off = np.hypot(*rel.T) if length < 1e-9 else np.abs(rel[:, 0] * d[1] - rel[:, 1] * d[0]) / length
        k = int(off.argmax())
        if off[k] > SIMPLIFY:
            keep[i + 1 + k] = True
            stack += [(i, i + 1 + k), (i + 1 + k, j)]
    return points[keep]


def _faces(seams: list[Seam]) -> dict:
    pieces: dict[int, list] = {}
    for s in seams:
        if s.left >= 0:
            pieces.setdefault(s.left, []).append((s.start, s.end, s.points))
        if s.right >= 0:
            pieces.setdefault(s.right, []).append((s.end, s.start, s.points[::-1]))
    return {label: rings for label, parts in pieces.items() if (rings := _rings(parts))}


def _rings(parts: list) -> list:
    """Joins pieces end to start into rings and groups them into polygons."""
    unused = list(parts)
    rings = []
    while unused:
        start, end, pts = unused.pop(0)
        ring = [pts]
        while end != start:
            nxt = next((p for p in unused if p[0] == end), None)
            if nxt is None:
                break
            unused.remove(nxt)
            ring.append(nxt[2][1:])
            end = nxt[1]
        else:
            joined = np.concatenate(ring)[:-1]
            if len(joined) >= 3 and abs(signed_area(joined)) > SMALLEST_RING:
                rings.append(joined)
    holes = [r for r in rings if signed_area(r) < 0]
    polygons = [[r] for r in rings if signed_area(r) > 0]
    for hole in holes:
        owner = next((p for p in polygons if points_in_ring(hole[:1, 0], hole[:1, 1], p[0])[0]), None)
        if owner is not None:
            owner.append(hole)
    return polygons

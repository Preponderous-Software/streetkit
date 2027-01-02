"""Hedges of a tropical coast that no map has, from the lidar: long, narrow, and lower than a tree. A wall looks the same but sends
no split returns back; a row of parked cars is wider, and one car is short."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .buildings import Builder
from .trees import LEAFY
from .tropical_crowns import NEIGHBOURS, shifted, box_mean
from .tropical_garden import chance

LOW_M, HIGH_M = 0.8, 3.5
WIDE_M = 6.0                   # across in the survey, whose cells reach past a hedge; a wider strip is a bed of shrubs, or cars
EVEN_M = 0.45                  # a clipped one is this even in height (one standard deviation), and wild scrub is not
FULL = 0.7                     # the share of a straight strip that its cells fill
SHORTEST_M, SHORT_M = 9.0, 3.0     # of a whole hedge, and of a part of one that trees stand over
STUB = 1.6                     # a part no longer than this many times its width
GAP_M = 12.0                   # trees hide no more of it than this at a time
MOSTLY = 0.6                   # of what touches has to be such strips
SAME_WAY = 0.8                 # the cosine of the turn from one piece to the next
LEAFY_SHARE = 0.05             # of its cells
PIECE_M = 7.0                  # it is drawn in straight pieces about this long
EDGE_M, THIN_M = 1.0, 0.9      # a hedge is drawn so much narrower than the survey has it, and no narrower than that
STEP_M, LEAVES = 4.5, 0.6        # its top rises and falls this often, and it has so many leaves a metre on each side

BODY, LEAF = (118, 152, 78), ((126, 166, 78), (158, 192, 102))


@dataclass(frozen=True)
class Hedge:
    east: float
    north: float
    along: tuple               # a unit vector
    long: float
    wide: float
    height: float


def _groups(mask: np.ndarray) -> list:
    """The rows and columns of the cells of a mask, those that touch together, corners too."""
    rows, cols = np.nonzero(mask)
    if not len(rows):
        return []
    number = np.full(mask.shape, -1)
    number[rows, cols] = np.arange(len(rows))
    pairs = [(a[both], b[both]) for a, b in (shifted(number, *way) for way in NEIGHBOURS) for both in [(a >= 0) & (b >= 0)]]
    p, q = (np.concatenate(side) for side in zip(*pairs))
    name = np.arange(len(rows))
    while True:
        before, least = name, name.copy()
        low = np.minimum(name[p], name[q])
        for side in (p, q):
            np.minimum.at(least, name[side], low)
        name = least[name]
        while (name[name] != name).any():
            name = name[name]
        if (name == before).all():
            break
    order = np.argsort(name, kind="stable")
    return np.split(np.column_stack([rows, cols])[order], np.flatnonzero(np.diff(name[order])) + 1)


def _axis(cells: np.ndarray) -> np.ndarray:
    return np.linalg.eigh(np.cov(cells.T))[1][:, 1]


def _extent(cells: np.ndarray, axis: np.ndarray, cell: float) -> float:
    """How far a set of cells reaches along an axis, were it a rectangle."""
    return float(np.sqrt(12 * (cells @ axis).var() + 1) * cell)


def _pieces(cells: np.ndarray, cell: float) -> list:
    if len(cells) < 4:
        return []
    axis = _axis(cells)
    if _extent(cells, axis, cell) <= PIECE_M:
        return [cells]
    side = (cells - cells.mean(axis=0)) @ axis > 0
    return _pieces(cells[side], cell) + _pieces(cells[~side], cell)


def hedges(lidar, taken) -> list[Hedge]:
    """`taken(east, north)` says which points are a building, a road or already planted."""
    return [h for chunk in getattr(lidar, "chunks", [lidar]) for h in _hedges(chunk, taken)]


def _hedges(lidar, taken) -> list[Hedge]:
    h, cell = lidar.height, lidar.cell
    tall = box_mean(h > HIGH_M, 1) > 0                       # the rim of a tree or a roof is as low as a hedge
    low = (h >= LOW_M) & ~tall
    low &= box_mean(low, 3) * 7 <= WIDE_M / cell + 0.3        # a strip has so many of the seven cells across it
    rows, cols = np.nonzero(low)
    low[rows, cols] = ~taken(lidar.w + (cols + 0.5) * cell, lidar.n - (rows + 0.5) * cell)
    out = []
    for cells in _groups(low):
        if len(cells) < SHORT_M / cell or (lidar.leafy[cells[:, 0], cells[:, 1]] >= LEAFY).mean() < LEAFY_SHARE:
            continue
        found, used = [], 0
        for piece in _pieces(cells, cell):
            # A short piece lies as the hedge does for some way on both sides of it.
            axis = _axis(cells[np.hypot(*(cells - piece.mean(axis=0)).T) * cell <= PIECE_M])
            long, wide = _extent(piece, axis, cell), _extent(piece, axis[::-1] * (1, -1), cell)
            high = h[piece[:, 0], piece[:, 1]]
            if wide <= WIDE_M and long >= 0.8 * wide and len(piece) * cell ** 2 >= FULL * long * wide and high.std() <= EVEN_M:
                used += len(piece)
                row, col = piece.mean(axis=0) + 0.5
                found.append(Hedge(float(lidar.w + col * cell), float(lidar.n - row * cell), (float(axis[1]), float(-axis[0])), long,
                                   max(wide - EDGE_M, THIN_M), float(np.median(high))))
        if sum(f.long for f in found) >= SHORT_M and used >= MOSTLY * len(cells) and _runs_on(found) >= MOSTLY:
            out.append(found)
    return _joined(out, lambda east, north: (h[lidar.index(east, north)] >= LOW_M) & ~taken(east, north))


def _joined(parts: list, covered) -> list[Hedge]:
    """The hedges long enough to be sure of. Parts in one line with something higher all the way between them, `covered`, are one hedge that
    goes on under trees."""
    ends = [(np.array([h.east, h.north]) + np.array(h.along) * (side * h.long / 2), np.array(h.along) * side, h, i)
            for i, part in enumerate(parts) for h in part for side in (-1, 1)]
    near: dict = {}
    for k, (at, *_) in enumerate(ends):
        near.setdefault(tuple((at // GAP_M).astype(int)), []).append(k)
    owner, between = list(range(len(parts))), []

    def root(i: int) -> int:
        while owner[i] != i:
            i = owner[i]
        return i

    for k, (at, way, h, i) in enumerate(ends):
        x, y = (at // GAP_M).astype(int)
        for j in sorted(j for dx in (-1, 0, 1) for dy in (-1, 0, 1) for j in near.get((x + dx, y + dy), ()) if j > k):
            other, back, o, m = ends[j]
            gap = other - at
            far = float(np.hypot(*gap))
            if root(i) == root(m) or not 0 < far <= GAP_M:
                continue
            ways = [w for w, part in ((gap @ way, h), (-gap @ back, o)) if part.long > STUB * part.wide]      # a stub says nothing of where it goes
            if not ways or min(ways) < SAME_WAY * far:
                continue
            steps = at + gap * np.linspace(0.1, 0.9, max(3, int(far) + 1))[:, None]
            if covered(steps[:, 0], steps[:, 1]).mean() >= FULL:
                owner[root(i)] = root(m)
                middle = (at + other) / 2
                between.append((i, Hedge(float(middle[0]), float(middle[1]), tuple((gap / far).tolist()), far, (h.wide + o.wide) / 2, (h.height + o.height) / 2)))
    whole: dict = {}
    for i, part in enumerate(parts):
        whole.setdefault(root(i), []).extend(part)
    for i, h in between:
        whole[root(i)].append(h)
    return [h for hedge in whole.values() if sum(h.long for h in hedge) >= SHORTEST_M for h in hedge]


def _runs_on(found: list[Hedge]) -> float:
    """The share of the pieces that go the same way as the nearest other one; those of scrub lie all ways."""
    if len(found) < 2:
        return 1.0
    at, way = np.array([(f.east, f.north) for f in found]), np.array([f.along for f in found])
    away = np.hypot(*(at[:, None] - at[None]).transpose(2, 0, 1)) + np.eye(len(found)) * 1e9
    return float((np.abs((way * way[np.argmin(away, axis=1)]).sum(axis=1)) > SAME_WAY).mean())


def draw(mesh, hedge: Hedge, origin, ground) -> None:
    """A clipped hedge: a body with an uneven top, and leaves standing out of its sides. `ground(east, north)` is the height there."""
    b = Builder(mesh)
    along = np.array(hedge.along)
    out = np.array([along[1], -along[0]])
    half = hedge.long / 2 + 0.3                                 # into the next piece
    steps = max(1, round(2 * half / STEP_M))
    key = int(hedge.east * 10), int(hedge.north * 10)
    at = np.array([hedge.east, hedge.north]) + along * np.linspace(-half, half, steps + 1)[:, None]
    foot = ground(at[:, 0], at[:, 1])
    at = at - origin
    wide = np.array([hedge.wide / 2 * (0.92 + 0.16 * chance(*key, k, 1)) for k in range(steps + 1)])
    top = foot + hedge.height * np.array([0.95 + 0.1 * chance(*key, k, 2) for k in range(steps + 1)])
    for side in (1.0, -1.0):
        face, rim = out * side, at + out * (side * wide)[:, None]
        for k in range(steps):
            shade = 0.9 + 0.2 * chance(*key, k, 3 + int(side))
            rgb = tuple(int(v * shade) for v in BODY)
            b.face([b.p(rim[k], foot[k] - 0.3), b.p(rim[k + 1], foot[k + 1] - 0.3), b.p(rim[k + 1], top[k + 1]), b.p(rim[k], top[k])],
                   [(0, 1, 2), (0, 2, 3)], rgb, (face[0], 0.0, -face[1]))
            b.face([b.p(rim[k], top[k]), b.p(rim[k + 1], top[k + 1]), b.p(at[k + 1], top[k + 1] + 0.08), b.p(at[k], top[k] + 0.08)],
                   [(0, 1, 2), (0, 2, 3)], tuple(min(int(v * 1.25), 255) for v in rgb), (0.0, 1.0, 0.0))
        for k in range(int(2 * half * LEAVES)):
            u, v, w = (chance(*key, k, salt + int(side)) for salt in (11, 21, 31))
            i = min(int(u * steps), steps - 1)
            t = u * steps - i
            y = foot[i] + 0.15 + (top[i] - foot[i] - 0.1) * v
            spot = at[i] + (at[i + 1] - at[i]) * t + face * (max(wide[i], wide[i + 1]) + 0.02)
            broad, tall = along * (0.18 + 0.1 * w), 0.34 + 0.16 * u
            rgb = tuple(int(c * (0.82 + 0.34 * v)) for c in LEAF[w < 0.5])
            b.face([b.p(spot, y), b.p(spot + broad + face * 0.07, y + tall * 0.45), b.p(spot + face * 0.03, y + tall), b.p(spot - broad + face * 0.07, y + tall * 0.45)],
                   [(0, 1, 2), (0, 2, 3)], rgb, (face[0], 0.0, -face[1]))

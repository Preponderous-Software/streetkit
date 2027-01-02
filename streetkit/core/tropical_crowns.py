"""The crowns of a tropical coast, whole, from the lidar's grid. The top of a broad crown is so dense that most pulses come
back from it once, as from a roof, and lumpy enough to have several high points. So a cell is canopy by the leaves around it
and not by its own, and high points with only a shallow dip between them are one tree."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .trees import LEAFY, MIN_HEIGHT

LEAFY_REACH, LEAFY_ROUND = 4, 0.10      # cells each way, and the share of split returns among them that says leaves
ROUGH_M = 0.12                          # a cell with no leaves of its own stands this far off its neighbours' mean; a roof does not
DIP_M, DIP_SHARE = 1.0, 0.10            # a dip deeper than this, or than this share of the lower top's height, parts two trees
CLIFF_SHARE = 0.72                      # under this share of the height of a tree it is another's crown
LONG, FEWEST_TO_CUT = 1.7, 50           # a crown this many times as long as it is wide is several trees, unless it has hardly any cells
WIDEST_M = 15.0                         # the radius of a large monkeypod
FEWEST_CELLS = 6
COVERED = 1.1                           # a lower and smaller crown with its middle inside this share of another's radius is part of it
NEIGHBOURS = ((0, 1), (1, 0), (1, 1), (1, -1))


@dataclass(frozen=True)
class Crown:
    east: float
    north: float
    height: float
    radius: float           # of the circle with as many cells
    cells: np.ndarray       # east and north of each


def box_mean(a: np.ndarray, reach: int) -> np.ndarray:
    size = 2 * reach + 1
    c = np.pad(a.astype(np.float64), ((reach + 1, reach), (reach + 1, reach))).cumsum(axis=0).cumsum(axis=1)
    return (c[size:, size:] - c[:-size, size:] - c[size:, :-size] + c[:-size, :-size]) / size ** 2


def canopy(lidar, built, lowest: float = MIN_HEIGHT) -> np.ndarray:
    """The height of every cell that is a tree's, 0 elsewhere. `built(east, north)` masks out roofs."""
    h = lidar.height
    rough = np.abs(h - box_mean(h, 1)) >= ROUGH_M
    found = (h >= lowest) & ((lidar.leafy >= LEAFY) | ((box_mean(lidar.leafy, LEAFY_REACH) >= LEAFY_ROUND) & (rough | (box_mean(rough, 1) > 0.4))))
    for _ in range(3):                                   # the holes that are left in a dense crown
        found |= (h >= lowest) & (box_mean(found, 1) > 0.5)
    rows, cols = np.nonzero(found)
    found[rows, cols] = ~built(lidar.w + (cols + 0.5) * lidar.cell, lidar.n - (rows + 0.5) * lidar.cell)
    return np.where(found, h, 0.0)


def shifted(a: np.ndarray, dr: int, dc: int) -> tuple:
    """A view of a grid and one of its neighbours that way."""
    rows, cols = a.shape
    return a[:rows - dr, max(-dc, 0):cols - max(dc, 0)], a[dr:, max(dc, 0):cols + min(dc, 0)]


def _basins(h: np.ndarray) -> np.ndarray:
    """For each cell the number of the top that a climb from it ends on."""
    up = np.arange(h.size).reshape(h.shape)
    best = h.copy()
    at = up.copy()
    for dr, dc in NEIGHBOURS:
        for turn in (0, 1):
            here, there = shifted(h, dr, dc)[::-1 if turn else 1]
            b, t = shifted(best, dr, dc)[turn], shifted(up, dr, dc)[turn]
            other = shifted(at, dr, dc)[1 - turn]
            higher = (there > b) & (here > 0) & (there * CLIFF_SHARE <= here)
            b[higher], t[higher] = there[higher], other[higher]
    up = up.ravel()
    while True:
        further = up[up]
        if (further == up).all():
            return up.reshape(h.shape)
        up = further


def _joined(h: np.ndarray, basin: np.ndarray) -> np.ndarray:
    """The basins with no real dip between them made one, the shallowest dips first."""
    lows, pairs = [], []
    for dr, dc in NEIGHBOURS:
        (a, b), (p, q) = shifted(h, dr, dc), shifted(basin, dr, dc)
        edge = (a > 0) & (b > 0) & (p != q)
        lows.append(np.minimum(a, b)[edge])
        pairs.append(np.sort(np.column_stack([p[edge], q[edge]]), axis=1))
    low, pair = np.concatenate(lows), np.concatenate(pairs)
    order = np.argsort(-low, kind="stable")
    top = h.ravel()
    parent: dict = {}

    def root(i: int) -> int:
        while (p := parent.get(i, i)) != i:
            parent[i] = parent.get(p, p)
            i = p
        return i

    for saddle, (p, q) in zip(low[order].tolist(), pair[order].tolist()):
        p, q = root(p), root(q)
        if p == q:
            continue
        p, q = (p, q) if top[p] >= top[q] else (q, p)
        if top[q] - saddle <= max(DIP_M, DIP_SHARE * top[q]) and top[q] >= CLIFF_SHARE * top[p]:
            parent[q] = p
    names, inverse = np.unique(basin, return_inverse=True)
    return np.array([root(int(i)) for i in names])[inverse].reshape(basin.shape)


def _parts(cells: np.ndarray, widest: float) -> list:
    """A long or a huge crown cut in two across its length, and again until each part is round and no wider than a tree."""
    along, across = np.linalg.eigh(np.cov(cells.T))
    long = along[1] * 4 * np.pi / len(cells)           # 1 for a circle, and for an ellipse its length over its width
    if (long < LONG or len(cells) < 2 * FEWEST_TO_CUT) and len(cells) <= np.pi * widest ** 2:
        return [cells]
    side = (cells - cells.mean(axis=0)) @ across[:, 1] > 0
    return _parts(cells[side], widest) + _parts(cells[~side], widest)


def crowns(lidar, built) -> list[Crown]:
    """Every crown the survey saw, over every grid of the area."""
    return [c for chunk in getattr(lidar, "chunks", [lidar]) for c in _standing(_crowns(chunk, canopy(chunk, built)))]


def _crowns(lidar, h: np.ndarray) -> list[Crown]:
    tree = _joined(h, _basins(h))
    rows, cols = np.nonzero(h > 0)
    order = np.argsort(tree[rows, cols], kind="stable")
    at = np.column_stack([rows, cols])[order]
    starts = np.flatnonzero(np.diff(tree[at[:, 0], at[:, 1]])) + 1
    out = []
    for whole in np.split(at, starts) if len(at) else ():
        if len(whole) < FEWEST_CELLS:
            continue
        for part in _parts(whole, WIDEST_M / lidar.cell):
            height = float(h[part[:, 0], part[:, 1]].max())
            cells = np.column_stack([lidar.w + (part[:, 1] + 0.5) * lidar.cell, lidar.n - (part[:, 0] + 0.5) * lidar.cell])
            east, north = cells.mean(axis=0)
            out.append(Crown(float(east), float(north), height, float(np.sqrt(len(part) / np.pi) * lidar.cell), cells))
    return out


def _standing(found: list[Crown]) -> list[Crown]:
    """Without the scraps at the rim of a higher and wider crown."""
    near: dict = {}
    square = lambda v: int(v // WIDEST_M)
    out = []
    for c in sorted(found, key=lambda c: -c.radius):
        at = square(c.east), square(c.north)
        others = (o for dx in (-1, 0, 1) for dy in (-1, 0, 1) for o in near.get((at[0] + dx, at[1] + dy), ()))
        if any(o.height >= c.height and np.hypot(o.east - c.east, o.north - c.north) < COVERED * o.radius for o in others):
            continue
        near.setdefault(at, []).append(c)
        out.append(c)
    return out

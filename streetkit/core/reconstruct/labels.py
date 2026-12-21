"""Which plane each point, and then each cell of the footprint, belongs to."""

from __future__ import annotations

import numpy as np

from ..mesh import points_in_ring
from .components import components, dilate
from .grid import Grid
from .plane import Plane

ASSIGN_TOLERANCE = 0.3   # metres: wider than detection, so points at ridges and eaves still land on a plane
REACH = 3                # cells beyond a plane's own points where it may claim more
SMALLEST_FACE = 32       # cells (2 m2 at 0.25 m); smaller patches join their neighbour
SLIVER_WIDTH = 2         # cells: a patch that vanishes when shrunk this far is a strip along an edge, not a face


def assign_points(grid: Grid, east, north, height, planes: list[Plane], members: list[np.ndarray]) -> np.ndarray:
    """The plane index of every point (-1 for none): the closest plane in height, among those with points nearby."""
    row, col = grid.locate(east, north)
    cost = np.full((len(east), max(len(planes), 1)), np.inf)
    for k, (plane, own) in enumerate(zip(planes, members)):
        occupied = np.zeros((grid.rows, grid.cols), dtype=bool)
        occupied[row[own], col[own]] = True
        near = dilate(occupied, REACH)[row, col]
        miss = np.abs(plane.height(east, north) - height)
        cost[:, k] = np.where(near & (miss < ASSIGN_TOLERANCE), miss, np.inf)
    best = cost.argmin(axis=1)
    return np.where(np.isfinite(cost[np.arange(len(east)), best]), best, -1)


def label_cells(grid: Grid, ring: np.ndarray, east, north, point_label: np.ndarray, count: int) -> np.ndarray | None:
    """A plane index for every cell centre inside the footprint and -1 outside it. Cells take their points' majority
    plane; cells without a point take their nearest neighbour's. None when no point belongs to a plane."""
    ce, cn = grid.centres()
    inside = points_in_ring(ce.ravel(), cn.ravel(), ring).reshape(ce.shape)
    row, col = grid.locate(east, north)
    labelled = point_label >= 0
    if not labelled.any():
        return None
    votes = np.zeros((grid.rows, grid.cols, count))
    np.add.at(votes, (row[labelled], col[labelled], point_label[labelled]), 1)
    cells = np.where(votes.sum(axis=2) > 0, votes.argmax(axis=2), -2)
    cells = _fill(np.where(inside, cells, -1))
    return _absorb_slivers(cells)


def _fill(cells: np.ndarray) -> np.ndarray:
    """Cells marked -2 (no point) take a labelled neighbour's plane, ring after ring."""
    cells = cells.copy()
    while (cells == -2).any():
        before = (cells == -2).sum()
        for shifted in _neighbours(cells):
            empty = cells == -2
            cells[empty & (shifted >= 0)] = shifted[empty & (shifted >= 0)]
        if (cells == -2).sum() == before:
            break
    cells[cells == -2] = -1
    return cells


def _neighbours(cells: np.ndarray):
    for axis, step in ((0, 1), (0, -1), (1, 1), (1, -1)):
        shifted = np.full_like(cells, -1)
        src, dst = (slice(None, -1), slice(1, None)) if step == 1 else (slice(1, None), slice(None, -1))
        index = lambda s: (s, slice(None)) if axis == 0 else (slice(None), s)
        shifted[index(dst)] = cells[index(src)]
        yield shifted


def _absorb_slivers(cells: np.ndarray) -> np.ndarray:
    """Patches that are small or only a strip wide join the plane they touch most, smallest first."""
    cells = cells.copy()
    region = components(cells)
    patches = sorted((region == r for r in range(region.max() + 1)), key=lambda p: p.sum())
    for patch in patches:
        if patch.sum() >= SMALLEST_FACE and (~dilate(~patch, SLIVER_WIDTH) & patch).any():
            continue
        around = cells[dilate(patch) & ~patch]
        around = around[around >= 0]
        if len(around):
            cells[patch] = np.bincount(around).argmax()
    return cells

"""Roof reconstruction for one footprint."""

from __future__ import annotations

from typing import Callable

import numpy as np

from ..lidar import edge_distance
from ..mesh import clean_ring, points_in_ring, signed_area
from . import labels, outline
from .detect import MIN_POINTS, level_if_flat, detect_planes
from .grid import Grid
from .model import RoofModel
from .plane import fit_plane
from .score import Score

MARGIN = 0.5            # metres beyond the footprint whose points still count: eaves overhang the wall
MIN_HEIGHT = 1.8        # metres above the ground below which a point is a car, a fence or a bush
MIN_DENSITY = 2.0       # points per square metre of footprint below which the survey did not see a roof
DETECT_CELL = 0.5       # metres, for normals and plane support
FACE_CELL = 0.25        # metres, for the raster the faces are cut from
IMPROVEMENT = 0.02      # metres of rmse a roof must gain over the caller's own to replace it
COVERAGE = 0.5          # share of the points that must lie on some plane


def reconstruct_roof(ring: np.ndarray, east, north, height,
                     baseline: Callable[[np.ndarray, np.ndarray], np.ndarray] | None = None) -> RoofModel | None:
    """The roof of a footprint (a ring in metres) from lidar points (east, north, height above the ground),
    or None when the points do not describe one, or `baseline` (the roof the caller already has: a function from
    east, north to a height) explains them as well, to within IMPROVEMENT."""
    ring = clean_ring(ring)
    east, north, height = (np.asarray(v, float) for v in (east, north, height))
    near = (height >= MIN_HEIGHT) & (points_in_ring(east, north, ring) | (edge_distance(east, north, ring) < MARGIN))
    east, north, height = east[near], north[near], height[near]
    if len(east) < max(MIN_POINTS, MIN_DENSITY * abs(signed_area(ring))):
        return None
    planes, point_plane = _planes(Grid.over(ring, DETECT_CELL, MARGIN), east, north, height)
    if not planes or np.mean(point_plane >= 0) < COVERAGE:
        return None
    grid = Grid.over(ring, FACE_CELL)
    cells = labels.label_cells(grid, ring, east, north, point_plane, len(planes))
    if cells is None:
        return None
    traced = outline.trace(cells, grid, ring)
    roof = RoofModel.build(planes, traced.faces, traced.seams, grid, cells)
    return roof if roof.faces and _no_worse(roof, ring, east, north, height, baseline) else None


def _planes(grid: Grid, east, north, height):
    """Detected planes refitted on every point that lands on them, and the plane of each point (-1 for none)."""
    planes, members = detect_planes(grid, east, north, height)
    if not planes:
        return [], np.array([])
    assigned = labels.assign_points(grid, east, north, height, planes, members)
    members = [np.flatnonzero(assigned == k) for k in range(len(planes))]
    kept = [(p, m) for p, m in zip(planes, members) if len(m) >= MIN_POINTS]
    planes = [level_if_flat(fit_plane(east[m], north[m], height[m]), m, east, north, height) for _, m in kept]
    members = [m for _, m in kept]
    return planes, labels.assign_points(grid, east, north, height, planes, members)


def _no_worse(roof: RoofModel, ring, east, north, height, baseline) -> bool:
    on_roof = points_in_ring(east, north, ring)
    e, n, h = east[on_roof], north[on_roof], height[on_roof]
    mine = roof.height_at(e, n)
    covered = ~np.isnan(mine)
    if covered.mean() < COVERAGE:
        return False
    if baseline is None:
        return True
    theirs = baseline(e[covered], n[covered])
    usable = ~np.isnan(theirs)
    return Score.of(mine[covered][usable], h[covered][usable]).capped + IMPROVEMENT <= Score.of(theirs[usable], h[covered][usable]).capped

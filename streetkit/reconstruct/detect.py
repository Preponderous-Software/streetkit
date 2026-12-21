"""Roof planes from points: sequential RANSAC seeded and checked by local surface normals.

Each round picks planes from the best-looking neighbourhoods (the ones whose points are flat), keeps the one that
the most remaining points agree with in height and in normal, narrows it to its largest connected patch, and takes
those points out. Planes that turn out to be the same sheet are merged afterwards."""

from __future__ import annotations

import numpy as np

from .components import components, dilate
from .grid import Grid
from .normals import cell_normals
from .plane import Plane, fit_plane

TOLERANCE = 0.15        # metres a point may sit off a plane and still belong to it
MIN_POINTS = 20         # a plane with fewer points is a chimney, a vent or noise
TRIALS = 60             # seeds tried per plane
MAX_PLANES = 24
MAX_SLOPE = 70.0        # degrees; steeper sheets are walls, not roofs
NORMAL_AGREE = 25.0     # degrees between a point's local normal and its plane's
MERGE_ANGLE = 8.0       # degrees
MERGE_OFFSET = 0.25     # metres
FLAT_SNAP = 3.0         # degrees under which a plane is made level
GIVE_UP = 3             # rounds in a row without a plane


def detect_planes(grid: Grid, east, north, height, seed: int = 0) -> tuple[list[Plane], list[np.ndarray]]:
    """Planes and, for each, the indices of the points that sit on it."""
    normals = cell_normals(grid, east, north, height)
    row, col = grid.locate(east, north)
    point_normal = normals.normal[row, col]
    cos_agree = np.cos(np.radians(NORMAL_AGREE))

    def inliers(plane: Plane, free: np.ndarray) -> np.ndarray:
        close = np.abs(plane.height(east, north) - height) < TOLERANCE
        with np.errstate(invalid="ignore"):
            aligned = np.isnan(point_normal[:, 0]) | (np.abs(point_normal @ plane.normal) > cos_agree)
        return free & close & aligned

    rng = np.random.default_rng(seed)
    free = np.ones(len(east), dtype=bool)
    found: list[tuple[Plane, np.ndarray]] = []
    failures = 0
    while len(found) < MAX_PLANES and failures < GIVE_UP and free.sum() >= MIN_POINTS:
        seeds = np.flatnonzero(free & ~np.isnan(point_normal[:, 0]))
        if len(seeds) == 0:
            break
        best, best_count = None, 0
        for s in rng.choice(seeds, min(TRIALS, len(seeds)), replace=False):
            plane = Plane.through(normals.centroid[row[s], col[s]], normals.normal[row[s], col[s]])
            if plane.slope_degrees > MAX_SLOPE:
                free[s] = False
                continue
            count = int(inliers(plane, free).sum())
            if count > best_count:
                best, best_count = plane, count
        members = None if best is None else _patch(grid, row, col, _refine(best, inliers, free, east, north, height))
        if members is None or len(members) < MIN_POINTS:
            failures += 1
            continue
        failures = 0
        found.append((fit_plane(east[members], north[members], height[members]), members))
        free[members] = False
    planes, members = _merge([p for p, _ in found], [m for _, m in found], east, north, height)
    return [level_if_flat(p, m, east, north, height) for p, m in zip(planes, members)], members


def _refine(plane: Plane, inliers, free: np.ndarray, east, north, height) -> np.ndarray:
    for _ in range(2):
        picked = inliers(plane, free)
        if picked.sum() < 3:
            break
        plane = fit_plane(east[picked], north[picked], height[picked])
    return inliers(plane, free)


def _patch(grid: Grid, row: np.ndarray, col: np.ndarray, picked: np.ndarray) -> np.ndarray | None:
    """Indices of the picked points in the largest connected patch of cells (gaps of one cell are bridged)."""
    index = np.flatnonzero(picked)
    if len(index) == 0:
        return None
    occupied = np.zeros((grid.rows, grid.cols), dtype=bool)
    occupied[row[index], col[index]] = True
    region = components(np.where(dilate(occupied), 0, -1))
    owner = region[row[index], col[index]]
    return index[owner == np.bincount(owner).argmax()]


def _merge(planes: list[Plane], members: list[np.ndarray], east, north, height):
    planes, members = list(planes), list(members)

    def same_sheet(i: int, j: int) -> bool:
        if planes[i].angle_to(planes[j]) > MERGE_ANGLE:
            return False
        for a, b in ((i, j), (j, i)):
            m = members[b]
            if np.mean(np.abs(planes[a].height(east[m], north[m]) - height[m])) > MERGE_OFFSET:
                return False
        return True

    merged = True
    while merged:
        merged = False
        for i in range(len(planes)):
            for j in range(i + 1, len(planes)):
                if same_sheet(i, j):
                    members[i] = np.concatenate([members[i], members[j]])
                    planes[i] = fit_plane(east[members[i]], north[members[i]], height[members[i]])
                    del planes[j], members[j]
                    merged = True
                    break
            if merged:
                break
    return planes, members


def level_if_flat(plane: Plane, members: np.ndarray, east, north, height) -> Plane:
    """Near-level planes are measurement noise on a flat roof: make them exactly level."""
    if plane.slope_degrees < FLAT_SNAP:
        return Plane(0.0, 0.0, float(np.mean(height[members])))
    return plane

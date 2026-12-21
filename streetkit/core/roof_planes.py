"""Plane roofs in the build: a footprint's roof from the lidar points where that beats the roof fitted to the grid.

The grid roof (buildings.py) is the baseline. The plane roof (reconstruct/) replaces it only when it explains the
points better by the margin docs/ROOFS.md calls guarded, so a roof the points cannot support keeps today's shape."""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from . import buildings as B
from .lidar import Lidar, edge_distance
from .mesh import clean_ring, points_in_ring
from .reconstruct import reconstruct_roof
from .roof_points import RoofPoints

REACH = 0.5          # metres beyond the footprint whose points still count: eaves overhang the wall
MIN_EAVE = 2.5       # metres: the lowest a wall under a plane roof stands


def plan_height_at(plan: B.Plan, east: np.ndarray, north: np.ndarray) -> np.ndarray:
    """Height above the ground of the roof a plan draws, at points in the plan's local frame."""
    if plan.style in ("gable", "hip") and plan.rects:
        rise = B.roof_shape(plan.rects, plan.angle, np.zeros(2), plan.pitch, plan.style, east, north)
        height = plan.eave + np.nan_to_num(rise, nan=0.0)
    elif plan.style == "skeleton":
        height = plan.eave + plan.pitch * np.minimum(edge_distance(east, north, plan.ring), _skeleton_depth(plan.ring))
    else:
        height = np.full(east.shape, plan.eave)
    for corners, top in plan.steps:
        height = np.where(points_in_ring(east, north, clean_ring(corners)), np.maximum(height, top), height)
    return height


def _skeleton_depth(ring: np.ndarray) -> float:
    return next((d for d in (3.0, 2.4, 1.8, 1.2, 0.8) if B.inset_ring(ring, d) is not None), 0.0)


def with_plane_roof(plan: B.Plan, ring_utm: np.ndarray, origin: np.ndarray, points: RoofPoints, lidar: Lidar) -> B.Plan:
    """The plan with a plane roof where the points support one that beats the plan's own roof, else the plan.
    Points under trees are left out, as they are when the grid roof is read."""
    if plan.holes:   # a courtyard: the faces cover the whole footprint
        return plan
    east, north, height = points.near(ring_utm, REACH)
    clear = lidar.sample(east, north)[1] < B.LEAFY
    east, north, height = east[clear] - origin[0], north[clear] - origin[1], height[clear]
    roof = reconstruct_roof(plan.ring, east, north, height, baseline=lambda e, n: plan_height_at(plan, e, n))
    if roof is None:
        return plan
    at_wall = roof.height_at(*ring_points(plan.ring))
    eave = float(np.nanmin(at_wall)) if not np.isnan(at_wall).all() else plan.eave
    return replace(plan, roof=roof, eave=max(eave, MIN_EAVE), steps=[], towers=[])


def ring_points(ring: np.ndarray, spacing: float = 0.5) -> tuple[np.ndarray, np.ndarray]:
    """Points along a ring's edges, `spacing` apart."""
    out = []
    for a, b in zip(ring, np.roll(ring, -1, axis=0)):
        t = np.linspace(0, 1, max(2, int(np.linalg.norm(b - a) / spacing)))[:, None]
        out.append(a + (b - a) * t)
    edge = np.concatenate(out)
    return edge[:, 0], edge[:, 1]

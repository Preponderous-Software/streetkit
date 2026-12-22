"""The paved lanes of an island village ("style": "cyclades"): pale stone with a darker kerb along each side, and on
steps and steep ground flat treads with risers instead of a ramp. Pure: the ground arrives as a function."""

from __future__ import annotations

import numpy as np

from .mesh import ribbon_stations

LANE = (228, 224, 214)
KERB = (158, 150, 138)
TREAD = (222, 217, 206)
RISER = (172, 164, 152)
KERB_WIDTH = 0.22
STEEP = 0.2                   # rise over run past which a footway is drawn as stairs
TREAD_M = 0.7
LIFT = 0.22


def lane_faces(line: np.ndarray, width: float, stairs: bool, ground):
    """Yields (corners, rgb) for one way: each corner is (east, north, height), counter-clockwise from above.
    `line` is (N, 2) east, north, and `ground(east, north)` the height of arrays of points."""
    stations = ribbon_stations(line, TREAD_M if stairs or _steepest(line, ground) > STEEP else 2.0)
    if stations is None:
        return
    pts, side = stations
    height = ground(pts[:, 0], pts[:, 1])
    half = side * (width / 2)
    kerb = side * (width / 2 + KERB_WIDTH)
    for i in range(len(pts) - 1):
        j = i + 1
        run = float(np.linalg.norm(pts[j] - pts[i]))
        step = stairs or abs(height[j] - height[i]) > STEEP * run
        y0, y1 = (max(height[i], height[j]),) * 2 if step else (height[i], height[j])
        yield _strip(pts, half, -half, i, y0 + LIFT, y1 + LIFT), TREAD if step else LANE
        for outer, inner in ((kerb, half), (-half, -kerb)):
            yield _strip(pts, outer, inner, i, y0 + LIFT + 0.03, y1 + LIFT + 0.03), KERB
        if step:                                                       # the face under the tread, at its downhill end
            end = i if height[i] <= height[j] else j
            a, b = pts[end] + half[end], pts[end] - half[end]
            if end == j:
                a, b = b, a
            foot, top = min(height[i], height[j]) + LIFT - 0.05, y0 + LIFT
            if top - foot > 0.08:
                yield [(*a, foot), (*b, foot), (*b, top), (*a, top)], RISER


def _strip(pts, left, right, i: int, y0: float, y1: float) -> list:
    j = i + 1
    return [(*(pts[i] + left[i]), y0), (*(pts[i] + right[i]), y0), (*(pts[j] + right[j]), y1), (*(pts[j] + left[j]), y1)]


def _steepest(line: np.ndarray, ground) -> float:
    height = ground(line[:, 0], line[:, 1])
    run = np.linalg.norm(np.diff(line, axis=0), axis=1)
    return float(np.max(np.abs(np.diff(height)) / np.maximum(run, 1.0), initial=0.0))

"""A roof as planar faces with vertical steps between faces of different height."""

from __future__ import annotations

from dataclasses import dataclass

import mapbox_earcut
import numpy as np

from ..mesh import Mesh, points_in_ring, signed_area
from .grid import Grid
from .outline import Seam
from .plane import Plane

FLUSH = 0.05   # metres: faces this close along a seam need no step between them


@dataclass(frozen=True)
class Face:
    plane: Plane
    polygon: list   # [outer ring, *holes], (N, 2) east, north

    def contains(self, east: np.ndarray, north: np.ndarray) -> np.ndarray:
        inside = points_in_ring(east, north, self.polygon[0])
        for hole in self.polygon[1:]:
            inside &= ~points_in_ring(east, north, hole)
        return inside

    def triangles(self) -> tuple[np.ndarray, list]:
        """(east, north, height) of the face's vertices and counter-clockwise triangles over them."""
        flat = np.concatenate(self.polygon)
        ends = np.cumsum([len(r) for r in self.polygon]).astype(np.uint32)
        index = mapbox_earcut.triangulate_float64(np.ascontiguousarray(flat), ends)
        tris = [tuple(int(v) for v in index[i:i + 3]) for i in range(0, len(index), 3)]
        tris = [t if signed_area(flat[list(t)]) > 0 else (t[0], t[2], t[1]) for t in tris]
        return np.column_stack([flat, self.plane.height(flat[:, 0], flat[:, 1])]), tris


@dataclass(frozen=True)
class Step:
    """Where two faces of a roof meet at different heights: a polyline with a plane on each side."""
    points: np.ndarray
    left: Plane
    right: Plane


@dataclass(frozen=True)
class RoofModel:
    faces: list
    steps: list
    grid: Grid
    cells: np.ndarray    # the plane index of each grid cell, for points no face polygon happens to cover
    planes: list

    @staticmethod
    def build(planes: list[Plane], faces: dict, seams: list[Seam], grid: Grid, cells: np.ndarray) -> "RoofModel":
        made = [Face(planes[k], polygon) for k, polygons in sorted(faces.items()) for polygon in polygons]
        steps = [Step(s.points, planes[s.left], planes[s.right]) for s in seams if s.left != s.right]
        return RoofModel(made, steps, grid, cells, planes)

    @property
    def face_count(self) -> int:
        return len(self.faces)

    def height_at(self, east: np.ndarray, north: np.ndarray) -> np.ndarray:
        """Height above the ground of the roof at each point; NaN where the roof has none."""
        east, north = np.asarray(east, float), np.asarray(north, float)
        out = np.full(east.shape, np.nan)
        for face in self.faces:
            todo = np.isnan(out)
            if todo.any():
                hit = todo.copy()
                hit[todo] = face.contains(east[todo], north[todo])
                out[hit] = face.plane.height(east[hit], north[hit])
        row, col = self.grid.locate(east, north)
        label = self.cells[row, col]
        missed = np.isnan(out) & (label >= 0)
        for k in np.unique(label[missed]):
            pick = missed & (label == k)
            out[pick] = self.planes[k].height(east[pick], north[pick])
        return out

    def add_to(self, mesh: Mesh, base: float, roof_rgb, wall_rgb) -> None:
        """Draws the roof into a mesh with `base` as the height of the ground. Mesh axes are (east, up, south)."""
        for face in self.faces:
            xyz, tris = face.triangles()
            mesh.face(_to_mesh(xyz, base), tris, roof_rgb)
        for step in self.steps:
            for a, b in zip(step.points, step.points[1:]):
                self._wall(mesh, a, b, step, base, wall_rgb)

    @staticmethod
    def _wall(mesh: Mesh, a, b, step: Step, base: float, rgb) -> None:
        left = step.left.height(np.array([a[0], b[0]]), np.array([a[1], b[1]]))
        right = step.right.height(np.array([a[0], b[0]]), np.array([a[1], b[1]]))
        if np.abs(left - right).max() < FLUSH:
            return
        left_is_low = left.sum() < right.sum()
        low, high = (left, right) if left_is_low else (right, left)
        xyz = np.array([[*a, low[0]], [*b, low[1]], [*b, high[1]], [*a, high[0]]])
        tris = [(0, 1, 2), (0, 2, 3)]
        if high[1] - low[1] < FLUSH:
            tris = [(0, 1, 3)]
        elif high[0] - low[0] < FLUSH:
            tris = [(0, 1, 2)]
        along = b - a
        toward_low = np.array([-along[1], along[0]]) * (1 if left_is_low else -1)
        p = _to_mesh(xyz, base)
        normal = np.cross(p[tris[0][1]] - p[tris[0][0]], p[tris[0][2]] - p[tris[0][0]])
        if normal @ np.array([toward_low[0], 0.0, -toward_low[1]]) < 0:
            tris = [(t[0], t[2], t[1]) for t in tris]
        mesh.face(p, tris, rgb)


def _to_mesh(xyz: np.ndarray, base: float) -> np.ndarray:
    return np.column_stack([xyz[:, 0], base + xyz[:, 2], -xyz[:, 1]])

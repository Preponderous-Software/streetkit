"""What the road drawing produces: flat or upright convex polygons in projected metres. The tile planner turns them
into mesh faces in a tile's own frame, so nothing here knows about tiles."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Face:
    kind: str              # the tile mesh it goes to: "roads" or "paths"
    points: np.ndarray     # (n, 3): east, north, height above the datum
    facing: tuple          # (east, north, up): the way the visible side looks
    rgb: tuple


MAX_EDGE = 3.0      # metres: the longest side of a triangle drawn on the terrain
UP = (0.0, 0.0, 1.0)
DOWN = (0.0, 0.0, -1.0)


class Faces:
    """Collects faces. `ground` maps arrays of (east, north) to heights above the datum; a deck replaces it for a
    bridge so that everything drawn on the bridge rides on it."""

    def __init__(self, ground):
        self.ground = ground
        self.base = ground
        self.items: list[Face] = []

    def heights(self, points: np.ndarray, lift: float = 0.0) -> np.ndarray:
        pts = np.asarray(points, dtype=np.float64)
        return self.base(pts[:, 0], pts[:, 1]) + lift

    def flat(self, points, lift: float, rgb, kind: str = "roads", facing: tuple = UP) -> None:
        """A polygon lying `lift` metres above the surface in use."""
        pts = np.asarray(points, dtype=np.float64)
        if len(pts) >= 3:
            self.items.append(Face(kind, np.column_stack([pts, self.heights(pts, lift)]), facing, rgb))

    def fan(self, centre, ring, lift: float, rgb, kind: str = "roads") -> None:
        """A star-shaped polygon about `centre`, as triangles cut small enough that the terrain cannot poke through."""
        for a, b in zip(ring, ring[1:] + ring[:1]):
            self._triangle(np.array([centre, a, b], dtype=np.float64), lift, rgb, kind)

    def _triangle(self, tri: np.ndarray, lift: float, rgb, kind: str) -> None:
        u, v = tri[1] - tri[0], tri[2] - tri[0]
        if abs(u[0] * v[1] - u[1] * v[0]) < 1e-6:
            return
        edges = [np.linalg.norm(tri[i] - tri[i - 1]) for i in range(3)]
        if max(edges) <= MAX_EDGE:
            self.flat(tri, lift, rgb, kind)
            return
        mid = [(tri[i] + tri[(i + 1) % 3]) / 2 for i in range(3)]
        for corner in ([tri[0], mid[0], mid[2]], [mid[0], tri[1], mid[1]], [mid[2], mid[1], tri[2]], [mid[0], mid[1], mid[2]]):
            self._triangle(np.array(corner), lift, rgb, kind)

    def wall(self, a, b, bottom: float, top: float, rgb, facing2d, kind: str = "roads", relative_to_base: bool = True) -> None:
        """An upright face along a to b, from `bottom` to `top` metres above the surface in use, looking along facing2d."""
        ends = np.array([a, b], dtype=np.float64)
        base = self.heights(ends) if relative_to_base else np.zeros(2)
        pts = np.array([[*ends[0], base[0] + bottom], [*ends[1], base[1] + bottom],
                        [*ends[1], base[1] + top], [*ends[0], base[0] + top]])
        self.items.append(Face(kind, pts, (float(facing2d[0]), float(facing2d[1]), 0.0), rgb))

    def raw(self, points3d, facing, rgb, kind: str = "roads") -> None:
        """A face whose heights are already absolute, such as a pier from the ground to a deck."""
        self.items.append(Face(kind, np.asarray(points3d, dtype=np.float64), facing, rgb))

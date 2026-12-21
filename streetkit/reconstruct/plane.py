"""A plane over the map: height = a * east + b * north + c."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Plane:
    a: float
    b: float
    c: float

    def height(self, east, north):
        return self.a * np.asarray(east) + self.b * np.asarray(north) + self.c

    @property
    def normal(self) -> np.ndarray:
        n = np.array([-self.a, -self.b, 1.0])
        return n / np.linalg.norm(n)

    @property
    def slope_degrees(self) -> float:
        return math.degrees(math.atan(math.hypot(self.a, self.b)))

    def angle_to(self, other: "Plane") -> float:
        """Degrees between the two planes' normals."""
        return math.degrees(math.acos(float(np.clip(self.normal @ other.normal, -1, 1))))

    @staticmethod
    def through(point: np.ndarray, normal: np.ndarray) -> "Plane":
        a, b = -normal[0] / normal[2], -normal[1] / normal[2]
        return Plane(float(a), float(b), float(point[2] - a * point[0] - b * point[1]))


def fit_plane(east: np.ndarray, north: np.ndarray, height: np.ndarray) -> Plane:
    """Least squares over heights. Coordinates are centred first so UTM-sized numbers do not cost precision."""
    e0, n0 = float(np.mean(east)), float(np.mean(north))
    design = np.column_stack([east - e0, north - n0, np.ones(len(east))])
    (a, b, c), *_ = np.linalg.lstsq(design, height, rcond=None)
    return Plane(float(a), float(b), float(c - a * e0 - b * n0))

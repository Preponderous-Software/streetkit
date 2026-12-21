"""How well a roof agrees with the points it was made from."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

CLOSE = 0.3   # metres
CAP = 1.5     # metres: beyond this a point is a chimney, a branch or a neighbour, whatever the roof does


@dataclass(frozen=True)
class Score:
    rmse: float
    capped: float    # rmse with each miss limited to CAP, so clutter cannot decide between two roofs
    close: float     # share of points within CLOSE of the roof
    points: int

    @staticmethod
    def of(roof_height: np.ndarray, height: np.ndarray) -> "Score":
        """Compares a roof's height at each point with the point's own."""
        miss = height - roof_height
        return Score(float(np.sqrt(np.mean(miss ** 2))), float(np.sqrt(np.mean(np.minimum(np.abs(miss), CAP) ** 2))), float(np.mean(np.abs(miss) < CLOSE)), len(miss))

"""How well a roof agrees with the points it was made from."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

CLOSE = 0.3   # metres


@dataclass(frozen=True)
class Score:
    rmse: float
    close: float     # share of points within CLOSE of the roof
    points: int

    @staticmethod
    def of(roof_height: np.ndarray, height: np.ndarray) -> "Score":
        """Compares a roof's height at each point with the point's own."""
        miss = height - roof_height
        return Score(float(np.sqrt(np.mean(miss ** 2))), float(np.mean(np.abs(miss) < CLOSE)), len(miss))

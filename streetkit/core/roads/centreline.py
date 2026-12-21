"""A road's centre line as stations, from which strips at any sideways offset and arc range are cut."""

from __future__ import annotations

import numpy as np

from ..mesh import ribbon_stations


class Centreline:
    """Offsets are metres to the left of the direction of travel along the line, so a negative one is to the right."""

    def __init__(self, line: np.ndarray, step: float = 2.0):
        stations = ribbon_stations(np.asarray(line, dtype=np.float64), step)
        self.valid = stations is not None
        if not self.valid:
            return
        self.points, self.side = stations
        self.arc = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(self.points, axis=0), axis=1))]
        self.length = float(self.arc[-1])

    def at(self, s: float, offset: float = 0.0) -> np.ndarray:
        s = min(max(s, 0.0), self.length)
        centre = np.array([np.interp(s, self.arc, self.points[:, k]) for k in (0, 1)])
        side = np.array([np.interp(s, self.arc, self.side[:, k]) for k in (0, 1)])
        return centre + side * offset

    def direction(self, s: float) -> np.ndarray:
        """Unit vector of travel at arc position s."""
        i = min(int(np.searchsorted(self.arc, s, side="right")) - 1, len(self.points) - 2)
        d = self.points[max(i, 0) + 1] - self.points[max(i, 0)]
        return d / np.linalg.norm(d)

    def strips(self, near: float, far: float, start: float = 0.0, end: float | None = None, across: float = 2.5):
        """Quads between two offsets over an arc range: (near at start, far at start, far at end, near at end).
        Each is about a station apart, and no wider than `across` so that the terrain cannot bulge through."""
        end = self.length if end is None else min(end, self.length)
        if end - start < 1e-3:
            return
        stops = np.r_[start, self.arc[(self.arc > start + 1e-3) & (self.arc < end - 1e-3)], end]
        pieces = max(1, int(np.ceil(abs(far - near) / across)))
        offsets = np.linspace(near, far, pieces + 1)
        for s0, s1 in zip(stops, stops[1:]):
            for o0, o1 in zip(offsets, offsets[1:]):
                yield self.at(s0, o0), self.at(s0, o1), self.at(s1, o1), self.at(s1, o0)

    def dashes(self, near: float, far: float, dash: float, gap: float, start: float = 0.0, end: float | None = None):
        """Strips for a dashed line, the first dash beginning at `start`."""
        end = self.length if end is None else end
        s = start
        while s < end - 1e-3:
            yield from self.strips(near, far, s, min(s + dash, end))
            s += dash + gap

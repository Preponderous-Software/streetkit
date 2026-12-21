"""Connected regions of a label raster."""

from __future__ import annotations

from collections import deque

import numpy as np


def components(labels: np.ndarray) -> np.ndarray:
    """A region id for every cell of equal, non-negative label touching along an edge; -1 where the label is
    negative. Ids count up from 0."""
    rows, cols = labels.shape
    out = np.full(labels.shape, -1, dtype=np.int64)
    next_id = 0
    for r0, c0 in zip(*np.nonzero((labels >= 0) & (out < 0))):
        if out[r0, c0] >= 0:
            continue
        out[r0, c0] = next_id
        queue = deque([(r0, c0)])
        while queue:
            r, c = queue.popleft()
            for rr, cc in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
                if 0 <= rr < rows and 0 <= cc < cols and out[rr, cc] < 0 and labels[rr, cc] == labels[r0, c0]:
                    out[rr, cc] = next_id
                    queue.append((rr, cc))
        next_id += 1
    return out


def dilate(mask: np.ndarray, steps: int = 1) -> np.ndarray:
    """The mask grown by `steps` cells in the four directions."""
    for _ in range(steps):
        grown = mask.copy()
        grown[1:] |= mask[:-1]
        grown[:-1] |= mask[1:]
        grown[:, 1:] |= mask[:, :-1]
        grown[:, :-1] |= mask[:, 1:]
        mask = grown
    return mask

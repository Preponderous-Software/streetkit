"""Real rock shapes: an opt-in for mountain areas, `"rock_surface": "lidar"` (docs/MOUNTAINS.md).

A bare-earth elevation model removes what its ground filter takes to be standing on the ground, and a thin sandstone
fin is exactly that: what is left of it is a rounded ridge. The lidar's highest-return grid still has it. Where OSM
maps rock, the height above ground that the lidar saw is put back onto the ground, so the terrain itself carries the
fin. It is still a height field: a face is as steep as one cell allows, and there are no overhangs or windows."""

from __future__ import annotations

import numpy as np

from .mesh import points_in_ring

SURFACES = ("", "lidar")
ROCK_NATURAL = ("bare_rock", "rock", "stone", "cliff")
IN_MIN = 2.0          # metres above ground that count as rock inside a mapped outline
NEAR_REACH = 4        # cells: outlines are drawn by hand, so rock this far outside one still counts...
NEAR_MIN = 6.0        # ...when it is this tall
LEAFY = 0.5           # share of split returns that says a juniper, not stone,
LEAFY_HEIGHT = 8.0    # as long as it is lower than this
NEAR_LEAFY = 0.3      # outside the outline the leaves are judged harder
RUN = 2               # cells: how far each way the smoothing runs along a face
TOOTH = 2             # cells: rock that stands out for less than 2 * TOOTH + 1 cells along every line is a tooth
SMOOTH = 0.8          # cells: width (sigma) of the blur that takes the single-return noise off faces and crests
SMOOTH_STEP = 8.0     # metres: cells this different in height hardly blur together, so a fin's edge stays an edge
LINES = ((0, 1), (1, 0), (1, 1), (1, -1), (1, 2), (2, 1), (1, -2), (2, -1))   # the ways a fin can run
PATH_CLEAR = 2.5      # metres either side of a walking way that stay as the ground, so no trail is walled off
WALKING = ("path", "footway", "steps", "track", "bridleway", "pedestrian", "service", "residential", "tertiary",
           "unclassified", "secondary", "cycleway")


def _around(a: np.ndarray) -> np.ndarray:
    """The eight neighbours of every cell, stacked; the border repeats."""
    p = np.pad(a, 1, mode="edge")
    h, w = a.shape
    return np.stack([p[1 + dy:1 + dy + h, 1 + dx:1 + dx + w] for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dx or dy])


def _grow(mask: np.ndarray, cells: int) -> np.ndarray:
    for _ in range(cells):
        mask = mask | _around(mask).any(axis=0)
    return mask


def _shift(a: np.ndarray, dy: int, dx: int) -> np.ndarray:
    """a[row + dy, col + dx] for every cell; the border repeats."""
    pad = max(abs(dy), abs(dx))
    p = np.pad(a, pad, mode="edge")
    h, w = a.shape
    return p[pad + dy:pad + dy + h, pad + dx:pad + dx + w]


def _open_along_lines(a: np.ndarray) -> np.ndarray:
    """The most of `a` that fits under straight segments of 2 * TOOTH + 1 cells, in whichever direction keeps the most.
    A fin, however thin, holds such a segment along its own length and is left as it was; a tooth on its crest or a
    lone return holds none and comes down to what stands beside it."""
    best = np.zeros_like(a)
    for dy, dx in LINES:
        low = np.minimum.reduce([_shift(a, k * dy, k * dx) for k in range(-TOOTH, TOOTH + 1)])
        best = np.maximum(best, np.maximum.reduce([_shift(low, k * dy, k * dx) for k in range(-TOOTH, TOOTH + 1)]))
    return np.minimum(a, best)


def _along(a: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Each rock cell replaced by the middle height along whichever line through it changes least: along a face or a
    crest and not across it. This takes out the ribs a ragged edge leaves on a tall face without leaning the face
    back, and a middle value, unlike a mean, does not wear a small pillar down."""
    best, out = np.full(a.shape, np.inf), a.astype(np.float64)
    for dy, dx in LINES:
        run = [_shift(a, k * dy, k * dx) for k in range(-RUN, RUN + 1)]
        spread = sum((other - a) ** 2 for other in run)   # ground counts, so a line that leaves the rock is not chosen
        better = mask & (spread < best)
        best = np.where(better, spread, best)
        out = np.where(better, np.median(np.stack(run), axis=0), out)
    return out


def _smooth(a: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """A small Gaussian blur of the rock alone: ground is never mixed in, so the foot of a face and the top of a thin
    fin keep their place, and cells of very different height weigh little to each other."""
    reach = int(np.ceil(2 * SMOOTH))
    total, weight = np.zeros(a.shape, np.float64), np.zeros(a.shape, np.float64)
    for dy in range(-reach, reach + 1):
        for dx in range(-reach, reach + 1):
            other = _shift(a, dy, dx)
            share = np.exp(-(dy * dy + dx * dx) / (2 * SMOOTH ** 2) - ((other - a) / SMOOTH_STEP) ** 2 / 2)
            share = share * _shift(mask, dy, dx)
            total += share * other
            weight += share
    return np.where(mask, total / np.maximum(weight, 1e-9), a)


def _fill(mask_of: np.ndarray, west: float, north: float, cell: float, ring: np.ndarray) -> None:
    """Marks the cells whose centres are inside the ring, looking only at its bounding box."""
    rows, cols = mask_of.shape
    lo, hi = ring.min(axis=0), ring.max(axis=0)
    c0, c1 = max(0, int((lo[0] - west) // cell)), min(cols, int((hi[0] - west) // cell) + 2)
    r0, r1 = max(0, int((north - hi[1]) // cell)), min(rows, int((north - lo[1]) // cell) + 2)
    if c0 >= c1 or r0 >= r1:
        return
    east, nn = np.meshgrid(west + (np.arange(c0, c1) + 0.5) * cell, north - (np.arange(r0, r1) + 0.5) * cell)
    mask_of[r0:r1, c0:c1] |= points_in_ring(east, nn, ring)


def raise_grid(height: np.ndarray, leafy: np.ndarray, inside: np.ndarray, clear: np.ndarray) -> np.ndarray:
    """How far each cell of one lidar grid is raised. `inside` marks mapped rock, `clear` the walking ways."""
    stone = (height >= IN_MIN) & ~((leafy >= LEAFY) & (height < LEAFY_HEIGHT))
    near = _grow(inside, NEAR_REACH) & (height >= NEAR_MIN) & (leafy < NEAR_LEAFY)
    mask = ((inside & stone) | near) & ~clear
    out = np.where(mask, height, 0.0).astype(np.float32)
    # Close pinholes and slots: where no return landed, a wall has a dark slot in it. Two maxes then two mins (5 x 5).
    closed = out
    for _ in range(2):
        closed = np.maximum(closed, _around(closed).max(axis=0))
    for _ in range(2):
        closed = np.minimum(closed, _around(closed).min(axis=0))
    out = np.where(mask | inside & ~clear, np.maximum(out, closed), out)
    out = _open_along_lines(out)
    rock = out >= IN_MIN
    out = _along(out, rock)
    return _smooth(out, rock).astype(np.float32)


def _between(raised: np.ndarray, chunk, east: np.ndarray, north: np.ndarray) -> np.ndarray:
    """The raise between the four nearest cell centres. The nearest cell alone makes a staircase of every edge that
    runs across the grid, which on a tall face shows as vertical ribs."""
    rows, cols = raised.shape
    x = np.clip((east - chunk.w) / chunk.cell - 0.5, 0, cols - 1)
    y = np.clip((chunk.n - north) / chunk.cell - 0.5, 0, rows - 1)
    c0, r0 = x.astype(int), y.astype(int)
    c1, r1 = np.minimum(c0 + 1, cols - 1), np.minimum(r0 + 1, rows - 1)
    fx, fy = (x - c0).astype(np.float32), (y - r0).astype(np.float32)
    top = raised[r0, c0] * (1 - fx) + raised[r0, c1] * fx
    bottom = raised[r1, c0] * (1 - fx) + raised[r1, c1] * fx
    return top * (1 - fy) + bottom * fy


class Rocks:
    """The raise of any point of an area, from its lidar grids and its mapped rock. The same point always gets the
    same answer, so tiles agree along their edges."""

    def __init__(self, osm, lidar):
        rings = [ring for f in osm.areas if f.tags.get("natural") in ROCK_NATURAL and "building" not in f.tags
                 for ring in f.rings]
        ways = [np.asarray(f.line, float) for f in osm.lines
                if f.line is not None and f.tags.get("highway") in WALKING]
        self.grids = []
        for chunk in getattr(lidar, "chunks", [lidar]):
            inside = np.zeros(chunk.height.shape, bool)
            for ring in rings:
                _fill(inside, chunk.w, chunk.n, chunk.cell, np.asarray(ring, float))
            clear = np.zeros_like(inside)
            steps = [a + (b - a) * u for line in ways for a, b in zip(line[:-1], line[1:])
                     for u in np.linspace(0, 1, int(np.hypot(*(b - a)) / chunk.cell) + 2)]
            if steps:
                p = np.array(steps)
                col = ((p[:, 0] - chunk.w) // chunk.cell).astype(int)
                row = ((chunk.n - p[:, 1]) // chunk.cell).astype(int)
                on = (col >= 0) & (row >= 0) & (col < clear.shape[1]) & (row < clear.shape[0])
                clear[row[on], col[on]] = True
                clear = _grow(clear, int(round(PATH_CLEAR / chunk.cell)))
            self.grids.append((chunk, raise_grid(chunk.height, chunk.leafy, inside, clear)))

    def at(self, east: np.ndarray, north: np.ndarray) -> np.ndarray:
        east, north = np.asarray(east, float), np.asarray(north, float)
        out = np.zeros(east.shape, np.float32)
        for chunk, raised in self.grids:
            on = (east >= chunk.w) & (east < chunk.e) & (north > chunk.s) & (north <= chunk.n)
            out = np.where(on, _between(raised, chunk, east, north), out)
        return out

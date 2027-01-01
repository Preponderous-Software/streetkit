"""What stands about a resort's pool ("style": "tropical"): each is a small outline in an area's own map file, tagged
`building=` with one of KINDS, and drawn standing on the ground under it. None is an OpenStreetMap value."""

from __future__ import annotations

import numpy as np

from .buildings import Builder, rotate, unrotate

KINDS = ("hedge", "parasol", "lamp", "lounger", "cabana")
LEAVES, LEAVES_TOP = (62, 84, 44), (88, 116, 58)
YELLOW, STRIPE, WHITE = (244, 176, 36), (250, 226, 170), (236, 234, 226)
MINT, GLOBE = (168, 206, 198), (240, 240, 232)
HEDGE_M = 1.1
SIDES = 6


def _ring(at, r: float, turn: float = 0.0) -> np.ndarray:
    a = np.arange(SIDES) * 2 * np.pi / SIDES + turn
    return np.column_stack([at[0] + r * np.cos(a), at[1] + r * np.sin(a)])


def _cone(b: Builder, low, y0: float, high, y1: float, rgb, other=None) -> None:
    n = len(low)
    for i in range(n):
        j = (i + 1) % n
        out = np.array([low[j][1] - low[i][1], low[i][0] - low[j][0]])
        b.face([b.p(low[i], y0), b.p(low[j], y0), b.p(high[j], y1), b.p(high[i], y1)], [(0, 1, 2), (0, 2, 3)],
               other if other and i % 2 else rgb, (out[0], 0.0, -out[1]))


def draw(mesh, plan, kind: str, key: str) -> None:
    b, g, base = Builder(mesh), plan.ground, plan.base
    at = plan.ring.mean(axis=0)
    if kind == "hedge":
        b.walls(plan.ring, base, g + HEDGE_M, LEAVES)
        b.flat(plan.ring, g + HEDGE_M, LEAVES_TOP)
    elif kind == "parasol":                                       # furled, as they stand in the trade wind
        b.walls(_ring(at, 0.04), base, g + 2.75, WHITE)
        other = STRIPE if sum(key.encode()) % 2 else None
        _cone(b, _ring(at, 0.3), g + 0.95, _ring(at, 0.2), g + 1.9, YELLOW, other)
        _cone(b, _ring(at, 0.27), g + 1.85, _ring(at, 0.05), g + 2.7, YELLOW, other)
    elif kind == "lamp":
        b.walls(_ring(at, 0.09), base, g + 1.9, MINT)
        b.walls(_ring(at, 0.15), g + 1.95, g + 2.5, GLOBE)
        b.walls(_ring(at, 0.2), g + 1.86, g + 1.95, MINT)
        b.walls(_ring(at, 0.2), g + 2.5, g + 2.58, MINT)
        b.flat(_ring(at, 0.2), g + 2.58, MINT)
    elif kind == "lounger":                                       # its back at the end the outline begins with
        b.walls(plan.ring, g + 0.28, g + 0.36, WHITE)
        b.flat(plan.ring, g + 0.36, WHITE)
        p, q, r, s = plan.ring[:4]
        mid = lambda a, c: a + (c - a) * 0.3
        back = [b.p(p, g + 0.85), b.p(q, g + 0.85), b.p(mid(q, r), g + 0.37), b.p(mid(p, s), g + 0.37)]
        for up in (1.0, -1.0):
            b.face(back, [(0, 1, 2), (0, 2, 3)], WHITE, (0.0, up, 0.0))
    elif kind == "cabana":
        q = rotate(plan.ring, plan.angle)
        (x0, y0), (x1, y1) = q.min(axis=0), q.max(axis=0)
        corners = unrotate(np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]), plan.angle)
        for c in corners:
            c = c + (at - c) * 0.06
            b.walls([(c[0] - 0.05, c[1] - 0.05), (c[0] + 0.05, c[1] - 0.05), (c[0] + 0.05, c[1] + 0.05), (c[0] - 0.05, c[1] + 0.05)], base, g + 2.2, WHITE)
        _cone(b, corners, g + 2.0, corners, g + 2.25, YELLOW)
        _cone(b, corners, g + 2.25, corners * 0.04 + at * 0.96, g + 3.0, YELLOW)

"""What stands about a resort's pool ("style": "tropical"): each is a small outline in an area's own map file, tagged
`building=` with one of KINDS, and drawn standing on the ground under it. None is an OpenStreetMap value."""

from __future__ import annotations

import zlib

import numpy as np

from .buildings import Builder, rotate, unrotate

LEAVES, LEAVES_TOP = (62, 84, 44), (88, 116, 58)
YELLOW, STRIPE, WHITE = (244, 176, 36), (250, 226, 170), (236, 234, 226)
MINT, GLOBE = (168, 206, 198), (240, 240, 232)
SHRUBS = [(176, 44, 34), (118, 34, 40), (196, 178, 62), (150, 160, 88), (64, 104, 48), (206, 96, 40)]      # ti, croton, dracaena
MULCH, EDGING, PAVING = (84, 56, 46), (138, 92, 76), (186, 166, 150)
WOOD, WICKER, TABLE_LEG = (204, 176, 138), (190, 158, 118), (70, 66, 64)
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


def _leaves(b: Builder, at, y: float, reach: float, rise: float, rgb, n: int = 7, wide: float = 0.16) -> None:
    """Long leaves out of one point, arching."""
    for k in range(n):
        a = k * 2 * np.pi / n
        d, s = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)]) * wide
        mid, tip = at + d * reach * 0.55, at + d * reach
        for up in (1.0, -1.0):
            b.face([b.p(at, y), b.p(mid - s, y + rise), b.p(mid + s, y + rise)], [(0, 1, 2)], rgb, (0.0, up, 0.0))
            b.face([b.p(mid - s, y + rise), b.p(tip, y + rise * 0.55), b.p(mid + s, y + rise)], [(0, 1, 2)], rgb, (0.0, up, 0.0))


def draw(mesh, plan, kind: str, key: str) -> None:
    DRAWN[kind](Builder(mesh), plan, plan.ring.mean(axis=0), plan.ground, zlib.crc32(key.encode()))


def _hedge(b, plan, at, g, key) -> None:
    b.walls(plan.ring, plan.base, g + HEDGE_M, LEAVES)
    b.flat(plan.ring, g + HEDGE_M, LEAVES_TOP)


def _parasol(b, plan, at, g, key) -> None:
    """Furled, as they stand in the trade wind; some are striped."""
    b.walls(_ring(at, 0.04), plan.base, g + 2.75, WHITE)
    other = STRIPE if key % 2 else None
    _cone(b, _ring(at, 0.3), g + 0.95, _ring(at, 0.2), g + 1.9, YELLOW, other)
    _cone(b, _ring(at, 0.27), g + 1.85, _ring(at, 0.05), g + 2.7, YELLOW, other)


def _lamp(b, plan, at, g, key) -> None:
    b.walls(_ring(at, 0.09), plan.base, g + 1.9, MINT)
    b.walls(_ring(at, 0.15), g + 1.95, g + 2.5, GLOBE)
    b.walls(_ring(at, 0.2), g + 1.86, g + 1.95, MINT)
    b.walls(_ring(at, 0.2), g + 2.5, g + 2.58, MINT)
    b.flat(_ring(at, 0.2), g + 2.58, MINT)


def _lounger(b, plan, at, g, key) -> None:
    """Its back is at the end the outline begins with."""
    b.walls(plan.ring, g + 0.28, g + 0.36, WHITE)
    b.flat(plan.ring, g + 0.36, WHITE)
    p, q, r, s = plan.ring[:4]
    back = [b.p(p, g + 0.85), b.p(q, g + 0.85), b.p(q + (r - q) * 0.3, g + 0.37), b.p(p + (s - p) * 0.3, g + 0.37)]
    for up in (1.0, -1.0):
        b.face(back, [(0, 1, 2), (0, 2, 3)], WHITE, (0.0, up, 0.0))


def _cabana(b, plan, at, g, key) -> None:
    """A striped canopy on four posts, with a white curtain gathered at each."""
    q = rotate(plan.ring, plan.angle)
    (x0, y0), (x1, y1) = q.min(axis=0), q.max(axis=0)
    corners = unrotate(np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]), plan.angle)
    for c in corners:
        c = c + (at - c) / np.linalg.norm(at - c) * 0.36
        b.walls(_ring(c, 0.05), plan.base, g + 2.2, WHITE)
        _cone(b, _ring(c, 0.14), g + 0.05, _ring(c, 0.1), g + 1.1, WHITE)
        _cone(b, _ring(c, 0.1), g + 1.1, _ring(c, 0.24), g + 2.05, WHITE)
    stripes = 9
    for i in range(4):
        p, r = corners[i], corners[(i + 1) % 4]
        out = np.array([r[1] - p[1], p[0] - r[0]])
        for k in range(stripes):
            a, c = p + (r - p) * (k / stripes), p + (r - p) * ((k + 1) / stripes)
            rgb = STRIPE if k % 2 else YELLOW
            tip = lambda v: v * 0.03 + at * 0.97
            b.wall(a, c, g + 2.0, g + 2.3, rgb)
            b.face([b.p(a, g + 2.3), b.p(c, g + 2.3), b.p(tip(c), g + 3.0), b.p(tip(a), g + 3.0)], [(0, 1, 2), (0, 2, 3)], rgb, (out[0], 1.0, -out[1]))


def _shrub(b, plan, at, g, key) -> None:
    r = float(np.linalg.norm(plan.ring - at, axis=1).min())
    rgb, high, turn = SHRUBS[key % len(SHRUBS)], 0.7 + (key >> 4) % 7 * 0.1, key % 6
    dark = tuple(int(v * 0.72) for v in rgb)
    if key % 3 == 0:                                              # a ti: a tuft of long leaves on a stem
        b.walls(_ring(at, 0.04), plan.base, g + high * 0.6, MULCH)
        _leaves(b, at, g + high * 0.6, r, high * 0.4, rgb, wide=0.13)
        return
    _cone(b, _ring(at, r * 0.5, turn), g, _ring(at, r, turn), g + high * 0.55, dark, rgb)
    _cone(b, _ring(at, r, turn), g + high * 0.55, _ring(at, r * 0.35, turn), g + high, rgb, dark)
    b.flat(_ring(at, r * 0.35, turn), g + high, rgb)


def _bed(b, plan, at, g, key) -> None:
    b.walls(plan.ring, plan.base, plan.base + 0.58, EDGING)
    b.flat(plan.ring, plan.base + 0.58, MULCH)


def _paving(b, plan, at, g, key) -> None:
    b.walls(plan.ring, plan.base, plan.base + 0.55, PAVING)
    b.flat(plan.ring, plan.base + 0.55, PAVING)


def _table(b, plan, at, g, key) -> None:
    """A table for four, with wicker chairs in white frames."""
    b.walls(_ring(at, 0.06), plan.base, g + 0.7, TABLE_LEG)
    top = _square(at, 0.42, plan.angle)
    b.walls(top, g + 0.7, g + 0.75, WOOD)
    b.flat(top, g + 0.75, WOOD)
    for k in range(4):
        a = plan.angle + k * np.pi / 2
        d = np.array([np.cos(a), np.sin(a)])
        seat = _square(at + d * 0.72, 0.22, plan.angle)
        b.walls(seat, g, g + 0.45, WHITE)
        b.flat(seat, g + 0.45, WICKER)
        s = np.array([-d[1], d[0]]) * 0.22
        c = at + d * 0.94
        for side in (1.0, -1.0):
            b.face([b.p(c - s, g + 0.45), b.p(c + s, g + 0.45), b.p(c + s, g + 0.85), b.p(c - s, g + 0.85)], [(0, 1, 2), (0, 2, 3)], WICKER, (d[0] * side, 0.0, -d[1] * side))


def _planter(b, plan, at, g, key) -> None:
    """A small palm in a ribbed pot."""
    _cone(b, _ring(at, 0.24), g, _ring(at, 0.34), g + 0.55, MINT)
    b.flat(_ring(at, 0.33), g + 0.5, MULCH)
    _leaves(b, at, g + 0.5, 0.95, 0.8, (112, 142, 52), 8, 0.11)


def _square(at, half: float, angle: float) -> np.ndarray:
    return at + unrotate(np.array([(-half, -half), (half, -half), (half, half), (-half, half)]), angle)


DRAWN = {"hedge": _hedge, "parasol": _parasol, "lamp": _lamp, "lounger": _lounger, "cabana": _cabana, "shrub": _shrub, "bed": _bed,
         "paving": _paving, "table": _table, "planter": _planter}
KINDS = tuple(DRAWN)

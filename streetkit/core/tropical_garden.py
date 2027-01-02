"""What stands about a resort's pool ("style": "tropical"): each is a small outline in an area's own map file, tagged
`building=` with one of KINDS, and drawn standing on the ground under it. None is an OpenStreetMap value."""

from __future__ import annotations

import zlib

import numpy as np

from .buildings import Builder, rotate, unrotate

LEAVES, LEAVES_TOP = (62, 84, 44), (88, 116, 58)
YELLOW, STRIPE, WHITE = (246, 200, 84), (252, 242, 214), (238, 236, 230)
CANVAS = (226, 210, 180)      # what a lounger is strung with
MINT, GLOBE = (168, 206, 198), (240, 240, 232)          # what is GLOBE lights at night (include/streetkit/night_glass.h)
BOLLARD = (62, 58, 52)
# What a garden's shrubs are: the colours of a bush's leaves, one leaf after another, and of a ti's.
BUSHES = [((196, 176, 66), (92, 128, 50), (206, 126, 52)), ((170, 58, 44), (96, 112, 46), (206, 150, 60)), ((150, 166, 92), (112, 140, 66), (196, 200, 140)),
          ((74, 116, 50), (92, 136, 58), (60, 100, 46)), ((84, 124, 54), (206, 70, 96), (70, 110, 48))]      # croton, dracaena, hibiscus
TIS = [(150, 42, 48), (112, 36, 52), (106, 134, 56), (172, 66, 58)]
BUSH_LEAVES = 30
MULCH, EDGING, PAVING = (84, 56, 46), (138, 92, 76), (186, 166, 150)
WOOD, WICKER, TABLE_LEG = (204, 176, 138), (190, 158, 118), (70, 66, 64)
POST, ROPE, ROPE_POST = (74, 96, 84), (206, 198, 180), 0.62          # the last in metres
TORCH_POLE, TORCH_HEAD = (112, 82, 58), (70, 62, 54)
HEDGE_M = 1.1
HEDGE_BODY, HEDGE_LEAF = (86, 120, 56), ((104, 142, 64), (134, 170, 84))
HEDGE_LEAVES = 14            # of them a metre of each long side
HEDGE_FLOWER = (214, 74, 96)
SIDES = 6


def chance(*numbers: int) -> float:
    """A number from 0 up to 1 that is always the same for the same whole numbers."""
    return zlib.crc32(np.array(numbers, np.int64).tobytes()) / 2 ** 32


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


def _leaves(b: Builder, at, y: float, reach: float, rise: float, rgb, n: int = 7, wide: float = 0.16, turn: float = 0.0, hang: float = 0.45) -> None:
    """Long leaves out of one point, arching; the tips hang by `hang` of the rise."""
    for k in range(n):
        a = k * 2 * np.pi / n + turn
        d, s = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)]) * wide
        mid, tip = at + d * reach * 0.55, at + d * reach
        for up in (1.0, -1.0):
            b.face([b.p(at, y), b.p(mid - s, y + rise), b.p(mid + s, y + rise)], [(0, 1, 2)], rgb, (0.0, up, 0.0))
            b.face([b.p(mid - s, y + rise), b.p(tip, y + rise * (1 - hang)), b.p(mid + s, y + rise)], [(0, 1, 2)], rgb, (0.0, up, 0.0))


def _bush(b: Builder, at, g: float, r: float, high: float, colours, turn: float) -> None:
    """A mound of leaves that stand out of a dark middle, lighter toward the top."""
    dark = tuple(int(v * 0.5) for v in colours[1])
    _cone(b, _ring(at, r * 0.55, turn), g, _ring(at, r * 0.3, turn), g + high * 0.62, dark)
    for k in range(BUSH_LEAVES):
        up = (k + 0.5) / BUSH_LEAVES                                                  # 0 at the ground, 1 at the top
        a, lean = turn + 2.39996 * k, 0.15 + 1.25 * up                                # golden-angle steps; the top ones stand upright
        d, side = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)])
        long, wide = r * (0.72 - 0.16 * up), r * 0.19
        foot, y0 = at + d * r * 0.42 * (1 - up), g + high * (0.06 + 0.5 * up)
        mid, tip = foot + d * long * 0.5 * np.cos(lean), foot + d * long * np.cos(lean * 0.8)
        y1, y2 = y0 + long * 0.55 * np.sin(lean), min(y0 + long * 0.85 * np.sin(lean), g + high)
        rgb = tuple(int(min(v * (0.74 + 0.36 * up), 255)) for v in colours[k % len(colours)])
        out = (d[0] * np.sin(lean), np.cos(lean) + 0.2, -d[1] * np.sin(lean))
        for face in (1.0, -1.0):
            b.face([b.p(foot, y0), b.p(mid - side * wide, y1), b.p(tip, y2), b.p(mid + side * wide, y1)], [(0, 1, 2), (0, 2, 3)], rgb, tuple(face * v for v in (-out[0], out[1], -out[2])))


def draw(mesh, plan, kind: str, key: str) -> None:
    DRAWN[kind](Builder(mesh), plan, plan.ring.mean(axis=0), plan.ground, zlib.crc32(key.encode()))


def _hedge(b, plan, at, g, key) -> None:
    """A clipped hedge: a dark body, leaves standing out of its sides and top, and here and there a flower."""
    top = g + HEDGE_M - 0.08
    b.walls(plan.ring, plan.base, top, HEDGE_BODY)
    b.flat(plan.ring, top, HEDGE_BODY)
    for i, (p, q) in enumerate(zip(plan.ring, np.roll(plan.ring, -1, axis=0))):
        long = float(np.hypot(*(q - p)))
        if long < 2.5:                                        # the ends of a piece meet the next one's
            continue
        along = (q - p) / long
        out = np.array([along[1], -along[0]])
        out = out if np.dot(out, (p + q) / 2 - at) > 0 else -out
        count = int(long * HEDGE_LEAVES)
        for k in range(count):
            a, c, d = (chance(key, i, k, salt) for salt in (1, 2, 3))
            high = HEDGE_M * 1.3 - 2.2 * c                     # from below the lawn, for a hedge on a slope, to over the top
            flat = high > HEDGE_M - 0.2
            wide, tall = along * (0.07 + 0.04 * d), 0.13 + 0.07 * a
            # A leaf on a side stands off it at the foot and leans back, so that it faces up into the light.
            spot = p + along * long * (k + a) / count - out * (max(0.0, high - HEDGE_M + 0.2) * 3.0 if flat else -0.1)
            up = g + min(high, HEDGE_M - 0.07)
            rise, lean = (0.07, -out * tall) if flat else (tall * 0.8, -out * 0.08)
            rgb = HEDGE_FLOWER if d > 0.96 else tuple(int(v * (1.15 - 0.3 * c)) for v in HEDGE_LEAF[a < 0.5])
            corners = [b.p(spot, up), b.p(spot + wide + lean * 0.5, up + rise * 0.5), b.p(spot + lean, up + rise), b.p(spot - wide + lean * 0.5, up + rise * 0.5)]
            b.face(corners, [(0, 1, 2), (0, 2, 3)], rgb, (0.0, 1.0, 0.0) if flat else (out[0], 0.0, -out[1]))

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


def _pathlight(b, plan, at, g, key) -> None:
    """A low light beside a path."""
    b.walls(_ring(at, 0.06), plan.base, g + 0.5, BOLLARD)
    b.walls(_ring(at, 0.07), g + 0.5, g + 0.66, GLOBE)
    b.walls(_ring(at, 0.12), g + 0.66, g + 0.71, BOLLARD)
    b.flat(_ring(at, 0.12), g + 0.71, BOLLARD)


def _lounger(b, plan, at, g, key) -> None:
    """Canvas in a white frame on four legs. Its back is at the end the outline begins with."""
    b.walls(plan.ring, g + 0.3, g + 0.36, WHITE)
    b.flat(plan.ring, g + 0.36, CANVAS)
    p, q, r, s = plan.ring[:4]
    for c in (p, q, r, s):
        foot = c + (at - c) * 0.08
        b.walls(_square(foot, 0.025, plan.angle), plan.base, g + 0.3, WHITE)
    back = [b.p(p, g + 0.92), b.p(q, g + 0.92), b.p(q + (r - q) * 0.3, g + 0.37), b.p(p + (s - p) * 0.3, g + 0.37)]
    for up in (1.0, -1.0):
        b.face(back, [(0, 1, 2), (0, 2, 3)], CANVAS, (0.0, up, 0.0))


def _cabana(b, plan, at, g, key) -> None:
    """A striped canopy on four posts, with a white curtain gathered at each."""
    q = rotate(plan.ring, plan.angle)
    (x0, y0), (x1, y1) = q.min(axis=0), q.max(axis=0)
    corners = unrotate(np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]), plan.angle)
    for c in corners:
        c = c + (at - c) / np.linalg.norm(at - c) * 0.52
        b.walls(_ring(c, 0.05), plan.base, g + 2.2, WHITE)
        _cone(b, _ring(c, 0.24), g + 0.05, _ring(c, 0.13), g + 1.0, WHITE)
        _cone(b, _ring(c, 0.13), g + 1.0, _ring(c, 0.36), g + 2.1, WHITE)
    stripes = 9
    for i in range(4):
        p, r = corners[i], corners[(i + 1) % 4]
        out = np.array([r[1] - p[1], p[0] - r[0]])
        for k in range(stripes):
            a, c = p + (r - p) * (k / stripes), p + (r - p) * ((k + 1) / stripes)
            rgb = STRIPE if k % 2 else YELLOW
            tip = lambda v: v * 0.03 + at * 0.97
            b.wall(a, c, g + 2.05, g + 2.4, rgb)
            b.face([b.p(a, g + 2.4), b.p(c, g + 2.4), b.p(tip(c), g + 3.4), b.p(tip(a), g + 3.4)], [(0, 1, 2), (0, 2, 3)], rgb, (out[0], 1.0, -out[1]))


def _shrub(b, plan, at, g, key) -> None:
    r = float(np.linalg.norm(plan.ring - at, axis=1).min())
    high, turn = 0.7 + (key >> 4) % 7 * 0.1, key % 6
    if key % 3:
        return _bush(b, at, g, r, high, BUSHES[(key >> 8) % len(BUSHES)], turn)
    rgb = TIS[(key >> 8) % len(TIS)]                              # a ti: a tuft of long leaves on a stem, the old ones hanging
    b.walls(_ring(at, 0.04), plan.base, g + high * 0.5, MULCH)
    _leaves(b, at, g + high * 0.42, r, high * 0.24, tuple(int(v * 0.8) for v in rgb), 7, 0.1, turn, 1.3)
    _leaves(b, at, g + high * 0.5, r * 0.62, high * 0.5, rgb, 6, 0.08, turn + 0.4, 0.0)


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
        chair(b, at + d * 0.72, d, g)


def chair(b: Builder, at, back, y: float) -> None:
    """A wicker chair in a white frame, standing at height y, with its back towards the unit vector `back`."""
    seat = _square(at, 0.22, float(np.arctan2(back[1], back[0])))
    b.walls(seat, y, y + 0.45, WHITE)
    b.flat(seat, y + 0.45, WICKER)
    s = np.array([-back[1], back[0]]) * 0.22
    c = at + back * 0.22
    for side in (1.0, -1.0):
        b.face([b.p(c - s, y + 0.45), b.p(c + s, y + 0.45), b.p(c + s, y + 0.85), b.p(c - s, y + 0.85)], [(0, 1, 2), (0, 2, 3)], WICKER, (back[0] * side, 0.0, -back[1] * side))


def sitting(b: Builder, at, along, out, y: float) -> None:
    """Two chairs with their backs to a wall and a low table between them, in the middle of `at`; `along` the wall, `out` from it."""
    for side in (-1, 1):
        chair(b, at + along * (side * 0.62), -out, y)
    top = at + out * 0.05 + np.array([along * u + out * v for u, v in ((-0.2, -0.2), (0.2, -0.2), (0.2, 0.2), (-0.2, 0.2))])
    b.walls(top, y, y + 0.42, WOOD)
    b.flat(top, y + 0.42, WOOD)


def _planter(b, plan, at, g, key) -> None:
    """A small palm in a ribbed pot."""
    _cone(b, _ring(at, 0.24), g, _ring(at, 0.34), g + 0.55, MINT)
    b.flat(_ring(at, 0.33), g + 0.5, MULCH)
    _leaves(b, at, g + 0.5, 0.95, 0.8, (112, 142, 52), 8, 0.11)


def _ends(ring) -> tuple:
    """The middles of an outline's two short sides."""
    sides = [(float(np.hypot(*(q - p))), i) for i, (p, q) in enumerate(zip(ring, np.roll(ring, -1, axis=0)))]
    return tuple((ring[i] + ring[(i + 1) % len(ring)]) / 2 for _, i in sorted(sides)[:2])


def _beam(b: Builder, p, y0: float, q, y1: float, half: float, rgb) -> None:
    """A square pole from one point to another, for one that leans or hangs."""
    d = np.array([q[0] - p[0], q[1] - p[1], y1 - y0], float)
    d /= np.linalg.norm(d)
    u = np.cross(d, (0.0, 0.0, 1.0) if abs(d[2]) < 0.9 else (1.0, 0.0, 0.0))
    u = u / np.linalg.norm(u) * half
    v = np.cross(d, u)
    at = lambda foot, y, k: b.p(np.asarray(foot) + k[:2], y + k[2])
    for a, c in ((u, v), (v, -u), (-u, -v), (-v, u)):
        out = a + c
        b.face([at(p, y0, a), at(p, y0, c), at(q, y1, c), at(q, y1, a)], [(0, 1, 2), (0, 2, 3)], rgb, (out[0], out[2], -out[1]))


def _rope(b, plan, at, g, key) -> None:
    """A rope hanging between two low posts, along the edge of a lawn."""
    p, q = _ends(plan.ring)
    for c in (p, q):
        b.walls(_square(c, 0.035, plan.angle), plan.base, g + ROPE_POST, POST)
    spots = [p + (q - p) * t for t in (0, 1 / 3, 2 / 3, 1)]
    high = [g + ROPE_POST - 0.06 - sag for sag in (0, 0.13, 0.13, 0)]
    for k in range(3):
        _beam(b, spots[k], high[k], spots[k + 1], high[k + 1], 0.012, ROPE)


def _torches(b, plan, at, g, key) -> None:
    """Two torches that lean across each other, as they stand at the entrance to a resort."""
    p, q = _ends(plan.ring)
    for foot, head, side in ((p, q, 1), (q, p, -1)):
        off = np.array([-(q - p)[1], (q - p)[0]]) / np.linalg.norm(q - p) * 0.05 * side
        top = foot + (head - foot) * 0.9
        _beam(b, foot + off, plan.base, top + off, g + 2.35, 0.045, TORCH_POLE)
        _cone(b, _ring(top + off, 0.07), g + 2.32, _ring(top + off, 0.13), g + 2.66, TORCH_HEAD)
        b.flat(_ring(top + off, 0.13), g + 2.66, TORCH_HEAD)


def _square(at, half: float, angle: float) -> np.ndarray:
    return at + unrotate(np.array([(-half, -half), (half, -half), (half, half), (-half, half)]), angle)


DRAWN = {"hedge": _hedge, "parasol": _parasol, "lamp": _lamp, "pathlight": _pathlight, "lounger": _lounger, "cabana": _cabana, "shrub": _shrub, "bed": _bed,
         "paving": _paving, "table": _table, "planter": _planter, "rope": _rope, "torches": _torches}
KINDS = tuple(DRAWN)

"""What grows close together at the foot of a garden bungalow's walls ("style": "tropical"): small outlines in an area's own map file,
tagged `building=` with one of KINDS, as in tropical_garden.py. They are seen from outside only and cost few triangles."""

from __future__ import annotations

import zlib

import numpy as np

from .buildings import Builder
from .tropical_garden import _cone, _leaves, _ring

LEAVES = 13
FULL = [((196, 58, 58), (150, 40, 52)), ((206, 74, 50), (164, 48, 48)), ((190, 196, 74), (140, 168, 62)), ((176, 52, 76), (150, 60, 58)), ((214, 192, 78), (126, 156, 60))]
CLIPPED = [(98, 136, 60), (110, 148, 66), (90, 126, 58)]
ROUND = ((0.0, 0.86), (0.45, 1.0), (0.82, 0.68))       # a clipped bush's rings: how high, and how wide
FRONDS, TRUNK = [(104, 136, 64), (118, 148, 70)], (112, 90, 68)


def _bush(b: Builder, at, g: float, r: float, key: int) -> None:
    """A ti or croton grown full, higher than it is wide, its broad leaves close together."""
    high, turn, colours = r * (1.7 + 0.12 * (key % 5)), key % 6, FULL[(key >> 8) % len(FULL)]
    _cone(b, _ring(at, r * 0.62, turn), g - 0.1, _ring(at, r * 0.5, turn), g + high * 0.72, tuple(int(v * 0.72) for v in colours[1]))
    for k in range(LEAVES):
        up = (k + 0.5) / LEAVES
        a = turn + 2.39996 * k                                   # golden-angle steps
        d = np.array([np.cos(a), np.sin(a)])
        side = np.array([-d[1], d[0]]) * r * (0.42 - 0.1 * up)
        foot, mid, tip = at + d * r * 0.5 * (1 - up), at + d * r * (0.86 - 0.42 * up), at + d * r * (1.0 - 0.4 * up)
        rgb = tuple(int(min(v * (0.85 + 0.3 * up), 255)) for v in colours[k % 2])
        b.face([b.p(foot, g + high * 0.62 * up), b.p(mid - side, g + high * (0.34 + 0.52 * up)), b.p(tip, g + high * (0.52 + 0.48 * up)),
                b.p(mid + side, g + high * (0.34 + 0.52 * up))], [(0, 1, 2), (0, 2, 3)], rgb, (d[0], 0.35, -d[1]))


def _clipped(b: Builder, at, g: float, r: float, key: int) -> None:
    """A green bush clipped round."""
    high, rgb = r * 1.3, CLIPPED[(key >> 8) % len(CLIPPED)]
    rings = [(_ring(at, r * wide, key % 6 + 0.5 * i), g - 0.1 * (i == 0) + high * up) for i, (up, wide) in enumerate(ROUND)]
    for i, ((low, y0), (top, y1)) in enumerate(zip(rings, rings[1:])):
        _cone(b, low, y0, top, y1, tuple(int(v * (0.8 + 0.2 * i)) for v in rgb), tuple(int(v * (0.88 + 0.2 * i)) for v in rgb))
    ring, y = rings[-1]
    for p, q in zip(ring, np.roll(ring, -1, axis=0)):
        b.face([b.p(p, y), b.p(q, y), b.p(at, g + high)], [(0, 1, 2)], tuple(int(v * 1.15) for v in rgb), (0.0, 1.0, 0.0))


def _cycad(b: Builder, at, g: float, r: float, key: int) -> None:
    """A small feathery palm: a short trunk under fronds that arch out and down."""
    high, rgb = r * (0.75 + 0.05 * (key % 5)), FRONDS[(key >> 8) % 2]
    _cone(b, _ring(at, 0.15), g - 0.1, _ring(at, 0.11), g + high, TRUNK)
    _leaves(b, at, g + high, r, r * 0.55, tuple(int(v * 0.82) for v in rgb), 7, 0.17, key % 6, 1.1)
    _leaves(b, at, g + high, r * 0.66, r * 0.85, rgb, 5, 0.14, key % 6 + 0.5, 0.15)


DRAWN = {"bush": _bush, "clipped": _clipped, "cycad": _cycad}
KINDS = tuple(DRAWN)


def draw(mesh, plan, kind: str, key: str) -> None:
    at = plan.ring.mean(axis=0)
    DRAWN[kind](Builder(mesh), at, plan.ground, float(np.linalg.norm(plan.ring - at, axis=1).min()), zlib.crc32(key.encode()))

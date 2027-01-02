"""A tower's round lanais ("style": "tropical", `lanai=round`)."""

from __future__ import annotations

import math

import numpy as np

from .buildings import Builder, Look
from .tropical_timber import both

GROUND_M = 4.5                # a tower's ground floor, below its round lanais
ROUND_W, ROUND_OUT = 3.6, 1.5
ROUND_STOREY = 2.7
END_M, BAY_W = 30.0, 3.7      # a wall shorter than this is a tower's end, with lanais this wide
ROUND_PARTS = 5
RAILING = (74, 68, 64)


def round_lanais(b: Builder, ring, floor_y, top_y, look: Look, party, street_side, start_floor: int = 0) -> None:
    """A facade as `buildings.windows` is one (`lanai=round`): on the long walls pairs of half-round lanais with dark rails, a plain
    strip of wall between the pairs; across the ends a row of them without a gap; all above a glazed ground floor. What stands on the roof stays plain."""
    if start_floor:
        return
    from .tropical_buildings import LANAI_WALL_M, RECESS

    storeys = max(1, int((top_y - floor_y - GROUND_M + 0.3) // ROUND_STOREY))
    tall = (top_y - floor_y - GROUND_M) / storeys
    turn = np.linspace(0, math.pi, ROUND_PARTS + 1)
    for i in range(len(ring)):
        a, c = np.asarray(ring[i], float), np.asarray(ring[(i + 1) % len(ring)], float)
        length = float(np.linalg.norm(c - a))
        if length < LANAI_WALL_M:
            continue
        along = (c - a) / length
        out = np.array([along[1], -along[0]])
        if not party(a, c):                                                        # a low neighbour hides the ground floor alone
            b.wall(a + along * 0.5, c - along * 0.5, floor_y + 0.3, floor_y + GROUND_M - 1.0, RECESS, push=0.03)
        if length < END_M:                                                             # a tower's end: side by side, a thin wall between
            count = max(1, round(length / BAY_W))
            wide = length / count
            mids = [a + along * (wide * (k + 0.5)) for k in range(count)]
            bow = [(-math.cos(t) * wide / 2, 0.4 + math.sin(t) * 0.9) for t in turn]
            shape = [(-wide / 2, 0.0), *bow, (wide / 2, 0.0)]
        else:
            wide = ROUND_W
            pairs = max(1, int(length // (2 * ROUND_W + 1.2)))
            mids = [a + along * (length / pairs * (k // 2 + 0.5) + (ROUND_W / 2 if k % 2 else -ROUND_W / 2)) for k in range(2 * pairs)]
            shape = [(-math.cos(t) * (ROUND_W / 2 - 0.1), math.sin(t) * ROUND_OUT) for t in turn]
        for mid in mids:
            curve = [mid + along * u + out * v for u, v in shape]
            if length < END_M:
                for side in (-1, 1):
                    at = mid + along * (side * wide / 2)
                    both(b, [b.p(at, floor_y + GROUND_M), b.p(at + out * 0.4, floor_y + GROUND_M), b.p(at + out * 0.4, top_y), b.p(at, top_y)], look.wall,
                          (along[0], 0.0, -along[1]))
            for s in range(storeys):
                y = floor_y + GROUND_M + s * tall
                b.wall(mid - along * (wide / 2 - 0.25), mid + along * (wide / 2 - 0.25), y + 0.05, y + tall - 0.45, RECESS, push=0.03)
                _lanai(b, curve, y, look)
            _lanai(b, curve, top_y - 0.1, look, rail=False)                       # a canopy over the top one


def _lanai(b: Builder, curve, y: float, look: Look, rail: bool = True) -> None:
    fan = [(0, j, j + 1) for j in range(1, len(curve) - 1)]
    b.face([b.p(p, y) for p in curve], fan, look.wall, (0, 1, 0))
    b.face([b.p(p, y - 0.35) for p in curve], fan, look.wall, (0, -1, 0))
    for p, q in zip(curve, curve[1:]):
        b.wall(p, q, y - 0.35, y + 0.2, look.wall)
        if rail:
            d = (q - p) / np.linalg.norm(q - p)
            both(b, [b.p(p, y + 0.2), b.p(q, y + 0.2), b.p(q, y + 1.05), b.p(p, y + 1.05)], RAILING, (d[1], 0.0, d[0]))

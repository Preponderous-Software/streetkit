"""The timber parts the garden bungalows are made of ("style": "tropical"): posts, slabs, crossed rails, windows in pale frames, boarded walls
and roofs of shingles; and the turned rectangles they are set out on. tropical_bungalows.py puts them together."""

from __future__ import annotations

import math

import numpy as np

from .buildings import GLASS, Builder, Look, signed_area, unrotate

QUAD = [(0, 1, 2), (0, 2, 3)]
FASCIA_M = 0.28               # the board along the eave
RAIL_M = 1.0
POST_M = 0.2
TIMBER = (110, 90, 82)
PANEL = (100, 114, 112)          # behind the crossed rails
FRAME = (226, 226, 220)
SOFFIT = (92, 80, 74)
BOARD_M = 0.42
COURSE_M, MOST_COURSES = 0.55, 14       # a course of shingles, much taller than a real one
PIECE_M = 6.0                 # a stretch of a course in one shade
LAP = 0.08                    # the share of a course that lies on the next one down
SHADES = (1.0, 0.86, 1.08, 0.93, 1.14, 0.89, 1.03)


def bearing(value: str | None):
    try:
        a = math.radians(float(value))
    except (TypeError, ValueError):
        return None
    return math.sin(a), math.cos(a)


def both(b: Builder, pts, rgb, n) -> None:
    b.face(pts, QUAD, rgb, n)
    b.face(pts, QUAD, rgb, tuple(-v for v in n))


def post(b: Builder, at, y0: float, y1: float, half: float = POST_M / 2, rgb=TIMBER) -> None:
    x, y = at
    b.walls([(x - half, y - half), (x + half, y - half), (x + half, y + half), (x - half, y + half)], y0, y1, rgb)


def slab(b: Builder, ring, y0: float, y1: float, top, edge) -> None:
    b.walls(ring, y0, y1, edge)
    b.flat(ring, y1, top)
    b.flat(ring, y0, SOFFIT, down=True)


def strip(b: Builder, p, q, yp: float, yq: float, out, wide: float = 0.08) -> None:
    """A thin rail from p at height yp to q at yq, seen from both sides."""
    for side in (1, -1):
        s = np.asarray(out) * 0.04 * side
        b.face([b.p(p + s, yp - wide / 2), b.p(q + s, yq - wide / 2), b.p(q + s, yq + wide / 2), b.p(p + s, yp + wide / 2)], QUAD, TIMBER,
               (out[0] * side, 0.0, -out[1] * side))


def crossed_rail(b: Builder, p, q, y: float) -> None:
    """A railing of panels, each with a cross of timber on it, from p to q."""
    p, q = np.asarray(p, float), np.asarray(q, float)
    length = float(np.linalg.norm(q - p))
    along = (q - p) / length
    out = np.array([along[1], -along[0]])
    both(b, [b.p(p, y + 0.1), b.p(q, y + 0.1), b.p(q, y + RAIL_M), b.p(p, y + RAIL_M)], PANEL, (out[0], 0.0, -out[1]))
    strip(b, p, q, y + RAIL_M, y + RAIL_M, out, 0.12)
    bays = max(1, round(length / 1.9))
    for k in range(bays):
        a, c = p + (q - p) * (k / bays), p + (q - p) * ((k + 1) / bays)
        strip(b, a, c, y + 0.14, y + RAIL_M - 0.06, out)
        strip(b, a, c, y + RAIL_M - 0.06, y + 0.14, out)


def openings(b: Builder, a, c, sill: float, head: float, width: float, apart: float) -> None:
    """Windows or sliding doors along a wall, in pale frames, each of two panes."""
    a, c = np.asarray(a, float), np.asarray(c, float)
    length = float(np.linalg.norm(c - a))
    count = int((length - 0.6) // apart) or (1 if length > width + 0.6 else 0)
    along = (c - a) / max(length, 1e-6)
    for k in range(count):
        mid = a + along * (length / count * (k + 0.5))
        b.wall(mid - along * width / 2, mid + along * width / 2, sill, head, FRAME, push=0.03)
        for s in (-1, 1):
            pane = mid + along * (s * width / 4)
            half = width / 4 - 0.06
            b.wall(pane - along * half, pane + along * half, sill + 0.08, head - 0.08, GLASS, push=0.05)


def eave_board(b: Builder, ring, y: float) -> None:
    b.walls(ring, y - FASCIA_M, y, TIMBER)
    b.flat(ring, y - FASCIA_M, SOFFIT, down=True)


def turned(ring, faces) -> np.ndarray:
    """The four corners, counter-clockwise, beginning with the two of the wall that faces `faces`."""
    ring = np.asarray(ring, float)
    if signed_area(ring) < 0:
        ring = ring[::-1]
    d = np.roll(ring, -1, axis=0) - ring
    out = np.column_stack([d[:, 1], -d[:, 0]]) / np.linalg.norm(d, axis=1)[:, None]
    return np.roll(ring, -int(np.argmax(out @ np.asarray(faces))), axis=0)


def moved(corners, front: float, ends: float, back: float = 0.0) -> np.ndarray:
    """A turned rectangle with its front, its two ends and its back moved in."""
    p, q, r, s = corners
    along, deep = (q - p) / np.linalg.norm(q - p), (s - p) / np.linalg.norm(s - p)
    return np.array([p + along * ends + deep * front, q - along * ends + deep * front, r - along * ends - deep * back, s + along * ends - deep * back])


def boards(b: Builder, a, c, y0: float, y1: float, look: Look) -> None:
    """The shadow lines between the boards of a wall."""
    dark = tuple(int(v * 0.78) for v in look.wall)
    for k in range(1, int((y1 - y0) / BOARD_M)):
        b.wall(a, c, y0 + k * BOARD_M, y0 + k * BOARD_M + 0.03, dark, push=0.015)


def shingles(b: Builder, low, high, y0: float, y1: float, look: Look) -> None:
    """A slope in courses of shingles from the line `low`, which runs with the roof on its left, up to the line `high` beside it (or to a point).
    Each stretch of a course is a shade lighter or darker than those about it."""
    (p, q), (s, r) = np.asarray(low, float), np.asarray(high, float)
    way = (q - p) / max(float(np.linalg.norm(q - p)), 1e-9)
    out = np.array([way[1], -way[0]])
    courses = min(MOST_COURSES, max(2, round(float(np.dot(out, p - s)) / COURSE_M)))
    for k in range(courses):
        t0, t1 = max(0.0, k - LAP) / courses, (k + 1) / courses         # each lies a little over the one below, so no gap shows where stretches meet
        a, c, d, e = p + (s - p) * t0, q + (r - q) * t0, q + (r - q) * t1, p + (s - p) * t1
        foot = y0 + (y1 - y0) * t0
        pieces = max(1, round(float(np.linalg.norm(c - a)) / PIECE_M))
        cuts = [0.0, *((j + 0.3 * (k % 3)) / pieces for j in range(1, pieces)), 1.0]
        for j, (u0, u1) in enumerate(zip(cuts, cuts[1:])):
            shade = SHADES[(k * 5 + j * 3 + int(abs(p[0]))) % len(SHADES)]
            pts = [b.p(a + (c - a) * u0, foot), b.p(a + (c - a) * u1, foot),
                   b.p(e + (d - e) * u1, y0 + (y1 - y0) * t1), b.p(e + (d - e) * u0, y0 + (y1 - y0) * t1)]
            b.face(pts, QUAD if np.linalg.norm(d - e) > 1e-6 else [(0, 1, 2)], tuple(min(255, int(v * shade)) for v in look.roof), (out[0], 1.0, -out[1]))


def shingled(b: Builder, rect, angle, eave: float, pitch: float, look: Look) -> None:
    """A hipped roof over a rectangle, in courses of shingles."""
    x0, y0, x1, y1 = rect
    half = min(x1 - x0, y1 - y0) / 2
    low = unrotate(np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]), angle)
    high = unrotate(np.array([(x0 + half, y0 + half), (x1 - half, y0 + half), (x1 - half, y1 - half), (x0 + half, y1 - half)]), angle)
    for i in range(4):
        j = (i + 1) % 4
        shingles(b, (low[i], low[j]), (high[i], high[j]), eave, eave + pitch * half, look)

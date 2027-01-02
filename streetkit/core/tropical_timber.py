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
TIMBER = (132, 98, 84)
PANEL = (122, 138, 132)          # behind the crossed rails
FRAME = (226, 226, 220)
SOFFIT = (104, 86, 76)
BOARD_M, COURSE_M = 0.42, 0.9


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


def shingled(b: Builder, rect, angle, eave: float, pitch: float, look: Look) -> None:
    """A hipped roof over a rectangle in courses of shingles, each a shade lighter or darker than the next."""
    x0, y0, x1, y1 = rect
    half = min(x1 - x0, y1 - y0) / 2
    rows = max(2, int(half / COURSE_M))
    for k in range(rows):
        i, j = half * k / rows, half * (k + 1) / rows
        low = unrotate(np.array([(x0 + i, y0 + i), (x1 - i, y0 + i), (x1 - i, y1 - i), (x0 + i, y1 - i)]), angle)
        high = unrotate(np.array([(x0 + j, y0 + j), (x1 - j, y0 + j), (x1 - j, y1 - j), (x0 + j, y1 - j)]), angle)
        shade = tuple(min(255, int(v * (1.0 + 0.07 * ((k * 7) % 3 - 1)))) for v in look.roof)
        for s in range(4):
            t = (s + 1) % 4
            out = np.array([low[t][1] - low[s][1], low[s][0] - low[t][0]])
            out = out / max(np.linalg.norm(out), 1e-9)
            b.face([b.p(low[s], eave + pitch * i), b.p(low[t], eave + pitch * i), b.p(high[t], eave + pitch * j), b.p(high[s], eave + pitch * j)],
                   QUAD if np.linalg.norm(high[t] - high[s]) > 1e-6 else [(0, 1, 2)], shade, (out[0], 1.0, -out[1]))

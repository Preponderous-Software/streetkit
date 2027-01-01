"""The garden bungalows of an old beach resort, and a tower's round lanais ("style": "tropical").

A `building=bungalow` is drawn from its tags, which say what a survey measured, not from the lidar again:

    roof:shape=hipped     a house under a hipped roof. `direction` is the compass bearing its lanai end faces: there the
                          walls stand back behind posts, with a stair up to a railed lanai on a second storey.
    roof:shape=skillion   a low wing leaning on a house. Its roof falls towards `roof:direction` and to both ends.
    roof:shape=flat       a covered lanai along a house, open on posts towards `roof:direction`, with sliding doors behind.
                          With `lanai=walled` a dining terrace: a low timber wall between the posts, and tall glass behind.

`height` is the roof's top and `roof:height` its rise. The footprint is the roof's outline; the walls stand inside it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .buildings import GLASS, Builder, Look, footprint_rects, inset_ring, parse_length, rect_roof, signed_area

OVERHANG_M = 0.8
FASCIA_M = 0.28               # the board along the eave
LANAI_M = 2.6                 # how deep the lanai end is, and a covered lanai
FLOOR_M = 2.7                 # the second storey's floor
RAIL_M = 1.0
POST_M = 0.2
POSTS_APART_M = 3.8
TIMBER = (132, 98, 84)
PANEL = (122, 138, 132)          # behind the crossed rails
REDWOOD = (176, 112, 88)
FRAME = (226, 226, 220)
SOFFIT = (104, 86, 76)

GROUND_M = 4.5                # a tower's ground floor, below its round lanais
ROUND_W, ROUND_OUT = 3.6, 1.5
ROUND_STOREY = 2.7
END_M, BAY_W = 30.0, 3.7      # a wall shorter than this is a tower's end, with lanais this wide
ROUND_PARTS = 5
RAILING = (74, 68, 64)
QUAD = [(0, 1, 2), (0, 2, 3)]


@dataclass
class Bungalow:
    shape: str                # hipped, skillion or flat
    rise: float
    faces: tuple | None       # unit east, north
    walled: bool = False


def bearing(value: str | None):
    try:
        a = math.radians(float(value))
    except (TypeError, ValueError):
        return None
    return math.sin(a), math.cos(a)


def settle(plan, tags: dict) -> bool:
    """Makes the plan of a footprint a bungalow's. False when it is not tagged as one, or not fully."""
    if tags.get("building") != "bungalow":
        return False
    shape, height = tags.get("roof:shape"), parse_length(tags.get("height"))
    rise = parse_length(tags.get("roof:height")) or 0.0
    faces = bearing(tags.get("direction") if shape == "hipped" else tags.get("roof:direction"))
    rects = footprint_rects(plan.ring, plan.angle)
    square = len(plan.ring) == 4
    if shape not in ("hipped", "skillion", "flat") or not height or not rects or plan.holes:
        return False
    if shape != "hipped" and (faces is None or not square):
        return False
    plan.special = Bungalow(shape, rise, faces if square else None, tags.get("lanai") == "walled")
    plan.source, plan.style, plan.rects, plan.steps, plan.towers = "tags", "hip" if shape == "hipped" else shape, rects, [], []
    plan.eave = height - rise
    plan.pitch = rise / (max(min(x1 - x0, y1 - y0) for x0, y0, x1, y1 in rects) / 2)
    return True


# ------------------------------------------------------------------------------------------------ parts

def _both(b: Builder, pts, rgb, n) -> None:
    b.face(pts, QUAD, rgb, n)
    b.face(pts, QUAD, rgb, tuple(-v for v in n))


def _post(b: Builder, at, y0: float, y1: float, half: float = POST_M / 2, rgb=TIMBER) -> None:
    x, y = at
    b.walls([(x - half, y - half), (x + half, y - half), (x + half, y + half), (x - half, y + half)], y0, y1, rgb)


def _slab(b: Builder, ring, y0: float, y1: float, top, edge) -> None:
    b.walls(ring, y0, y1, edge)
    b.flat(ring, y1, top)
    b.flat(ring, y0, SOFFIT, down=True)


def _strip(b: Builder, p, q, yp: float, yq: float, out, wide: float = 0.08) -> None:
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
    _both(b, [b.p(p, y + 0.1), b.p(q, y + 0.1), b.p(q, y + RAIL_M), b.p(p, y + RAIL_M)], PANEL, (out[0], 0.0, -out[1]))
    _strip(b, p, q, y + RAIL_M, y + RAIL_M, out, 0.12)
    bays = max(1, round(length / 1.9))
    for k in range(bays):
        a, c = p + (q - p) * (k / bays), p + (q - p) * ((k + 1) / bays)
        _strip(b, a, c, y + 0.14, y + RAIL_M - 0.06, out)
        _strip(b, a, c, y + RAIL_M - 0.06, y + 0.14, out)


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


def _eave(b: Builder, ring, y: float) -> None:
    b.walls(ring, y - FASCIA_M, y, TIMBER)
    b.flat(ring, y - FASCIA_M, SOFFIT, down=True)


def _turned(ring, faces) -> np.ndarray:
    """The four corners, counter-clockwise, beginning with the two of the wall that faces `faces`."""
    ring = np.asarray(ring, float)
    if signed_area(ring) < 0:
        ring = ring[::-1]
    d = np.roll(ring, -1, axis=0) - ring
    out = np.column_stack([d[:, 1], -d[:, 0]]) / np.linalg.norm(d, axis=1)[:, None]
    return np.roll(ring, -int(np.argmax(out @ np.asarray(faces))), axis=0)


def _moved(corners, front: float, ends: float, back: float = 0.0) -> np.ndarray:
    """A turned rectangle with its front, its two ends and its back moved in."""
    p, q, r, s = corners
    along, deep = (q - p) / np.linalg.norm(q - p), (s - p) / np.linalg.norm(s - p)
    return np.array([p + along * ends + deep * front, q - along * ends + deep * front, r - along * ends - deep * back, s + along * ends - deep * back])


# ------------------------------------------------------------------------------------------------ the three shapes

def draw(mesh, plan, look: Look) -> None:
    b = Builder(mesh)
    {"hipped": _house, "skillion": _wing, "flat": _covered}[plan.special.shape](b, plan, look)


def _house(b: Builder, plan, look: Look) -> None:
    g, eave = plan.ground, plan.ground + plan.eave
    upstairs = plan.eave > FLOOR_M + 2.0
    lanai = plan.special.faces is not None
    if lanai:
        roof = _turned(plan.ring, plan.special.faces)
        walls = _moved(roof, OVERHANG_M + LANAI_M, OVERHANG_M, OVERHANG_M)
    else:
        walls = inset_ring(plan.ring, OVERHANG_M)
        walls = plan.ring if walls is None else walls
    b.walls(walls, plan.base, eave - FASCIA_M, look.wall)
    _eave(b, plan.ring, eave)
    for rect in plan.rects:
        rect_roof(b, rect, plan.angle, np.zeros(2), eave, plan.pitch, "hip", look)
    n = len(walls)
    for i in range(n):
        a, c = walls[i], walls[(i + 1) % n]
        front = lanai and i == 0
        for y in ([g, g + FLOOR_M] if upstairs else [g]):
            if front:
                openings(b, a, c, y + 0.05, y + 2.1, 2.2, 5.0)
            else:
                openings(b, a, c, y + 0.85, y + 2.05, 1.3, 3.3)
    if not lanai:
        return
    edge = _moved(roof, 0.45, 0.45)
    p, q = edge[0], edge[1]
    wp, wq = walls[0], walls[1]
    ends = [(wp + (p - wp) * 1.0), (wq + (q - wq) * 1.0)]
    posts = max(1, round(float(np.linalg.norm(q - p)) / POSTS_APART_M))
    for k in range(posts + 1):
        _post(b, p + (q - p) * (k / posts), plan.base, eave - FASCIA_M)
    if upstairs:
        y = g + FLOOR_M
        side_p, side_q = _moved(roof, OVERHANG_M + LANAI_M, 0.45)[:2]
        _slab(b, np.array([ends[0], ends[1], side_q, side_p]), y - 0.3, y, PANEL, TIMBER)
        crossed_rail(b, p, q, y)
        crossed_rail(b, side_p, p, y)
        crossed_rail(b, q, side_q, y)
        along = (wq - wp) / np.linalg.norm(wq - wp)                         # the stair, against the wall under the lanai
        out = np.array([along[1], -along[0]])
        foot, head = wp + along * 0.6 + out * 0.15, wp + along * 5.0 + out * 0.15
        ramp = [b.p(foot, g), b.p(head, y - 0.3), b.p(head + out * 1.1, y - 0.3), b.p(foot + out * 1.1, g)]
        _both(b, ramp, TIMBER, (0.0, 1.0, 0.0))


def _wing(b: Builder, plan, look: Look) -> None:
    g, eave, top = plan.ground, plan.ground + plan.eave, plan.ground + plan.eave + plan.special.rise
    p, q, r, s = roof = _turned(plan.ring, plan.special.faces)
    along = (q - p) / np.linalg.norm(q - p)
    deep = float(np.linalg.norm(s - p))
    inset = along * min(deep, float(np.linalg.norm(q - p)) / 2 - 0.1)
    out = np.array([along[1], -along[0]])
    b.face([b.p(p, eave), b.p(q, eave), b.p(r - inset, top), b.p(s + inset, top)], QUAD, look.roof, (out[0], 1.0, -out[1]))
    b.face([b.p(s, eave), b.p(p, eave), b.p(s + inset, top)], [(0, 1, 2)], look.roof, (-along[0], 1.0, along[1]))
    b.face([b.p(q, eave), b.p(r, eave), b.p(r - inset, top)], [(0, 1, 2)], look.roof, (along[0], 1.0, -along[1]))
    _eave(b, roof, eave)
    walls = _moved(roof, OVERHANG_M, OVERHANG_M)
    b.walls(walls, plan.base, eave - FASCIA_M, look.wall)
    head = min(2.05, plan.eave - FASCIA_M - 0.05)
    openings(b, walls[0], walls[1], g + 0.7, g + head, 1.3, 3.4)
    for i in (1, 3):
        openings(b, walls[i], walls[(i + 1) % 4], g + 0.7, g + head, 1.3, 9.0)


def _covered(b: Builder, plan, look: Look) -> None:
    g, top = plan.ground, plan.ground + plan.eave
    roof = _turned(plan.ring, plan.special.faces)
    walled = plan.special.walled
    timber = look.wall if walled else TIMBER
    _slab(b, roof, top - FASCIA_M, top, look.roof, timber)
    deep = float(np.linalg.norm(roof[3] - roof[0]))
    walls = _moved(roof, deep - 1.0 if walled else min(LANAI_M, deep * 0.6), 0.5)
    b.walls(walls, plan.base, top - FASCIA_M, look.wall)
    openings(b, walls[0], walls[1], g + (0.7 if walled else 0.05), g + (plan.eave - 0.6 if walled else 2.1), 3.5 if walled else 2.3, 3.8)
    edge = _moved(roof, 0.3, 0.3)
    posts = max(1, round(float(np.linalg.norm(edge[1] - edge[0])) / POSTS_APART_M))
    for k in range(posts + 1):
        _post(b, edge[0] + (edge[1] - edge[0]) * (k / posts), plan.base, top - FASCIA_M, rgb=timber)
    if walled:
        _low_walls(b, edge, walls, plan.base, g + 0.95)


def _low_walls(b: Builder, edge, walls, base: float, top: float) -> None:
    """A timber wall about a terrace, with a way in at the middle of its front."""
    p, q = edge[0], edge[1]
    way = (q - p) / np.linalg.norm(q - p) * 1.4
    mid = (p + q) / 2
    for a, c in ((walls[0], p), (p, mid - way), (mid + way, q), (q, walls[1])):
        along = (c - a) / np.linalg.norm(c - a)
        side = np.array([along[1], -along[0]]) * 0.12
        ring = np.array([a + side, c + side, c - side, a - side])
        b.walls(ring, base, top, REDWOOD)
        b.flat(ring, top, REDWOOD)


# ------------------------------------------------------------------------------------------------ round lanais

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
                    _both(b, [b.p(at, floor_y + GROUND_M), b.p(at + out * 0.4, floor_y + GROUND_M), b.p(at + out * 0.4, top_y), b.p(at, top_y)], look.wall,
                          (along[0], 0.0, -along[1]))
            for s in range(storeys):
                y = floor_y + GROUND_M + s * tall
                b.wall(mid - along * (wide / 2 - 0.25), mid + along * (wide / 2 - 0.25), y + 0.05, y + tall - 0.45, RECESS, push=0.03)
                _round(b, curve, y, look)
            _round(b, curve, top_y - 0.1, look, rail=False)                       # a canopy over the top one


def _round(b: Builder, curve, y: float, look: Look, rail: bool = True) -> None:
    fan = [(0, j, j + 1) for j in range(1, len(curve) - 1)]
    b.face([b.p(p, y) for p in curve], fan, look.wall, (0, 1, 0))
    b.face([b.p(p, y - 0.35) for p in curve], fan, look.wall, (0, -1, 0))
    for p, q in zip(curve, curve[1:]):
        b.wall(p, q, y - 0.35, y + 0.2, look.wall)
        if rail:
            d = (q - p) / np.linalg.norm(q - p)
            _both(b, [b.p(p, y + 0.2), b.p(q, y + 0.2), b.p(q, y + 1.05), b.p(p, y + 1.05)], RAILING, (d[1], 0.0, d[0]))

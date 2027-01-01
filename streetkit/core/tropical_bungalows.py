"""The garden bungalows of an old beach resort, and a tower's round lanais ("style": "tropical").

A `building=bungalow` is drawn from its tags, which say what a survey measured, not from the lidar again:

    roof:shape=hipped     a house under a hipped roof. `direction` is the compass bearing its lanai end faces: there the
                          walls stand back behind posts, with a railed lanai on a second storey and a stair behind a
                          screen of slats with a blank sign on it. At the other end the second storey has a row of wide
                          windows, over a terrace with sliding doors.
    roof:shape=skillion   a low wing leaning on a house. Its roof falls towards `roof:direction` and to both ends.
                          With a `direction`, the end that faces that way has the door, and the other end sliding doors.
    roof:shape=flat       a covered lanai along a house, open on posts towards `roof:direction`, with sliding doors behind.
                          With `lanai=walled` a dining terrace: a low timber wall between the posts, and tall glass behind.

`height` is the roof's top and `roof:height` its rise. The footprint is the roof's outline; the walls stand inside it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import tropical_garden as garden
from .buildings import GLASS, Builder, Look, footprint_rects, inset_ring, parse_length, signed_area, unrotate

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
SIDE_M = 1.9                  # how far a house's roof stands out at its long sides
UNDER_M = 2.2                 # how far the ground floor stands back at its back, under the second storey
BOARD_M, COURSE_M = 0.42, 0.9
FRONT_M = 0.9                 # how far inside the roof's edge the front posts stand
SCREEN_M, SLAT_M = 3.4, 0.2   # the slatted screen before the stair
SIGN_M, SIGN = 0.55, (214, 200, 180)
DOOR = (44, 50, 50)
DOOR_W, DOOR_H = 0.95, 2.05
LANTERN_M, LANTERN_UP = 0.14, 1.75     # the light beside a door, and how high it hangs


@dataclass
class Bungalow:
    shape: str                # hipped, skillion or flat
    rise: float
    faces: tuple | None       # unit east, north
    walled: bool = False
    front: tuple | None = None  # of a wing: where the front of its house looks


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
    plan.special = Bungalow(shape, rise, faces if square else None, tags.get("lanai") == "walled",
                            bearing(tags.get("direction")) if shape == "skillion" else None)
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


def _house(b: Builder, plan, look: Look) -> None:
    g, eave = plan.ground, plan.ground + plan.eave
    upstairs = plan.eave > FLOOR_M + 2.0
    lanai = plan.special.faces is not None
    _eave(b, plan.ring, eave)
    for rect in plan.rects:
        shingled(b, rect, plan.angle, eave, plan.pitch, look)
    if not lanai:
        walls = inset_ring(plan.ring, OVERHANG_M)
        walls = plan.ring if walls is None else walls
        b.walls(walls, plan.base, eave - FASCIA_M, look.wall)
        for a, c in zip(walls, np.roll(walls, -1, axis=0)):
            boards(b, a, c, g, eave - FASCIA_M, look)
            for y in ([g, g + FLOOR_M] if upstairs else [g]):
                openings(b, a, c, y + 0.85, y + 2.05, 1.3, 3.3)
        return
    roof = _turned(plan.ring, plan.special.faces)
    front = OVERHANG_M + LANAI_M
    upper = _moved(roof, front, SIDE_M, OVERHANG_M)
    lower = _moved(roof, front, SIDE_M, OVERHANG_M + (UNDER_M if upstairs else 0.0))
    b.walls(lower, plan.base, g + FLOOR_M if upstairs else eave - FASCIA_M, look.wall)
    for i in range(4):
        a, c = lower[i], lower[(i + 1) % 4]
        boards(b, a, c, g, g + FLOOR_M - 0.3, look)
        if i == 2:
            openings(b, a, c, g + 0.05, g + 2.1, 2.3, 4.3)
        elif i == 0:                                                         # two rooms, each with a door beside the screen and windows
            _rooms(b, a, c, g, SCREEN_M / 2 + 0.6, (SCREEN_M / 2 + 1.5, SCREEN_M / 2 + 2.4), 0.6)
        else:
            openings(b, a, c, g + 0.85, g + 2.05, 1.3, 3.3)
    if upstairs:
        _upstairs(b, plan, look, roof, upper, eave - FASCIA_M)
    else:
        edge = _moved(roof, FRONT_M, SIDE_M)
        _posts(b, edge[0], edge[1], plan.base, eave - FASCIA_M)


def _door(b: Builder, a, c, at: float, y: float, high: float = DOOR_H) -> None:
    """A door in the wall from a to c, `at` metres from the wall's middle."""
    along = (c - a) / np.linalg.norm(c - a)
    mid, half = (a + c) / 2 + along * at, along * DOOR_W / 2
    b.wall(mid - half, mid + half, y, y + high, DOOR, push=0.03)
    lantern, wide = mid - half - along * 0.25, along * LANTERN_M / 2
    b.wall(lantern - wide, lantern + wide, y + LANTERN_UP, y + LANTERN_UP + 0.24, garden.GLOBE, push=0.1)


def _rooms(b: Builder, a, c, y: float, door: float, windows: tuple, wide: float) -> None:
    """The front of two rooms side by side, each the other's mirror image: a door and windows, so far from the wall's middle."""
    along = (c - a) / np.linalg.norm(c - a)
    reach = float(np.linalg.norm(c - a)) / 2
    for side in (-1, 1):
        _door(b, a, c, side * door, y)
        for at in windows:
            if at + wide / 2 < reach:
                mid = (a + c) / 2 + along * side * at
                openings(b, mid - along * (wide / 2 + 0.4), mid + along * (wide / 2 + 0.4), y + 0.85, y + 2.05, wide, 9.0)


def _seats(b: Builder, a, c, y: float) -> None:
    """Chairs on a lanai, under the windows of its two rooms; none where the lanai is too short."""
    along = (c - a) / np.linalg.norm(c - a)
    out, at = np.array([along[1], -along[0]]), SCREEN_M / 2 + 1.95
    if np.linalg.norm(c - a) / 2 > at + 0.85:
        for side in (-1, 1):
            garden.sitting(b, (a + c) / 2 + along * (side * at) + out * 0.5, along, out, y)


def _posts(b: Builder, p, q, y0: float, y1: float) -> None:
    posts = max(1, round(float(np.linalg.norm(q - p)) / POSTS_APART_M))
    for k in range(posts + 1):
        _post(b, p + (q - p) * (k / posts), y0, y1)


def _upstairs(b: Builder, plan, look: Look, roof, upper, top: float) -> None:
    """The second storey: a railed lanai with a stair at its front, and at the back a row of wide windows over a sheltered terrace."""
    g, y = plan.ground, plan.ground + FLOOR_M
    b.walls(upper, y, top, look.wall)
    b.flat(upper, y - 0.3, SOFFIT, down=True)
    for i in range(4):
        a, c = upper[i], upper[(i + 1) % 4]
        boards(b, a, c, y, top, look)
        b.wall(a, c, y - 0.3, y + 0.02, TIMBER, push=0.04)
        if i == 0:
            _rooms(b, a, c, y, SCREEN_M / 2 + 0.6, (SCREEN_M / 2 + 2.0,), 1.2)
            _seats(b, a, c, y)
        elif i == 2:
            openings(b, a, c, y + 0.75, y + 2.0, 1.9, 2.15)
        else:
            openings(b, a, c, y + 0.85, y + 2.05, 1.3, 3.3)
    back = _moved(roof, 0.0, SIDE_M + 0.1, OVERHANG_M + 0.1)
    _posts(b, back[2], back[3], plan.base, y - 0.3)
    p, q = _moved(roof, FRONT_M, SIDE_M)[:2]
    wp, wq = upper[0], upper[1]
    _slab(b, np.array([p, q, wq, wp]), y - 0.3, y, PANEL, TIMBER)
    along = (q - p) / np.linalg.norm(q - p)
    out = np.array([along[1], -along[0]])
    mid = (p + q) / 2
    left, right = mid - along * SCREEN_M / 2, mid + along * SCREEN_M / 2
    for a, c in ((wp, p), (p, left), (right, q), (q, wq)):
        crossed_rail(b, a, c, y)
    for at in (p, left, right, q):
        _post(b, at, plan.base, top)
    slats = int(SCREEN_M / SLAT_M)                                           # the screen of slats in the middle, from the ground to the eave
    for k in range(1, slats):
        a = left + along * (SCREEN_M * k / slats - 0.045)
        _both(b, [b.p(a, g), b.p(a + along * 0.09, g), b.p(a + along * 0.09, top), b.p(a, top)], TIMBER, (out[0], 0.0, -out[1]))
    half = along * SIGN_M / 2
    b.wall(mid - half, mid + half, y - 0.35, y - 0.35 + SIGN_M, SIGN, push=0.08)
    steps, run = 12, (SCREEN_M - 0.5) / 12                                   # and the stair behind it
    foot, rise = (wp + wq) / 2 - along * (SCREEN_M / 2 - 0.25) + out * 0.15, FLOOR_M - 0.3
    for k in range(steps):
        a, h = foot + along * (run * k), g + rise * (k + 1) / steps
        _slab(b, np.array([a, a + out * 1.1, a + out * 1.1 + along * run * 1.2, a + along * run * 1.2])[::-1], h - 0.05, h, TIMBER, TIMBER)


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
    for i in (0, 1, 3):
        boards(b, walls[i], walls[(i + 1) % 4], g, eave - FASCIA_M, look)
    head = min(2.05, plan.eave - FASCIA_M - 0.05)
    openings(b, walls[0], walls[1], g + 0.7, g + head, 1.3, 3.4)
    for i, looks in ((1, along), (3, -along)):
        a, c = walls[i], walls[(i + 1) % 4]
        facing = 0.0 if plan.special.front is None else float(np.dot(looks, plan.special.front))
        if facing > 0.5:
            _door(b, a, c, 0.0, g, head)
        elif facing < -0.5:
            openings(b, a, c, g + 0.05, g + head, 2.3, 9.0)
        else:
            openings(b, a, c, g + 0.7, g + head, 1.3, 9.0)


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

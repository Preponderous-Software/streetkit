"""The garden bungalows of an old beach resort ("style": "tropical").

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
from .buildings import Builder, Look, footprint_rects, inset_ring, parse_length
from .tropical_timber import (FASCIA_M, PANEL, QUAD, SOFFIT, TIMBER, boards, both, crossed_rail, eave_board, moved, openings, post, shingled, slab,
                              turned)

OVERHANG_M = 0.8
LANAI_M = 2.6                 # how deep the lanai end is, and a covered lanai
FLOOR_M = 2.7                 # the second storey's floor
POSTS_APART_M = 3.8
REDWOOD = (176, 112, 88)
SIDE_M = 1.9                  # how far a house's roof stands out at its long sides
UNDER_M = 2.2                 # how far the ground floor stands back at its back, under the second storey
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


# ------------------------------------------------------------------------------------------------ the three shapes

def draw(mesh, plan, look: Look) -> None:
    b = Builder(mesh)
    {"hipped": _house, "skillion": _wing, "flat": _covered}[plan.special.shape](b, plan, look)


def _house(b: Builder, plan, look: Look) -> None:
    g, eave = plan.ground, plan.ground + plan.eave
    upstairs = plan.eave > FLOOR_M + 2.0
    lanai = plan.special.faces is not None
    eave_board(b, plan.ring, eave)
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
    roof = turned(plan.ring, plan.special.faces)
    front = OVERHANG_M + LANAI_M
    upper = moved(roof, front, SIDE_M, OVERHANG_M)
    lower = moved(roof, front, SIDE_M, OVERHANG_M + (UNDER_M if upstairs else 0.0))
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
        edge = moved(roof, FRONT_M, SIDE_M)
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
        post(b, p + (q - p) * (k / posts), y0, y1)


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
    back = moved(roof, 0.0, SIDE_M + 0.1, OVERHANG_M + 0.1)
    _posts(b, back[2], back[3], plan.base, y - 0.3)
    p, q = moved(roof, FRONT_M, SIDE_M)[:2]
    wp, wq = upper[0], upper[1]
    slab(b, np.array([p, q, wq, wp]), y - 0.3, y, PANEL, TIMBER)
    along = (q - p) / np.linalg.norm(q - p)
    out = np.array([along[1], -along[0]])
    mid = (p + q) / 2
    left, right = mid - along * SCREEN_M / 2, mid + along * SCREEN_M / 2
    for a, c in ((wp, p), (p, left), (right, q), (q, wq)):
        crossed_rail(b, a, c, y)
    for at in (p, left, right, q):
        post(b, at, plan.base, top)
    slats = int(SCREEN_M / SLAT_M)                                           # the screen of slats in the middle, from the ground to the eave
    for k in range(1, slats):
        a = left + along * (SCREEN_M * k / slats - 0.045)
        both(b, [b.p(a, g), b.p(a + along * 0.09, g), b.p(a + along * 0.09, top), b.p(a, top)], TIMBER, (out[0], 0.0, -out[1]))
    half = along * SIGN_M / 2
    b.wall(mid - half, mid + half, y - 0.35, y - 0.35 + SIGN_M, SIGN, push=0.08)
    steps, run = 12, (SCREEN_M - 0.5) / 12                                   # and the stair behind it
    foot, rise = (wp + wq) / 2 - along * (SCREEN_M / 2 - 0.25) + out * 0.15, FLOOR_M - 0.3
    for k in range(steps):
        a, h = foot + along * (run * k), g + rise * (k + 1) / steps
        slab(b, np.array([a, a + out * 1.1, a + out * 1.1 + along * run * 1.2, a + along * run * 1.2])[::-1], h - 0.05, h, TIMBER, TIMBER)


def _wing(b: Builder, plan, look: Look) -> None:
    g, eave, top = plan.ground, plan.ground + plan.eave, plan.ground + plan.eave + plan.special.rise
    p, q, r, s = roof = turned(plan.ring, plan.special.faces)
    along = (q - p) / np.linalg.norm(q - p)
    deep = float(np.linalg.norm(s - p))
    inset = along * min(deep, float(np.linalg.norm(q - p)) / 2 - 0.1)
    out = np.array([along[1], -along[0]])
    b.face([b.p(p, eave), b.p(q, eave), b.p(r - inset, top), b.p(s + inset, top)], QUAD, look.roof, (out[0], 1.0, -out[1]))
    b.face([b.p(s, eave), b.p(p, eave), b.p(s + inset, top)], [(0, 1, 2)], look.roof, (-along[0], 1.0, along[1]))
    b.face([b.p(q, eave), b.p(r, eave), b.p(r - inset, top)], [(0, 1, 2)], look.roof, (along[0], 1.0, -along[1]))
    eave_board(b, roof, eave)
    walls = moved(roof, OVERHANG_M, OVERHANG_M)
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
    roof = turned(plan.ring, plan.special.faces)
    walled = plan.special.walled
    timber = look.wall if walled else TIMBER
    slab(b, roof, top - FASCIA_M, top, look.roof, timber)
    deep = float(np.linalg.norm(roof[3] - roof[0]))
    walls = moved(roof, deep - 1.0 if walled else min(LANAI_M, deep * 0.6), 0.5)
    b.walls(walls, plan.base, top - FASCIA_M, look.wall)
    openings(b, walls[0], walls[1], g + (0.7 if walled else 0.05), g + (plan.eave - 0.6 if walled else 2.1), 3.5 if walled else 2.3, 3.8)
    edge = moved(roof, 0.3, 0.3)
    posts = max(1, round(float(np.linalg.norm(edge[1] - edge[0])) / POSTS_APART_M))
    for k in range(posts + 1):
        post(b, edge[0] + (edge[1] - edge[0]) * (k / posts), plan.base, top - FASCIA_M, rgb=timber)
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

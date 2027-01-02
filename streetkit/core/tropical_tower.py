"""A hotel tower with round lanais ("style": "tropical").

    lanai=round          every room has a lanai of its own: a slab with a round front behind a thin dark railing, a glass door narrower than
                         the room, and plain wall about it. On the long walls they stand in pairs with a wall between the two
    lanai:ends=270       only the short wall that looks that way (a compass bearing) has lanais too, a row of them side by side; without the
                         tag both ends have them
    shaft:direction=170  a lift shaft stands at the long wall that looks that way, as a plain box above the roof and below it a flat strip of wall with
                         one small window a storey. `shaft:width` and `shaft:depth` are its size, `shaft:height` its top above the ground, and
                         `shaft:offset` how far its middle is from the wall's, to the right as seen from outside. All in metres

The outline is that of the walls: the lanais stand out from it. A short wall beside a row of end lanais has a narrow window at their corner.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .buildings import GLASS, Builder, Look, parse_length
from .tropical_timber import bearing, both

GROUND_M = 4.5                # a tower's ground floor, below its round lanais
ROUND_STOREY = 2.7
LONG_M, END_M = 30.0, 7.0     # a wall this long has pairs of lanais; a shorter one, down to END_M, is a tower's end
ROOM_M, PAIR_M = 4.2, 7.9     # the least a single lanai takes of a wall, and a pair
WIDE, OUT, SIDE = 3.3, 1.5, 0.5     # a lanai's width, how far its front stands out, and its two sides
AT_FIN = 1.15                 # how far a lanai of a pair stands out where the wall between the two is
BAY_W, END_SIDE = 3.7, 0.45   # the lanais across an end
ROUND_PARTS = 5
SLAB, CURB, RAIL_M = 0.35, 0.16, 1.05
RAILING = (46, 44, 44)
RAIL_WIDE, BAR_WIDE, BARS_APART = 0.09, 0.045, 0.42
DOOR_W, DOOR_H = 2.0, 2.2
DOOR_FRAME = (52, 54, 58)
DAY_GLASS = (114, 127, 144)   # what glass high up shows by day: the sky
STAIR_W, STAIR_H = 1.0, 1.9   # the windows of the shaft
CORNER_W = 1.3                # and those beside the end lanais
VENT = 0.35


@dataclass
class Shaft:
    faces: tuple              # unit east, north
    offset: float
    width: float
    depth: float
    height: float


@dataclass
class Tower:
    end: tuple | None         # the way the only end with lanais looks; None: both have them
    shaft: Shaft | None


def settle(plan, tags: dict) -> bool:
    """Makes the plan of a footprint a tower's. False when the map does not say that its lanais are round."""
    if tags.get("lanai") != "round":
        return False
    size = [parse_length(tags.get(f"shaft:{k}")) for k in ("width", "depth", "height")]
    faces = bearing(tags.get("shaft:direction"))
    shaft = Shaft(faces, parse_length(tags.get("shaft:offset")) or 0.0, *size) if faces and all(size) else None
    plan.special = Tower(bearing(tags.get("lanai:ends")), shaft)
    if shaft and plan.style == "flat":             # measured for this outline: it wins over the blocks the lidar shows
        ring = np.asarray(plan.ring, float)
        a, along, out, length = max((w for w in map(_wall, ring, np.roll(ring, -1, axis=0)) if looks(w[2], faces)), key=lambda w: w[3], default=(None,) * 4)
        if a is not None:
            p = a + along * (length / 2 + shaft.offset - shaft.width / 2)
            q = p + along * shaft.width
            plan.steps = [(np.array([p, q, q - out * shaft.depth, p - out * shaft.depth]), shaft.height)]
    return True


def _wall(a, c) -> tuple:
    """A wall from a to c: where it begins, the way it runs, the way it looks, and its length."""
    a, c = np.asarray(a, float), np.asarray(c, float)
    length = float(np.linalg.norm(c - a))
    along = (c - a) / max(length, 1e-9)
    return a, along, np.array([along[1], -along[0]]), length


def looks(out, faces) -> bool:
    return float(np.dot(out, faces)) > 0.9


def facade(tower: Tower):
    """Puts a tower's lanais on the walls of a ring. To be called as `buildings.windows` is; what stands on the roof stays plain."""
    def draw(b: Builder, ring, floor_y, top_y, look: Look, party, street_side, start_floor: int = 0) -> None:
        if not start_floor:
            _facade(b, tower, np.asarray(ring, float), floor_y, top_y, look, party)
    return draw


def _facade(b: Builder, tower: Tower, ring, floor_y: float, top_y: float, look: Look, party) -> None:
    from .tropical_buildings import RECESS

    count = max(1, int((top_y - floor_y - GROUND_M + 0.3) // ROUND_STOREY))
    tall = (top_y - floor_y - GROUND_M) / count
    floors = [floor_y + GROUND_M + k * tall for k in range(count)]
    walls = [_wall(a, c) for a, c in zip(ring, np.roll(ring, -1, axis=0))]
    ends = [END_M <= w[3] < LONG_M and (tower.end is None or looks(w[2], tower.end)) for w in walls]
    joint = tuple(int(v * 0.86) for v in look.wall)
    for i, (a, along, out, length) in enumerate(walls):
        c = a + along * length
        if length >= END_M and not party(a, c):                                        # a low neighbour hides the ground floor alone
            b.wall(a + along * 0.5, c - along * 0.5, floor_y + 0.3, floor_y + GROUND_M - 1.0, RECESS, push=0.03)
        for y in floors:                                                               # the line of each floor across the plain wall
            b.wall(a, c, y - 0.14, y - 0.04, joint, push=0.02)
        if length >= LONG_M:
            shaft = tower.shaft if tower.shaft and looks(out, tower.shaft.faces) else None
            _long(b, a, along, out, length, shaft, floors, tall, top_y, look)
        elif ends[i]:
            _end(b, a, along, out, length, floors, tall, top_y, look)
        elif length > 2 * CORNER_W:
            for beside, at in ((ends[i - 1], 0.3 + CORNER_W / 2), (ends[(i + 1) % len(walls)], length - 0.3 - CORNER_W / 2)):
                for y in floors if beside else ():
                    _pane(b, a + along * at, along, CORNER_W, y + 0.1, y + DOOR_H)


def rooms(length: float, shaft: Shaft | None) -> list:
    """Where the lanais of a long wall are: (middle, which side the wall between a pair is on: -1, 1 or 0 for a single one). Without a shaft
    only pairs; beside a shaft a single one first, and pairs from there to the corner."""
    def pairs(start: float, end: float) -> list:
        count = max(0, int((end - start) // PAIR_M))
        mids = [start + (end - start) / count * (k + 0.5) for k in range(count)]
        return [(mid - side * WIDE / 2, side) for mid in mids for side in (1, -1)]

    if shaft is None:
        return pairs(0.0, length)
    left, right = length / 2 + shaft.offset - shaft.width / 2, length / 2 + shaft.offset + shaft.width / 2
    single = [(at, 0) for at, room in ((left - ROOM_M / 2, left), (right + ROOM_M / 2, length - right)) if room >= ROOM_M]
    return pairs(0.0, left - ROOM_M) + single + pairs(right + ROOM_M, length)


def outline(fin: int) -> list:
    """A lanai seen from above, along the wall and out from it. At the wall between a pair (`fin`) it stands out further than at its free end."""
    left, right = (AT_FIN if fin == side else SIDE for side in (-1, 1))
    out = []
    for t in np.linspace(0, 1, ROUND_PARTS + 1):
        low = left + (right - left) * t
        out.append(((t - 0.5) * WIDE, low + (OUT - (left + right) / 2) * math.sin(math.pi * t)))
    return [(-WIDE / 2, 0.0), *out, (WIDE / 2, 0.0)]


def _long(b: Builder, a, along, out, length: float, shaft, floors, tall: float, top_y: float, look: Look) -> None:
    for at, fin in rooms(length, shaft):
        mid = a + along * at
        curve = [mid + along * u + out * v for u, v in outline(fin)]
        for y in floors:
            _pane(b, mid + along * 0.15 * -fin, along, DOOR_W, y + 0.05, y + DOOR_H, parted=True)
            _lanai(b, curve, y, look, skip=fin)
        _lanai(b, curve, top_y - 0.1, look, rail=False)                                # a canopy over the top one
        if fin == 1:
            _fin(b, mid + along * WIDE / 2, along, out, AT_FIN + 0.04, floors[0] - SLAB, top_y, look)
    if shaft:
        middle = a + along * (length / 2 + shaft.offset)
        for y in floors:
            _pane(b, middle, along, STAIR_W, y + 0.35, y + 0.35 + STAIR_H)
            vent = middle + along * (STAIR_W / 2 + 0.5)
            b.wall(vent, vent + along * VENT, y + STAIR_H, y + STAIR_H + VENT, DOOR_FRAME, push=0.02)


def _end(b: Builder, a, along, out, length: float, floors, tall: float, top_y: float, look: Look) -> None:
    """Lanais side by side across an end, thin walls between them."""
    count = max(1, round(length / BAY_W))
    wide = length / count
    bow = [(-math.cos(t) * wide / 2, END_SIDE + math.sin(t) * (OUT - END_SIDE)) for t in np.linspace(0, math.pi, ROUND_PARTS + 1)]
    for k in range(count):
        mid = a + along * (wide * (k + 0.5))
        curve = [mid + along * u + out * v for u, v in [(-wide / 2, 0.0), *bow, (wide / 2, 0.0)]]
        for y in floors:
            _pane(b, mid, along, wide - 1.2, y + 0.05, y + DOOR_H, parted=True)
            _lanai(b, curve, y, look)
        _lanai(b, curve, top_y - 0.1, look, rail=False)
        if k:
            _fin(b, mid - along * wide / 2, along, out, END_SIDE, floors[0], top_y, look)


def _pane(b: Builder, mid, along, wide: float, y0: float, y1: float, parted: bool = False) -> None:
    """Glass in a dark frame, one room's. An app that lights it at night lays the light on GLASS, 6 cm before it: the sky's colour is behind that light,
    and the bar down the middle (`parted`) in front of it."""
    half = along * wide / 2
    b.wall(mid - half, mid + half, y0, y1, DOOR_FRAME, push=0.02)
    inner = half - along * 0.06
    b.wall(mid - inner, mid + inner, y0 + 0.06, y1 - 0.06, GLASS, push=0.03)
    b.wall(mid - inner, mid + inner, y0 + 0.06, y1 - 0.06, DAY_GLASS, push=0.05)
    if parted:
        b.wall(mid - along * 0.04, mid + along * 0.04, y0, y1, DOOR_FRAME, push=0.11)


def _fin(b: Builder, at, along, out, deep: float, y0: float, y1: float, look: Look) -> None:
    both(b, [b.p(at, y0), b.p(at + out * deep, y0), b.p(at + out * deep, y1), b.p(at, y1)], look.wall, (along[0], 0.0, -along[1]))


def _lanai(b: Builder, curve, y: float, look: Look, rail: bool = True, skip: int = 0) -> None:
    """A slab, and a thin rail on bars along its edge; not along the side (`skip`, -1 the first or 1 the last) where the wall between a pair is."""
    fan = [(0, j, j + 1) for j in range(1, len(curve) - 1)]
    b.face([b.p(p, y) for p in curve], fan, look.wall, (0, 1, 0))
    b.face([b.p(p, y - SLAB) for p in curve], fan, look.wall, (0, -1, 0))
    edges = list(zip(curve, curve[1:]))[1 if skip == -1 else 0:-1 if skip == 1 else None]
    for p, q in edges:
        b.wall(p, q, y - SLAB, y + CURB, look.wall)
        if rail:
            b.wall(p, q, y + RAIL_M - RAIL_WIDE, y + RAIL_M, RAILING)
            d = q - p
            bars = max(1, round(float(np.linalg.norm(d)) / BARS_APART))
            half = d / np.linalg.norm(d) * BAR_WIDE / 2
            for k in range(bars):
                at = p + d * ((k + 0.5) / bars)
                b.wall(at - half, at + half, y + CURB, y + RAIL_M - RAIL_WIDE, RAILING)

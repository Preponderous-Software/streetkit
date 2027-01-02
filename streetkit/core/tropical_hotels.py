"""The big hotels of a tropical resort coast whose map says what their balconies are like ("style": "tropical").

    lanai=open       a balcony (lanai) a storey along the long walls, each behind a railing, parted into rooms by walls that reach
                     to the edge of the floor
    lanai=band       the same behind solid pale parapets that run unbroken from end to end; the parting walls stand back

The outline is that of the roof, as a survey from the air sees it: the walls of the rooms stand LANAI_M inside it, so a lanai is a
real hollow with its own shadow. Short end walls are plain, with one window a storey; with `lanai:ends=yes` they have lanais too.
Heights, and blocks that stand higher than the rest, are the lidar's or those of `height`. `building:levels` says how many storeys there
are when that gives each a likely height; otherwise they are counted from the height.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .buildings import GLASS, MAX_PITCH, Builder, Look, inset_ring, parapet, parse_length, rect_roof
from .lidar import edge_distance
from .mesh import clean_ring

LANAI_M = 1.5                 # how deep a lanai is
DEPTHS = (LANAI_M, 1.0, 0.6)  # what is tried where an outline is too crooked for the full depth
LOBBY_M = 3.6                 # the ground floor
STOREY_M = 2.85               # the others, where the levels do not say
LIKELY_M = (2.5, 3.4)
HOUSE_M = 8.0                 # up to this eave it is a house of flats, with lanais on the ground floor too
SLAB_M = 0.3
TOP_M = 0.5                   # the edge of the roof
PARAPET_M = 0.7
RAIL_M = 1.0
SLOPES_M = (7.0, 5.5, 4.0, 2.5, 1.2)    # how far a slope runs in from the eave
BAY_M = 4.2                   # from one parting wall to the next: a room
FIN_M = 0.18
SAME_WALL = 0.9               # the cosine of the turn up to which two walls are one: about 25 degrees
LONG_WALL = 0.6               # a wall at least this share of the longest has lanais, and one that runs the same way as the longest
LONG_M = 5.0                  # and none shorter than this has
EDGE_M, EDGE_SHARE = 3.0, 0.7    # a "treetop" this near to a hotel's wall and this share of its height or more is its own railing or eave
ROOMS_ABOVE_M = 5.0           # a block standing this much above the roof has storeys of its own
RECESS = (74, 82, 88)         # as tropical_buildings.RECESS: an app lights it at night
RAILING = (142, 150, 150)     # glass and metal, with the shade behind it
SMOKED = (70, 78, 84)         # dark glass
KINDS = ("open", "band", "glass")
QUAD = [(0, 1, 2), (0, 2, 3)]


@dataclass
class Hotel:
    band: bool
    ends: bool
    levels: float | None
    railing: tuple = RAILING


def settle(plan, tags: dict) -> bool:
    """Makes the plan of a footprint a hotel's. False when the map does not say what its lanais are like."""
    if tags.get("lanai") not in KINDS:
        return False
    plan.special = Hotel(tags["lanai"] == "band", tags.get("lanai:ends") == "yes", parse_length(tags.get("building:levels")), SMOKED if tags["lanai"] == "glass" else RAILING)
    height, rise = parse_length(tags.get("height")), parse_length(tags.get("roof:height")) or 0.0
    if height:                                     # what the map's own file says wins: it was measured for this outline
        plan.eave, plan.steps, plan.towers, plan.source = height - rise, [], [], "tags"
        pitched = tags.get("roof:shape") == "hipped" and rise > 0
        widest = max((min(x1 - x0, y1 - y0) for x0, y0, x1, y1 in plan.rects), default=0.0)
        plan.style = ("hip" if widest else "skeleton") if pitched else "flat"
        plan.pitch = min(MAX_PITCH, 2 * rise / widest) if widest else rise         # of a roof over wings that go several ways, the rise itself
    elif plan.style == "skeleton":
        plan.pitch *= SLOPES_M[-2]
    return True


def with_edges(built, osm, lidar):
    """`built(east, north)`, true at the edges of these hotels too. A laser goes through railings as it does through leaves, so the lidar has the
    rim of a tower for a row of palms as high as the tower."""
    edges = []
    for f in osm.areas:
        if f.tags.get("lanai") in KINDS and f.rings:
            rings = [clean_ring(r) for r in f.rings]
            inside = lidar.cells_in(rings[0])[2]
            if len(inside):
                edges.append((rings, EDGE_SHARE * (parse_length(f.tags.get("height")) or float(np.median(inside)))))
    if not edges:
        return built

    def either(east, north):
        out, height = np.array(built(east, north)), lidar.sample(east, north)[0]
        for rings, high in edges:
            (w, s), (e, n) = rings[0].min(axis=0) - EDGE_M, rings[0].max(axis=0) + EDGE_M
            near = np.flatnonzero((east > w) & (east < e) & (north > s) & (north < n) & (height >= high))
            for ring in rings:
                out[near] |= edge_distance(east[near], north[near], ring) < EDGE_M
        return out

    return either


def draw(mesh, plan, look: Look) -> None:
    b, g, top = Builder(mesh), plan.ground, plan.ground + plan.eave
    _block(b, plan.ring, plan.holes, plan.base, g, top, look, plan.special, LOBBY_M if plan.eave > HOUSE_M else 0.0)
    _roof(b, plan, top, look)
    for corners, high in plan.steps:
        ring = clean_ring(corners)
        if high - plan.eave >= ROOMS_ABOVE_M:
            _block(b, ring, [], top - 0.1, top, g + high, look, plan.special, 0.0)
        else:
            b.walls(ring, top - 0.1, g + high, look.wall)
        b.flat(ring, g + high, look.roof)


def _roof(b: Builder, plan, top: float, look: Look) -> None:
    if plan.style in ("gable", "hip") and plan.rects:
        for rect in plan.rects:
            rect_roof(b, rect, plan.angle, np.zeros(2), top, plan.pitch, plan.style, look)
    elif plan.style == "skeleton":
        _hipped(b, plan.ring, top, plan.pitch, look)
    else:
        b.flat(plan.ring, top, look.roof, plan.holes)
        parapet(b, plan.ring, top, look, PARAPET_M)


def _hipped(b: Builder, ring, eave: float, rise: float, look: Look) -> None:
    """A hipped roof over wings that go several ways: slopes from every wall to an inner outline, as far in as the wings are wide enough for."""
    inner = next((r for d in SLOPES_M if (r := inset_ring(ring, d)) is not None), None)
    if inner is None:
        b.flat(ring, eave, look.roof)
        return
    for i in range(len(ring)):
        j = (i + 1) % len(ring)
        out = np.array([ring[j][1] - ring[i][1], ring[i][0] - ring[j][0]])
        b.face([b.p(ring[i], eave), b.p(ring[j], eave), b.p(inner[j], eave + rise), b.p(inner[i], eave + rise)], QUAD, look.roof, (out[0], 1.0, -out[1]))
    b.flat(inner, eave + rise, look.roof)


def storeys(height: float, lobby: float, levels: float | None) -> tuple[int, float]:
    """How many storeys there are over the ground floor, and how high each is."""
    room = height - TOP_M - lobby
    if levels and lobby and levels >= 2 and LIKELY_M[0] <= room / (levels - 1) <= LIKELY_M[1]:
        return int(levels) - 1, room / (int(levels) - 1)
    count = max(1, round(room / STOREY_M))
    return count, room / count


def long_walls(ring, ends: bool) -> list:
    """For every wall of the ring whether it has lanais, and whether its neighbours before and after go on from it. A curved front is made of
    short walls that turn a little: together they are one."""
    n = len(ring)
    d = np.roll(ring, -1, axis=0) - ring
    length = np.linalg.norm(d, axis=1)
    way = d / np.maximum(length, 1e-9)[:, None]
    joined = [float(way[i] @ way[(i + 1) % n]) > SAME_WALL for i in range(n)]      # wall i goes on into the next
    run = length.copy()
    for i in range(n):
        for step in (1, -1):
            k = i
            while joined[k if step > 0 else k - 1] and (k + step) % n != i:
                k = (k + step) % n
                run[i] += length[k]
    main, straight = way[int(np.argmax(length))], run.max() < 1.2 * length.max()       # a curved hotel has no one way that it runs
    side = lambda i: ends or run[i] >= LONG_WALL * run.max() or (straight and abs(float(way[i] @ main)) > SAME_WALL)
    return [(bool(run[i] >= LONG_M and side(i)), joined[i - 1], joined[i]) for i in range(n)]


def _block(b: Builder, ring, holes, base: float, foot: float, top: float, look: Look, hotel: Hotel, lobby: float) -> None:
    """One block of rooms: its walls and lanais, without a roof."""
    ring = np.asarray(ring, float)
    depth, walls = next(((d, r) for d in DEPTHS if (r := inset_ring(ring, d)) is not None), (0.0, ring))
    count, storey = storeys(top - foot, lobby, hotel.levels)
    b.walls(walls, base, top, look.wall)
    for hole in holes:
        b.walls(hole, base, top, look.wall, inward=True)
    if depth:
        b.flat(ring, top - TOP_M, look.trim, down=True) if not holes else None     # the ceiling over the top lanais
    b.walls(ring, top - TOP_M, top, look.wall)
    floors = [foot + lobby + k * storey for k in range(count)]
    for i, (lanais, before, after) in enumerate(long_walls(ring, hotel.ends)):
        j = (i + 1) % len(ring)
        edge, wall = (ring[i], ring[j]), (walls[i], walls[j])
        if lanais and depth:
            _front(b, edge, wall, (before, after), (base if lobby else foot, top - TOP_M), floors, storey, look, hotel)
            if lobby:
                b.wall(*wall, foot + 0.2, foot + min(2.9, lobby - 0.4), RECESS, push=0.03)
        else:
            b.wall(*edge, base, top - TOP_M, look.wall)
            _end_windows(b, edge, floors)


def _front(b: Builder, edge, wall, joined, span, floors, storey: float, look: Look, hotel: Hotel) -> None:
    """One wall with lanais. `span` is from where to where up the parting walls run."""
    _lanais(b, edge, wall, floors, storey, look, hotel)
    _fins(b, edge, wall, joined, *span, look, hotel.band)


def _lanais(b: Builder, edge, wall, floors, storey: float, look: Look, hotel: Hotel) -> None:
    """Along one wall, on every floor: the glass of the rooms, the floor of the lanai and what stands at its edge."""
    (p, q), (a, c) = edge, wall
    for y in floors:
        b.wall(a, c, y + 0.05, y + storey - SLAB_M - 0.05, RECESS, push=0.03)
        b.face([b.p(a, y - SLAB_M), b.p(c, y - SLAB_M), b.p(q, y - SLAB_M), b.p(p, y - SLAB_M)], QUAD, look.trim, (0, -1, 0))
        b.face([b.p(a, y), b.p(c, y), b.p(q, y), b.p(p, y)], QUAD, look.trim, (0, 1, 0))
        if hotel.band:
            b.wall(p, q, y - SLAB_M, y + RAIL_M, look.wall)
        else:
            b.wall(p, q, y - SLAB_M, y + 0.08, look.wall)
            b.wall(p, q, y + 0.08, y + RAIL_M, hotel.railing, push=-0.06)


def _fins(b: Builder, edge, wall, joined, y0: float, y1: float, look: Look, band: bool) -> None:
    """The walls between the rooms, from the ground to the roof. Where the wall goes on round a bend, the next one draws the last of them."""
    (p, q), (a, c) = edge, wall
    length = float(np.linalg.norm(q - p))
    along = (q - p) / max(length, 1e-9)
    bays = max(1, round(length / BAY_M))
    for k in range(bays if joined[1] else bays + 1):
        t = k / bays
        last = (k == 0 and not joined[0]) or k == bays
        foot, end = a + (c - a) * t, p + (q - p) * t
        if band and not last:
            end = foot + (end - foot) * 0.7
        shift = along * FIN_M / 2
        mid = (shift if k == 0 and not joined[0] else -shift if k == bays else 0.0 * shift)        # a wall's ends stay inside the outline
        foot, end = foot + mid, end + mid
        for side in (-1, 1):
            s = shift * side
            b.face([b.p(foot + s, y0), b.p(end + s, y0), b.p(end + s, y1), b.p(foot + s, y1)], QUAD, look.wall, (along[0] * side, 0.0, -along[1] * side))
        b.wall(end - shift, end + shift, y0, y1, look.wall)


def _end_windows(b: Builder, edge, floors) -> None:
    """One window a storey in the middle of an end wall: a corridor's."""
    p, q = edge
    length = float(np.linalg.norm(q - p))
    if length < 5.0:
        return
    half = (q - p) / length * 0.7
    for y in floors:
        b.wall((p + q) / 2 - half, (p + q) / 2 + half, y + 0.7, y + 2.1, GLASS, push=0.03)

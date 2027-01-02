"""The big hotels of a tropical resort coast whose map says what their balconies are like ("style": "tropical").

    lanai=open       a balcony (lanai) a storey along the long walls, each behind a railing, parted into rooms by walls that reach
                     to the edge of the floor
    lanai=band       the same behind solid pale parapets that run unbroken from end to end; the parting walls stand back
    lanai:railing    the colour of the railings, where it is not that of glass and metal
    lanai:corners=2  this many metres at each end of a wall with lanais are plain wall
    roof:edge:out=2  the roof reaches this far past the lanais, on a slope that flares out under its edge. `roof:edge:height` is how high the
                     upright edge is, and `roof:edge:colour` the colour of both where they are not as the walls. In metres
    building=rooftop a plain box on a roof, as the housing of a lift is, from `min_height` up to `height`

At the back of a lanai is a pale wall with a glass door in it, one to a room.

The outline is that of the roof, as a survey from the air sees it: the walls of the rooms stand LANAI_M inside it, so a lanai is a
real hollow with its own shadow. Short end walls are plain, with one window a storey; with `lanai:ends=yes` they have lanais too, and with
`lanai:ends=plain` not even the windows. A roof that reaches past the lanais is part of the outline, so they stand back from it.
Heights, and blocks that stand higher than the rest, are the lidar's or those of `height`. `building:levels` says how many storeys there
are when that gives each a likely height; otherwise they are counted from the height.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .buildings import GLASS, MAX_PITCH, Builder, Look, inset_ring, parapet, parse_colour, parse_length, rect_roof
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
BAY_M = 4.2                   # from one parting wall to the next: a room, and as wide as kRoomWidth in night_glass.h, so that a room lights from wall to wall
DOOR_SHARE, BAND_SHARE = 0.5, 0.86      # of a room's back wall, how much is glass: behind a railing, and behind a parapet
GLASS_PUSH, WALL_PUSH = 0.03, 0.12      # the glass stands this far out from the back wall, and the wall beside the doors so far that an app's lit
                                        # glass (kGlassLift in night_glass.h) is still behind it
FLARE = 0.4                   # how much a flared roof edge rises for each metre that it reaches out
MOST_CORNER = 0.3             # of a wall's length, at each end
SUNK_M = 1.5                  # how far a box on a roof goes down into it: its own ground is not quite the hotel's
FIN_M = 0.18
SAME_WALL = 0.9               # the cosine of the turn up to which two walls are one: about 25 degrees
LONG_WALL = 0.6               # a wall at least this share of the longest has lanais, and one that runs the same way as the longest
LONG_M = 5.0                  # and none shorter than this has
EDGE_M, EDGE_SHARE = 3.0, 0.7    # a "treetop" this near to a hotel's wall and this share of its height or more is its own railing or eave
ROOMS_ABOVE_M = 5.0           # a block standing this much above the roof has storeys of its own
RECESS = (74, 82, 88)         # as tropical_buildings.RECESS: an app lights it at night. Behind a parapet and in a lobby it is dark
DOOR = (142, 147, 145)        # the glass doors of the rooms, with curtains behind some: lit at night too (kGlassSrgb in night_glass.h)
RAILING = (200, 203, 196)     # glass and metal, pale with the sky in it
SMOKED = (70, 78, 84)         # dark glass
KINDS = ("open", "band", "glass")
QUAD = [(0, 1, 2), (0, 2, 3)]


@dataclass
class Hotel:
    band: bool
    ends: bool
    levels: float | None
    railing: tuple = RAILING
    windows: bool = True                 # on the ends without lanais
    corners: float = 0.0
    out: float = 0.0                     # the roof's edge: how far it reaches, how high it is and its colour
    edge: float = TOP_M
    edge_colour: tuple | None = None

    @property
    def crown(self) -> float:
        """From the top of the building down to the ceiling of the highest lanais."""
        return self.edge + FLARE * self.out if self.out else TOP_M


@dataclass
class Rooftop:
    foot: float


def settle(plan, tags: dict) -> bool:
    """Makes the plan of a footprint a hotel's. False when the map does not say what its lanais are like."""
    if tags.get("building") == "rooftop":
        plan.special, plan.style, plan.source, plan.steps, plan.towers = Rooftop(parse_length(tags.get("min_height")) or 0.0), "flat", "tags", [], []
        plan.eave = parse_length(tags.get("height")) or plan.eave
        return True
    if tags.get("lanai") not in KINDS:
        return False
    length = lambda key: parse_length(tags.get(key)) or 0.0
    railing = parse_colour(tags.get("lanai:railing")) or (SMOKED if tags["lanai"] == "glass" else RAILING)
    plan.special = Hotel(tags["lanai"] == "band", tags.get("lanai:ends") == "yes", parse_length(tags.get("building:levels")), railing, tags.get("lanai:ends") != "plain",
                         length("lanai:corners"), length("roof:edge:out"), length("roof:edge:height") or TOP_M, parse_colour(tags.get("roof:edge:colour")))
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
    if isinstance(plan.special, Rooftop):
        b.walls(plan.ring, g + max(0.0, plan.special.foot - SUNK_M), top, look.wall)
        b.flat(plan.ring, top, look.roof)
        return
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
    elif plan.special.out:
        b.flat(plan.ring, top, look.roof, plan.holes)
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


def storeys(height: float, lobby: float, levels: float | None, crown: float = TOP_M) -> tuple[int, float]:
    """How many storeys there are over the ground floor, and how high each is. `crown` is what the edge of the roof takes."""
    room = height - crown - lobby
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
    ring, low = np.asarray(ring, float), top - hotel.crown
    ring = _roof_edge(b, ring, low, top, look, hotel)
    depth, walls = next(((d, r) for d in DEPTHS if (r := inset_ring(ring, d)) is not None), (0.0, ring))
    count, storey = storeys(top - foot, lobby, hotel.levels, top - low)
    b.walls(walls, base, top, look.wall)
    for hole in holes:
        b.walls(hole, base, top, look.wall, inward=True)
    if depth:
        b.flat(ring, low, look.trim, holes, down=True)                     # the ceiling over the top lanais
    floors = [foot + lobby + k * storey for k in range(count)]
    for i, (lanais, before, after) in enumerate(long_walls(ring, hotel.ends)):
        j = (i + 1) % len(ring)
        edge, wall = (ring[i], ring[j]), (walls[i], walls[j])
        if lanais and depth:
            _front(b, edge, wall, (before, after), (base if lobby else foot, low), floors, storey, look, hotel)
            if lobby:
                b.wall(*wall, foot + 0.2, foot + min(2.9, lobby - 0.4), RECESS, push=0.03)
        else:
            b.wall(*edge, base, low, look.wall)
            if hotel.windows:
                _end_windows(b, edge, floors)


def _roof_edge(b: Builder, ring, low: float, top: float, look: Look, hotel: Hotel) -> np.ndarray:
    """The edge of the roof, from the ceiling of the highest lanais to the top, and the outline of the lanais under it."""
    under = inset_ring(ring, hotel.out) if hotel.out else None
    if under is None:
        b.walls(ring, low, top, look.wall)
        return ring
    colour, foot = hotel.edge_colour or look.wall, top - hotel.edge
    for i in range(len(ring)):
        j = (i + 1) % len(ring)
        away = np.array([ring[j][1] - ring[i][1], ring[i][0] - ring[j][0]])
        b.face([b.p(under[i], low), b.p(under[j], low), b.p(ring[j], foot), b.p(ring[i], foot)], QUAD, colour, (away[0], -1.0, -away[1]))
    b.walls(ring, foot, top, colour)
    return under


def _front(b: Builder, edge, wall, joined, span, floors, storey: float, look: Look, hotel: Hotel) -> None:
    """One wall with lanais. `span` is from where to where up the parting walls run."""
    if hotel.corners:
        edge, wall = _corners(b, edge, wall, joined, span, look, hotel.corners)
    (p, q), (a, c) = edge, wall
    bays = max(1, round(float(np.linalg.norm(c - a)) / BAY_M))
    _lanais(b, edge, wall, floors, storey, look, hotel)
    _back_wall(b, wall, bays, floors[0], span[1], look, BAND_SHARE if hotel.band else DOOR_SHARE)
    _fins(b, edge, wall, joined, *span, look, hotel.band, bays)


def _corners(b: Builder, edge, wall, joined, span, look: Look, wide: float):
    """Plain wall where a wall with lanais begins and ends, and what is left of its two lines between. Not where it goes on round a bend."""
    (p, q), (a, c) = edge, wall
    length = float(np.linalg.norm(q - p))
    along = (q - p) / max(length, 1e-9)
    wide = min(wide, MOST_CORNER * length)
    if not joined[0]:
        end = p + along * wide
        b.wall(p, end, *span, look.wall)
        p, a = end, a + along * float((end - a) @ along)
    if not joined[1]:
        end = q - along * wide
        b.wall(end, q, *span, look.wall)
        q, c = end, c - along * float((c - end) @ along)
    return (p, q), (a, c)


def _back_wall(b: Builder, wall, bays: int, y0: float, y1: float, look: Look, glass: float) -> None:
    """The pale wall between the doors of the rooms, behind every parting wall: one strip from the lowest lanai to the highest, since the floors cut it."""
    a, c = wall
    for k in range(bays + 1):
        t0, t1 = max(0.0, (k - (1 - glass) / 2) / bays), min(1.0, (k + (1 - glass) / 2) / bays)
        b.wall(a + (c - a) * t0, a + (c - a) * t1, y0, y1, look.wall, push=WALL_PUSH)


def _lanais(b: Builder, edge, wall, floors, storey: float, look: Look, hotel: Hotel) -> None:
    """Along one wall, on every floor: the glass of the rooms, the floor of the lanai and what stands at its edge."""
    (p, q), (a, c) = edge, wall
    for y in floors:
        b.wall(a, c, y + 0.05, y + storey - SLAB_M - 0.05, RECESS if hotel.band else DOOR, push=GLASS_PUSH)
        b.face([b.p(a, y - SLAB_M), b.p(c, y - SLAB_M), b.p(q, y - SLAB_M), b.p(p, y - SLAB_M)], QUAD, look.trim, (0, -1, 0))
        b.face([b.p(a, y), b.p(c, y), b.p(q, y), b.p(p, y)], QUAD, look.trim, (0, 1, 0))
        if hotel.band:
            b.wall(p, q, y - SLAB_M, y + RAIL_M, look.wall)
        else:
            b.wall(p, q, y - SLAB_M, y + 0.08, look.wall)
            b.wall(p, q, y + 0.08, y + RAIL_M, hotel.railing, push=-0.06)


def _fins(b: Builder, edge, wall, joined, y0: float, y1: float, look: Look, band: bool, bays: int) -> None:
    """The walls between the rooms, from the ground to the roof. Where the wall goes on round a bend, the next one draws the last of them."""
    (p, q), (a, c) = edge, wall
    length = float(np.linalg.norm(q - p))
    along = (q - p) / max(length, 1e-9)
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

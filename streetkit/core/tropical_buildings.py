"""The buildings of a tropical resort coast ("style": "tropical"): towers in white, cream and sand with a balcony (lanai)
along every storey, and low buildings under hipped roofs of brown, green or grey-blue. Heights and roof shapes stay what the
lidar or the map says; only a low building of which nothing says what its roof is gets a hipped one. Garden bungalows are drawn
by tropical_bungalows.py, a tower's round lanais by tropical_tower.py, hotels whose lanais the map describes by tropical_hotels.py."""

from __future__ import annotations


import numpy as np

from .buildings import MAX_PITCH, STOREY, Builder, Look, footprint_rects, parse_colour, pick, windows
from .buildings import draw as draw_building
from . import tropical_bungalows as bungalows, tropical_bushes as bushes, tropical_garden as garden, tropical_hotels as hotels, tropical_tower as tower

WALLS = [(244, 240, 230), (238, 228, 208), (230, 216, 190), (246, 243, 238), (224, 206, 176), (236, 222, 204)]
ROOFS = [(118, 84, 62), (134, 98, 72), (96, 72, 58), (78, 108, 86), (92, 120, 98), (98, 118, 134), (112, 130, 142)]
FLAT = [(206, 200, 188), (190, 184, 174), (216, 210, 198)]
RECESS = (74, 82, 88)         # the shaded glass behind a lanai
LOW_M = 11.0                  # up to three storeys: a building that would have a pitched roof
HIP_RISE = 0.42               # rise over half the width
LANAI_FROM_M = 8.5            # a wall at least this tall has balconies
LANAI_WALL_M = 7.0            # and at least this long: the short end walls of a tower are plain
NARROW_M = 4.5                # a wall shorter than this has no room for windows
LANAI_M = 1.3                 # how far one stands out
RAIL_M = 1.05                 # its parapet, over the slab
SLAB_M = 0.25
BAY_M = 7.5                   # between the walls that part one lanai from the next


def settle(plan, tags: dict) -> None:
    """Gives a low building a hipped roof where neither the lidar nor the map says what it has."""
    if bungalows.settle(plan, tags) or hotels.settle(plan, tags):
        return
    if tags.get("building") in garden.KINDS + bushes.KINDS:
        plan.special, plan.style, plan.source = tags["building"], "garden", "tags"
        plan.steps, plan.towers = [], []
        return
    tower.settle(plan, tags)
    if plan.source == "lidar" or plan.style != "flat" or plan.holes or "roof:shape" in tags or plan.eave > LOW_M:
        return
    rects = footprint_rects(plan.ring, plan.angle)
    plan.rects = rects
    plan.style, plan.pitch = ("hip", min(MAX_PITCH, HIP_RISE)) if rects else ("skeleton", HIP_RISE)


def look_of(plan, tags: dict, osm_id: str, kind: str, roof_sample, shopfront: bool) -> Look:
    wall = parse_colour(tags.get("building:colour")) or pick(WALLS, osm_id)
    roof = parse_colour(tags.get("roof:colour")) or roof_sample or pick(FLAT if plan.style == "flat" else ROOFS, osm_id + "r")
    trim = tuple(int(0.4 * c + 0.6 * s) for c, s in zip(wall, (250, 248, 242)))
    return Look(wall, roof, trim, kind, shopfront)


def lanai(b: Builder, ring, floor_y, top_y, look: Look, party, street_side, start_floor: int = 0) -> None:
    """A facade as `buildings.windows` is one: on the long walls of a tall building a balcony a storey over a plain ground
    floor, each a dark recess behind a pale parapet, parted into bays; windows on every other wall."""
    tall = top_y - floor_y >= LANAI_FROM_M or start_floor > 0
    long_wall = lambda a, c: tall and look.kind != "shed" and np.linalg.norm(np.asarray(c) - a) >= LANAI_WALL_M and not party(a, c)
    # A tower on a curve or in steps is made of short walls, which carry the bands on without standing out.
    narrow = lambda a, c: tall and look.kind != "shed" and np.linalg.norm(np.asarray(c) - a) < NARROW_M and not party(a, c)
    windows(b, ring, floor_y, top_y, look, lambda a, c: party(a, c) or long_wall(a, c) or narrow(a, c), street_side, start_floor)
    storeys = int((top_y - floor_y + 0.4) // STOREY)
    n = len(ring)
    for i in range(n):
        a, c = np.asarray(ring[i], float), np.asarray(ring[(i + 1) % n], float)
        if narrow(a, c) and np.linalg.norm(c - a) > 0.8:
            for k in range(storeys):
                y = floor_y + k * STOREY
                b.wall(a, c, y + RAIL_M, min(y + STOREY - SLAB_M - 0.1, top_y - 0.1), RECESS, push=0.03)
        if not long_wall(a, c):
            continue
        length = float(np.linalg.norm(c - a))
        along = (c - a) / length
        out = np.array([along[1], -along[0]])
        p, q = a + along * 0.5, c - along * 0.5
        bays = max(1, int(round((length - 1.0) / BAY_M)))
        if start_floor == 0:
            b.wall(p, q, floor_y + 0.3, floor_y + 2.7, RECESS, push=0.03)           # the lobby's glass
        for k in range(0 if start_floor else 1, storeys):
            y = floor_y + k * STOREY
            b.wall(p, q, y + 0.1, min(y + STOREY - SLAB_M - 0.1, top_y - 0.1), RECESS, push=0.03)
            _balcony(b, p, q, out, y, look)
        for k in range(bays + 1):                                                    # the walls between the bays, all the way up
            at = p + (q - p) * (k / bays)
            _fin(b, at, out, along, floor_y if start_floor else floor_y + STOREY, floor_y + storeys * STOREY - 0.1, look.wall)


def _balcony(b: Builder, p, q, out, y: float, look: Look) -> None:
    """A slab with a parapet in front: its front, its two faces and the inside of the parapet."""
    p1, q1 = p + out * LANAI_M, q + out * LANAI_M
    up, low = y + RAIL_M, y - SLAB_M
    away = (out[0], 0.0, -out[1])
    quad = [(0, 1, 2), (0, 2, 3)]
    b.face([b.p(p1, low), b.p(q1, low), b.p(q1, up), b.p(p1, up)], quad, look.trim, away)
    b.face([b.p(p, low), b.p(q, low), b.p(q1, low), b.p(p1, low)], quad, look.wall, (0, -1, 0))
    b.face([b.p(p, y), b.p(q, y), b.p(q1, y), b.p(p1, y)], quad, look.wall, (0, 1, 0))
    p2, q2 = p + out * (LANAI_M - 0.08), q + out * (LANAI_M - 0.08)
    b.face([b.p(p2, y), b.p(q2, y), b.p(q2, up), b.p(p2, up)], quad, look.trim, (-out[0], 0.0, out[1]))


def _fin(b: Builder, at, out, along, y0: float, y1: float, rgb) -> None:
    end = at + out * (LANAI_M - 0.05)
    for side in (-1.0, 1.0):
        face = along * side
        s = face * 0.08
        b.face([b.p(at + s, y0), b.p(end + s, y0), b.p(end + s, y1), b.p(at + s, y1)], [(0, 1, 2), (0, 2, 3)], rgb, (face[0], 0.0, -face[1]))
    s = along * 0.08
    b.face([b.p(end - s, y0), b.p(end + s, y0), b.p(end + s, y1), b.p(end - s, y1)], [(0, 1, 2), (0, 2, 3)], rgb, (out[0], 0.0, -out[1]))


def draw(mesh, plan, look: Look, party, street_side) -> None:
    if isinstance(plan.special, bungalows.Bungalow):
        bungalows.draw(mesh, plan, look)
        return
    if isinstance(plan.special, (hotels.Hotel, hotels.Rooftop)):
        hotels.draw(mesh, plan, look)
        return
    if plan.style == "garden":
        (bushes if plan.special in bushes.KINDS else garden).draw(mesh, plan, plan.special, f"{plan.ring[0][0]:.1f}")
        return
    draw_building(mesh, plan, look, party, street_side, facade=tower.facade(plan.special) if isinstance(plan.special, tower.Tower) else lanai)

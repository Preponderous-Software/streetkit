"""The Cycladic village style ("style": "cyclades" in area.json): whitewashed cubes with flat or barrel-vaulted roofs,
small blue doors and windows, blue domes on churches, a sea where the ground is at sea level and cliffs in bands of
volcanic rock. Without it nothing here runs. Everything is hashed from element ids and world coordinates, so a rebuild
changes nothing and two tiles agree along their shared edge."""

from __future__ import annotations

import math
import zlib

import numpy as np

from .buildings import Builder, Look, footprint_rects, parapet, parse_length, unrotate
from .cyclades_mills import is_windmill, windmill   # is_windmill is also the tile build's
from .cyclades_terraces import arched, floor_of, ledge
from .mesh import points_in_ring, signed_area
from .terrain import BARE_ROCK, SCREE, slope_degrees, value_noise

STYLES = ("", "cyclades")

WHITE = [(244, 242, 236), (240, 237, 229), (247, 245, 241), (236, 234, 228)]
ACCENT = [(234, 194, 134), (216, 138, 108), (236, 214, 184), (206, 148, 132),   # ochre, terracotta, cream, rose
          (240, 206, 194), (242, 220, 160), (190, 210, 228)]                       # blush, butter, pale blue
ACCENT_IN_100 = 15
ROOFS = [(236, 233, 226), (228, 223, 212), (242, 240, 234), (212, 200, 180)]
BLUE = (34, 88, 168)          # doors and shutters
DOME = (28, 80, 170)
CROSS = (246, 246, 242)
SHADOW = (62, 62, 72)         # the opening of a bell wall
PAVING = (214, 208, 196)      # lanes, steps and footways
VILLAGE = (214, 207, 192)     # the ground between the houses, mottled with what else lies there
VILLAGE_PATCHES = [((168, 160, 148), 7.0), ((124, 136, 92), 11.0), ((190, 160, 120), 17.0)]  # stone, gardens, earth
VILLAGE_REACH_M = 8.0         # how far paving reaches from a house, give or take the ragged edge
ROAD = (150, 142, 130)         # pale, dusty tarmac
SEA = (58, 150, 202)
SHORE = (92, 80, 70)
SEA_LEVEL = 0.7               # metres above the geoid: the DEM holds water at 0
SHORE_TOP = 3.0
STOREY = 2.9
PUMICE = (202, 184, 156)      # the pale ash that shows between the grass
SCRUB = (156, 144, 108)        # what a map calls wood or grass is grey-green scrub here
ROCK_FROM, ROCK_FULL = 20.0, 34.0   # degrees: a 30 m DEM smooths a cliff, so its rock starts lower than a mountain's
# Lava, ash and pumice, bottom to top and round again: (metres thick, colour).
BEDS = [(11, (166, 110, 90)), (7, (128, 112, 108)), (9, (184, 134, 100)), (5, (188, 156, 134)), (13, (150, 102, 90)),
        (6, (116, 106, 104)), (8, (172, 114, 90)), (4, (188, 160, 136))]
WORSHIP_BUILDINGS = {"church", "chapel", "cathedral"}
NODE_REACH_M = 4.0            # a place_of_worship node this near a footprint names it a church
TREE_HEIGHT = 3.5


def _hash(key: str) -> int:
    return zlib.crc32(key.encode())


def keep_node(tags: dict) -> dict:
    """The tags a sanitized sample keeps of a node, for this style: that it is a place of worship, and nothing else."""
    return {"amenity": "place_of_worship"} if tags.get("amenity") == "place_of_worship" else {}


def worship_spots(osm) -> list:
    """Where OSM marks a church with something that is not a building: a node, or an area of grounds."""
    spots = [f.point for f in osm.points if f.tags.get("amenity") == "place_of_worship"]
    spots += [tuple(f.rings[0].mean(axis=0)) for f in osm.areas
              if f.tags.get("amenity") == "place_of_worship" and "building" not in f.tags]
    return spots


def keep_way(tags: dict) -> dict:
    """The tags a sanitized sample keeps of a way, for this style, besides the usual ones: that it is a windmill."""
    return {"man_made": "windmill"} if is_windmill(tags) else {}


def is_church(tags: dict, ring_utm: np.ndarray, spots: list) -> bool:
    if tags.get("building") in WORSHIP_BUILDINGS or tags.get("amenity") == "place_of_worship":
        return True
    lo, hi = ring_utm.min(axis=0) - NODE_REACH_M, ring_utm.max(axis=0) + NODE_REACH_M
    for e, n in spots:
        if lo[0] <= e <= hi[0] and lo[1] <= n <= hi[1]:
            if points_in_ring(np.array([e]), np.array([n]), ring_utm)[0]:
                return True
            if np.hypot(*(ring_utm - (e, n)).T).min() <= NODE_REACH_M:
                return True
    return False


def shape(plan, tags: dict, osm_id: str, church: bool, ground: np.ndarray) -> float | None:
    """Makes a planned building a flat-roofed block of one to three storeys, from the ground at its corners. On a slope
    it is seated on a level ledge, whose floor is returned; otherwise it stands clear of what slope there is."""
    h = _hash(osm_id)
    tagged = parse_length(tags.get("height")) or 0
    levels = parse_length(tags.get("building:levels")) or 0
    if tagged:
        eave = tagged
    elif levels:
        eave = levels * STOREY + 0.3
    elif church:
        eave = 4.4
    else:
        eave = STOREY * (1 if h % 100 < 55 else 2) + 0.2 + (h >> 8 & 7) * 0.22
    floor = floor_of(ground)
    plan.ground = floor if floor is not None else plan.ground + 0.7 * max(0.0, float(ground.max()) - plan.ground)
    plan.eave, plan.style, plan.pitch = max(2.4, eave), "flat", 0.0
    plan.rects, plan.steps, plan.towers, plan.roof = [], [], [], None
    return floor


def look_of(tags: dict, osm_id: str, church: bool) -> Look:
    h = _hash(osm_id + "c")
    wall = WHITE[h % len(WHITE)]
    if not church and h % 100 < ACCENT_IN_100:
        wall = ACCENT[(h >> 8) % len(ACCENT)]
    roof = ROOFS[(h >> 16) % len(ROOFS)]
    return Look(wall, roof, WHITE[0], "civic" if church else "house", False)


def vaults(ring: np.ndarray, angle: float, osm_id: str) -> tuple | None:
    """The rectangle a small square house's barrel vault covers, or None for a flat roof."""
    area = abs(signed_area(ring))
    if not 18 <= area <= 130 or _hash(osm_id + "v") % 100 >= 28:
        return None
    rects = footprint_rects(ring, angle)
    if len(rects) != 1:
        return None
    x0, y0, x1, y1 = rects[0]
    return rects[0] if (x1 - x0) * (y1 - y0) < area * 1.12 else None


def vault(b: Builder, rect, angle: float, y: float, look: Look, parts: int = 8) -> None:
    """Half an ellipse along the rectangle's longer side, closed by a whitewashed end at each side."""
    x0, y0, x1, y1 = rect
    along_x = (x1 - x0) >= (y1 - y0)
    half = ((y1 - y0) if along_x else (x1 - x0)) / 2
    mid = (y0 + y1) / 2 if along_x else (x0 + x1) / 2
    rise = min(1.5, half * 0.75)
    u0, u1 = (x0, x1) if along_x else (y0, y1)
    to = lambda u, v: unrotate(np.array([[u, v] if along_x else [v, u]], float), angle)[0]
    profile = [(mid - half * math.cos(math.pi * k / parts), y + rise * math.sin(math.pi * k / parts)) for k in range(parts + 1)]
    for (v0, h0), (v1, h1) in zip(profile, profile[1:]):
        t = (v0 + v1) / 2 - mid
        out = to(0.0, t)
        b.face([b.p(to(u0, v0), h0), b.p(to(u1, v0), h0), b.p(to(u1, v1), h1), b.p(to(u0, v1), h1)],
               [(0, 1, 2), (0, 2, 3)], look.roof, (out[0], half * 0.6, -out[1]))
    for u, side in ((u0, -1.0), (u1, 1.0)):
        out = to(side, 0.0)
        pts = [b.p(to(u, v), h) for v, h in profile]
        b.face(pts, [(0, i, i + 1) for i in range(1, parts)], look.wall, (out[0], 0, -out[1]))


def box(b: Builder, x, y, half_x, half_y, y0, y1, rgb, angle: float) -> None:
    corners = np.array([[-half_x, -half_y], [half_x, -half_y], [half_x, half_y], [-half_x, half_y]])
    ring = unrotate(corners, angle) + (x, y)
    b.walls(ring, y0, y1, rgb)
    b.flat(ring, y1, rgb)


def dome(b: Builder, x: float, y: float, radius: float, base_y: float, angle: float, sides: int = 16, tiers: int = 5) -> None:
    """A white drum with slit windows, a blue hemisphere on it and a small white cross."""
    drum = 0.45 * radius + 0.5
    turns = [2 * math.pi * k / sides for k in range(sides)]
    ring = np.array([(x + radius * math.cos(t), y + radius * math.sin(t)) for t in turns])
    b.walls(ring, base_y - 0.1, base_y + drum, WHITE[0])
    for i in range(0, sides, 2):
        a, c = ring[i], ring[(i + 1) % sides]
        b.wall(a + (c - a) * 0.3, a + (c - a) * 0.7, base_y + drum * 0.25, base_y + drum * 0.75, BLUE, push=0.03)
    b.flat(ring, base_y + drum, WHITE[0])
    r, foot = radius * 0.96, base_y + drum
    height = r * 1.05
    at = lambda i, j: b.p((x + r * math.cos(j * math.pi / 2 / tiers) * math.cos(turns[i % sides]),
                           y + r * math.cos(j * math.pi / 2 / tiers) * math.sin(turns[i % sides])),
                          foot + height * math.sin(j * math.pi / 2 / tiers))
    for j in range(tiers):
        for i in range(sides):
            t = turns[i] + math.pi / sides
            out = (math.cos(t), 0.2 + j / tiers, -math.sin(t))
            if j == tiers - 1:
                b.face([at(i, j), at(i + 1, j), b.p((x, y), foot + height)], [(0, 1, 2)], DOME, out)
            else:
                b.face([at(i, j), at(i + 1, j), at(i + 1, j + 1), at(i, j + 1)], [(0, 1, 2), (0, 2, 3)], DOME, out)
    top = foot + height
    box(b, x, y, 0.18, 0.18, top - 0.1, top + 0.3, CROSS, angle)
    box(b, x, y, 0.07, 0.07, top + 0.3, top + 1.35, CROSS, angle)
    box(b, x, y, 0.36, 0.06, top + 0.85, top + 1.0, CROSS, angle)


def bell_wall(b: Builder, a: np.ndarray, c: np.ndarray, y: float) -> None:
    """A Cycladic bell gable standing on the edge of a church roof: a thin white slab with an arched opening."""
    d = (c - a) / np.linalg.norm(c - a)
    inward = np.array([-d[1], d[0]])
    mid = (a + c) / 2 + inward * 0.2
    angle = math.atan2(d[1], d[0])
    for side in (-0.75, 0.75):
        p = mid + d * side
        box(b, p[0], p[1], 0.3, 0.18, y, y + 1.9, WHITE[0], angle)
    box(b, mid[0], mid[1], 1.05, 0.18, y + 1.9, y + 2.25, WHITE[0], angle)
    box(b, mid[0], mid[1], 0.55, 0.18, y + 2.25, y + 2.65, WHITE[0], angle)
    box(b, mid[0], mid[1], 0.22, 0.14, y + 1.2, y + 1.65, SHADOW, angle)   # the bell


def openings(b: Builder, ring, floor_at, top_y: float, base_y: float, party, street_side) -> None:
    """Small blue windows a storey apart, counted down from the eave so a wall that runs down a slope has them all the
    way, and one blue door on the longest open wall, the one on a street if there is one."""
    walls = []
    n = len(ring)
    for i in range(n):
        a, c = np.asarray(ring[i], float), np.asarray(ring[(i + 1) % n], float)
        length = float(np.linalg.norm(c - a))
        if length >= 1.8 and not party(a, c):
            walls.append((a, c, length))
    if not walls:
        return
    door = max(walls, key=lambda w: (bool(street_side(w[0], w[1])), w[2]))
    for wall in walls:
        a, c, length = wall
        along = (c - a) / length
        floor = max(base_y + 0.4, floor_at((a + c) / 2))
        count = max(1, int((length - 0.6) // 3.0))
        gap = length / count
        door_at = None
        if wall is door and top_y - floor >= 2.2:
            door_at = count // 2
            mid = a + along * (gap * (door_at + 0.5))
            arched(b, mid, along, floor, 1.15, 2.2, BLUE)
        y = top_y - STOREY + 0.9
        while y >= floor + 0.5:
            for k in range(count):
                if k == door_at and y < floor + 2.5:
                    continue
                mid = a + along * (gap * (k + 0.5))
                b.wall(mid - along * 0.38, mid + along * 0.38, y, y + 0.95, BLUE, push=0.03)
            y -= STOREY


def upper_room(b: Builder, plan, osm_id: str, look: Look) -> bool:
    """A second, smaller block set back on part of a flat roof, so a row of houses is not a row of boxes."""
    h = _hash(osm_id + "u")
    rects = footprint_rects(plan.ring, plan.angle) if h % 100 < 34 and not plan.holes else []
    if not rects:
        return False
    x0, y0, x1, y1 = max(rects, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
    if min(x1 - x0, y1 - y0) < 3.6 or max(x1 - x0, y1 - y0) < 6.0:
        return False
    keep = 0.4 + (h >> 8 & 3) * 0.07
    if x1 - x0 >= y1 - y0:
        x0, x1 = (x0, x0 + (x1 - x0) * keep) if h >> 10 & 1 else (x1 - (x1 - x0) * keep, x1)
    else:
        y0, y1 = (y0, y0 + (y1 - y0) * keep) if h >> 10 & 1 else (y1 - (y1 - y0) * keep, y1)
    inner = (x0 + 0.25, y0 + 0.25, x1 - 0.25, y1 - 0.25)
    ring = unrotate(np.array([[inner[0], inner[1]], [inner[2], inner[1]], [inner[2], inner[3]], [inner[0], inner[3]]]), plan.angle)
    eave = plan.ground + plan.eave
    top = eave + 2.4
    wall = WHITE[h % len(WHITE)]
    b.walls(ring, eave, top, wall)
    b.flat(ring, top, look.roof)
    for i in range(4):
        a, c = ring[i], ring[(i + 1) % 4]
        along = (c - a) / np.linalg.norm(c - a)
        if i == h >> 12 & 3:
            arched(b, (a + c) / 2, along, eave, 0.95, 1.9, BLUE)
        else:
            b.wall((a + c) / 2 - along * 0.32, (a + c) / 2 + along * 0.32, eave + 0.9, eave + 1.7, BLUE, push=0.03)
    if h >> 14 & 1:
        vault(b, inner, plan.angle, top, look)
    return True


def chimney(b: Builder, plan, osm_id: str, eave_y: float) -> None:
    """A small whitewashed chimney near a corner of some flat roofs."""
    h = _hash(osm_id + "h")
    if h % 100 >= 34 or plan.holes:
        return
    corner = plan.ring[(h >> 8) % len(plan.ring)]
    x, y = corner + (plan.ring.mean(axis=0) - corner) * 0.22
    if not points_in_ring(np.array([x]), np.array([y]), plan.ring)[0]:
        return
    box(b, x, y, 0.28, 0.28, eave_y, eave_y + 0.95, WHITE[0], plan.angle)
    box(b, x, y, 0.38, 0.38, eave_y + 0.95, eave_y + 1.1, ROOFS[3], plan.angle)


def draw(mesh, plan, tags: dict, osm_id: str, church: bool, floor_at, party, street_side, terrace: float | None = None) -> str:
    """Adds one building. `floor_at(xy)` is the ground (mesh y) under a local point, and `terrace` the floor of the ledge
    it stands on, if it has one. Returns what its roof is."""
    b = Builder(mesh)
    if is_windmill(tags):
        windmill(b, plan.ring, plan.base, plan.ground)
        return "windmill"
    look = look_of(tags, osm_id, church)
    if terrace is not None:
        ledge(b, plan.ring, terrace, floor_at, WHITE[1], PAVING, BLUE)
        ground_at, floor_at = floor_at, lambda p: max(ground_at(p), terrace)
    eave_y = plan.ground + plan.eave
    b.walls(plan.ring, plan.base, eave_y, look.wall)
    for hole in plan.holes:
        b.walls(hole, plan.base, eave_y, look.wall, inward=True)
    openings(b, plan.ring, floor_at, eave_y, plan.base, party, street_side)
    b.flat(plan.ring, eave_y, look.roof, plan.holes)
    rect = None if church or plan.holes else vaults(plan.ring, plan.angle, osm_id)
    if rect:
        vault(b, rect, plan.angle, eave_y, look)
        return "vault"
    if abs(signed_area(plan.ring)) > 25 and not plan.holes:
        parapet(b, plan.ring, eave_y, look, height=0.35, thick=0.22)
    if not church:
        if not upper_room(b, plan, osm_id, look):
            chimney(b, plan, osm_id, eave_y)
        return "flat"
    area = abs(signed_area(plan.ring))
    rects = footprint_rects(plan.ring, plan.angle)
    if rects:
        x0, y0, x1, y1 = max(rects, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
        x, y = unrotate(np.array([[(x0 + x1) / 2, (y0 + y1) / 2]]), plan.angle)[0]
        radius = 0.44 * min(x1 - x0, y1 - y0)
    else:
        x, y = plan.ring.mean(axis=0)
        radius = 0.32 * math.sqrt(area)
    dome(b, float(x), float(y), float(np.clip(radius, 1.5, 4.5)), eave_y, plan.angle)
    n = len(plan.ring)
    ends = [(plan.ring[i], plan.ring[(i + 1) % n]) for i in range(n)]
    ends = [e for e in ends if np.linalg.norm(e[1] - e[0]) >= 3.0]
    if ends:
        a, c = min(ends, key=lambda e: np.linalg.norm(e[1] - e[0]))
        bell_wall(b, np.asarray(a, float), np.asarray(c, float), eave_y)
    return "dome"


def volcanic_tone(east: np.ndarray, north: np.ndarray, height: np.ndarray) -> np.ndarray:
    """The rock of a caldera wall: near-level beds of red, black and ochre, wavy along the cliff and mottled."""
    along = height + 14.0 * (value_noise(east, north, 120.0) - 0.5) + 6.0 * (value_noise(east, north, 23.0) - 0.5)
    tops = np.cumsum([t for t, _ in BEDS])
    bed = np.searchsorted(tops, np.mod(along, tops[-1]), side="right")
    colours = np.array([c for _, c in BEDS], np.float32)[np.minimum(bed, len(BEDS) - 1)]
    shade = 1.0 + 0.36 * (value_noise(east, north, 13.0) - 0.5) + 0.2 * (value_noise(east, north, 3.5) - 0.5)
    mottle = np.clip((value_noise(east + 500.0, north, 27.0) - 0.4) * 2.4, 0.0, 0.8)[..., None]   # scree over the beds
    colours = colours * (1 - mottle) + np.array((160, 122, 102), np.float32) * mottle
    return colours * shade[..., None].astype(np.float32)


def paint_ground(colours: np.ndarray, east: np.ndarray, north: np.ndarray) -> None:
    """Open ground on the island, in place: patches of pale pumice and dark scrub over the dry grass."""
    for rgb, scale, shift in ((PUMICE, 26.0, 900.0), (SCRUB, 11.0, -500.0), (PUMICE, 6.0, 1700.0)):
        share = np.clip((value_noise(east + shift, north, scale) - 0.55) * 3.5, 0.0, 0.75)[..., None]
        colours[:] = np.clip(np.rint(colours * (1 - share) + np.array(rgb, np.float32) * share), 0, 255).astype(np.uint8)


def paint_slopes(colours: np.ndarray, heights: np.ndarray, east: np.ndarray, north: np.ndarray, cell: float,
                 datum: float) -> None:
    """Turns the colour of steep ground to volcanic rock, in place. `heights` has the border row and is above `datum`."""
    slope = slope_degrees(heights, cell)
    share = np.clip((slope - ROCK_FROM) / (ROCK_FULL - ROCK_FROM), 0.0, 1.0)
    share = (share * share * (3 - 2 * share))[..., None]
    rock = volcanic_tone(east, north, heights[1:-1, 1:-1] + datum)
    colours[:] = np.clip(np.rint(colours.astype(np.float32) * (1 - share) + rock * share), 0, 255).astype(np.uint8)


def paint_of(rgb: tuple, east, north, above_sea: np.ndarray, mask: np.ndarray):
    """What a mapped area paints on an island: its rock is the caldera's beds, its greens are dry scrub."""
    if rgb in (BARE_ROCK, SCREE):
        return np.clip(np.rint(volcanic_tone(east[mask], north[mask], above_sea[mask])), 0, 255).astype(np.uint8)
    return SCRUB if rgb[1] > rgb[0] and rgb[1] > rgb[2] else rgb


def paint_sea(colours: np.ndarray, above_sea: np.ndarray, east: np.ndarray, north: np.ndarray) -> None:
    """The sea where the DEM is at sea level, and a band of dark rock just above it, in place."""
    colours[above_sea < SHORE_TOP] = SHORE
    water = above_sea < SEA_LEVEL
    swell = 0.94 + 0.08 * value_noise(east, north, 60.0) + 0.04 * value_noise(east, north, 9.0)
    colours[water] = np.clip(np.array(SEA, np.float32) * swell[water][..., None], 0, 255).astype(np.uint8)


def paint_village(colours: np.ndarray, east: np.ndarray, north: np.ndarray, rings: list) -> None:
    """Stone underfoot around the buildings, in place, with a ragged edge so a village does not end in squares."""
    reach = VILLAGE_REACH_M * (0.35 + 1.1 * value_noise(east, north, 6.0))
    paved = np.zeros(east.shape, bool)
    for ring in rings:
        lo, hi = ring.min(axis=0) - 1.5 * VILLAGE_REACH_M, ring.max(axis=0) + 1.5 * VILLAGE_REACH_M
        cols = np.nonzero((east[0] >= lo[0]) & (east[0] <= hi[0]))[0]
        rows = np.nonzero((north[:, 0] >= lo[1]) & (north[:, 0] <= hi[1]))[0]
        if not len(cols) or not len(rows):
            continue
        window = (slice(rows[0], rows[-1] + 1), slice(cols[0], cols[-1] + 1))
        e, n = east[window], north[window]
        paved[window] |= points_in_ring(e, n, ring) | (distance_to_ring(e, n, ring) <= reach[window])
    colours[paved] = village_tone(east[paved], north[paved])


def distance_to_ring(east: np.ndarray, north: np.ndarray, ring: np.ndarray) -> np.ndarray:
    """Metres from each point to the nearest wall of a footprint."""
    best = np.full(east.shape, np.inf)
    for a, b in zip(ring, np.roll(ring, -1, axis=0)):
        d = b - a
        t = np.clip(((east - a[0]) * d[0] + (north - a[1]) * d[1]) / max(float(d @ d), 1e-9), 0.0, 1.0)
        best = np.minimum(best, np.hypot(east - a[0] - t * d[0], north - a[1] - t * d[1]))
    return best


def village_tone(east: np.ndarray, north: np.ndarray) -> np.ndarray:
    """Pale paving broken by patches of darker stone, small gardens and bare earth."""
    colours = np.full(east.shape + (3,), VILLAGE, np.float32)
    for k, (rgb, scale) in enumerate(VILLAGE_PATCHES):
        share = np.clip((value_noise(east + 300.0 * k, north - 700.0 * k, scale) - 0.6) * 5.0, 0.0, 1.0)[..., None]
        colours = colours * (1 - share) + np.array(rgb, np.float32) * share
    return np.clip(np.rint(colours * (0.95 + 0.1 * value_noise(east, north, 2.5))[..., None]), 0, 255).astype(np.uint8)

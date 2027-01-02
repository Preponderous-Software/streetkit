"""The tropical resort coast ("style": "tropical" in area.json): its ground, and what else of it the map names. Turquoise
water over a sandy shore (tropical_shore.py), watered lawns and golf courses among the buildings, dry golden grass on the
slopes behind, coffee in rows, red-brown earth tracks and swimming pools. Without the style nothing here runs. Everything
is a function of the position and of the map, so a rebuild changes nothing and two tiles agree along their shared edge."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .buildings import Builder, inset_ring, triangulate
from .mesh import clean_ring, points_in_ring, ribbon_stations, signed_area
from .terrain import value_noise
from .tropical_shore import SAND, Field, Grid, Shore, distance_to, mean_near, mix, mottle, paint_shore, shore_of, step, under_water, without_waves

DRY_GRASS, DRY_PALE = (186, 160, 98), (206, 184, 126)      # the slopes in the dry season
DRY_SCRUB = (128, 122, 72)
GULCH = (104, 118, 62)        # what grows where water runs
EARTH = (150, 92, 62)         # red-brown soil: tracks, and between rows of coffee
LAWN, LAWN_PALE = (150, 155, 98), (168, 170, 114)   # Strata darkens what is dark: these come out a good deal deeper
LAWN_DRY = (176, 172, 124)    # where the sun and feet have thinned it
FAIRWAY, FAIRWAY_STRIPE = (142, 158, 98), (156, 169, 108)
GREEN = (150, 176, 116)
BUNKER = (240, 226, 190)
POND = (62, 112, 108)
WOOD = (74, 106, 52)
FIELD = (152, 136, 80)
COFFEE = (52, 88, 44)
PAVED = (150, 146, 138)
BEACH = (210, 190, 154)       # marks the map's sand; the shore paints it (tropical_shore.sand_colour)
POOL = (46, 142, 176)
POOL_DECK = (196, 178, 160)
POOL_DECK_M = 2.6             # metres of deck round a pool
POOL_LIFT = 0.14
EDGE_CELLS = 1.0              # the colours of two areas run into each other over this many cells to each side of the edge
ROAD = (156, 146, 133)        # asphalt bleached by the sun
GUTTER = (196, 176, 152)      # the concrete along its edges
GUTTER_M = 0.45
GUTTER_LIFT = 0.07            # metres above the ground
WALK = (202, 188, 171)        # a path of concrete
OLD_WALK = (160, 150, 134)    # and one that the map says nothing of: most are old, grey-brown and rough
WALK_SURFACES = {"concrete", "paving_stones", "concrete:plates", "sett"}
LANE_M = 3.3                  # metres to a lane of a road whose width the map leaves out
ROOF_FROM_AFAR = (176, 162, 142)

ROW_M = 6.0                   # metres between rows of coffee: a real row is narrower than two terrain samples can show
STRIPE_M = 14.0               # and between a fairway's mown stripes
WATERED_M = 34.0              # lawns reach this far from a building, give or take the ragged edge
WATERED_TOP_M = 90.0          # metres above the sea over which nobody waters
GULCH_REACH_M = 40.0          # a gulch lies this far below the mean of what is around it ...
GULCH_FROM, GULCH_FULL = 1.2, 5.0                         # ... by this many metres
EARTH_SURFACES = {"unpaved", "ground", "dirt", "earth", "clay", "gravel", "compacted", "fine_gravel"}

# What a mapped area is painted, first match first.
AREAS = [
    (lambda t: t.get("golf") in ("water_hazard", "lateral_water_hazard") or t.get("natural") == "water"
        or t.get("landuse") in ("reservoir", "basin"), POND),
    (lambda t: t.get("golf") == "bunker", BUNKER),
    (lambda t: t.get("golf") in ("green", "tee"), GREEN),
    (lambda t: t.get("golf") == "fairway", FAIRWAY),
    (lambda t: t.get("natural") in ("beach", "sand"), BEACH),
    (lambda t: t.get("landuse") == "orchard", COFFEE),
    (lambda t: t.get("natural") in ("wood", "scrub") or t.get("landuse") == "forest", WOOD),
    (lambda t: t.get("amenity") == "parking" or t.get("landuse") in ("industrial", "railway", "construction")
        or t.get("place") == "square", PAVED),
    (lambda t: t.get("landuse") in ("farmland", "farmyard"), FIELD),
    (lambda t: t.get("leisure") in ("golf_course", "park", "garden", "pitch", "recreation_ground")
        or t.get("landuse") in ("grass", "recreation_ground", "cemetery", "village_green"), LAWN),
]
KEEP_WAY = ("golf", "genus", "species", "taxon", "trees")
KEEP_TREE = ("genus", "species", "taxon")


def keep_way(tags: dict) -> dict:
    """The tags a sanitized sample keeps of a way, for this style, besides the usual ones: golf, and what is planted."""
    return {k: tags[k] for k in KEEP_WAY if k in tags}


def keep_node(tags: dict) -> dict:
    """And of a node: what kind of tree it is."""
    return {k: tags[k] for k in KEEP_TREE if k in tags} if tags.get("natural") == "tree" else {}


def painted_areas(osm) -> list:
    """Every area the map paints, as core/tiles.py's `painted_areas` gives them: largest first, so smaller ones lie on top."""
    out = []
    for f in osm.areas:
        if "building" in f.tags:
            continue
        rgb = next((c for test, c in AREAS if test(f.tags)), None)
        if rgb is not None:
            out += [(abs(signed_area(ring)), ring, rgb) for ring in f.rings]
    out.sort(key=lambda t: -t[0])
    return [((r[:, 0].min(), r[:, 1].min(), r[:, 0].max(), r[:, 1].max()), r, c) for _, r, c in out]


@dataclass(frozen=True)
class Ground:
    """What the style knows of an area's ground: fields over the whole of it, shared by every tile and the overview."""
    shore: Shore | None
    watered: Field               # metres from what is watered
    gulch: Field                 # 0..1: how much of a gulch the ground lies in


def ground_of(area, osm, dem) -> Ground:
    grid = Grid(area)
    heights = grid.heights(dem)
    built = [f.rings[0] for f in osm.areas if "building" in f.tags]
    tended = [r for f in osm.areas if f.tags.get("leisure") in ("golf_course", "resort", "park", "garden")
              or f.tags.get("landuse") in ("grass", "residential", "commercial", "retail") for r in f.rings]
    wet = grid.inside(built + tended) & (heights < WATERED_TOP_M)
    reach = 2 * WATERED_M
    watered = distance_to(wet, grid.cell, reach) if wet.any() else np.full(wet.shape, reach)
    around = mean_near(heights, max(1, int(round(GULCH_REACH_M / grid.cell))))
    return Ground(shore_of(area, dem), grid.field(watered), grid.field(step(around - heights, GULCH_FROM, GULCH_FULL)))


def base_colours(ground: Ground, east: np.ndarray, north: np.ndarray) -> np.ndarray:
    """Dry grass on the open slopes, greener in the gulches, and lawn round what people water."""
    tone = mottle(east, north, 30.0)
    colour = mix(np.broadcast_to(np.array(DRY_GRASS, np.float32), east.shape + (3,)), DRY_PALE, tone)
    scrub = step(mottle(east - 700.0, north + 300.0, 24.0), 0.55, 0.75) * 0.55
    colour = mix(colour, DRY_SCRUB, scrub)
    gulch = ground.gulch.at(east, north) * (0.55 + 0.45 * value_noise(east, north, 14.0))
    colour = mix(colour, GULCH, gulch)
    ragged = WATERED_M * (0.55 + 0.9 * mottle(east, north, 24.0))
    lawn = 1.0 - step(ground.watered.at(east, north), 0.7 * ragged, 1.15 * ragged)
    return mix(colour, lawn_colour(east, north), lawn)


def lawn_colour(east: np.ndarray, north: np.ndarray) -> np.ndarray:
    """Grass in soft patches, paler and thinner here and there, with a grain too fine to have a shape."""
    colour = mix(np.broadcast_to(np.array(LAWN, np.float32), east.shape + (3,)), LAWN_PALE, step(mottle(east, north, 14.0), 0.1, 0.9))
    colour = mix(colour, LAWN_DRY, 0.35 * step(mottle(east + 410.0, north - 230.0, 21.0), 0.58, 0.82))
    grain = 0.93 + 0.14 * mottle(east - 90.0, north + 50.0, 4.5)
    return colour * grain[..., None].astype(np.float32)


def long_side(ring: np.ndarray) -> np.ndarray:
    """The unit direction of a ring's longest side: the way its rows run."""
    sides = np.roll(ring, -1, axis=0) - ring
    side = sides[int(np.argmax(np.hypot(sides[:, 0], sides[:, 1])))]
    return side / max(float(np.hypot(*side)), 1e-9)


def area_colours(rgb: tuple, ring: np.ndarray, east: np.ndarray, north: np.ndarray):
    """What a mapped area paints at the points inside it."""
    if rgb == COFFEE or rgb == FAIRWAY:
        along = long_side(ring)
        across = (east - ring[0, 0]) * -along[1] + (north - ring[0, 1]) * along[0]
        if rgb == FAIRWAY:
            band = step(np.abs(((across / STRIPE_M) % 2.0) - 1.0), 0.35, 0.65)
            return mix(np.broadcast_to(np.array(FAIRWAY, np.float32), east.shape + (3,)), FAIRWAY_STRIPE, band)
        row = step(np.abs(((across / ROW_M) % 1.0) - 0.5), 0.12, 0.3)           # 1 between two rows
        shrubs = mix(np.broadcast_to(np.array(COFFEE, np.float32), east.shape + (3,)), GULCH, 0.5 * value_noise(east, north, 7.0))
        return mix(shrubs, EARTH, row * 0.75)
    if rgb == LAWN:
        return lawn_colour(east, north)
    if rgb == FIELD:           # let go to tall grass, a little greener than the open slope
        return mix(np.broadcast_to(np.array(FIELD, np.float32), east.shape + (3,)), DRY_PALE, 0.75 * mottle(east, north, 34.0))
    if rgb == WOOD:
        return np.array(WOOD, np.float32) * (0.8 + 0.4 * mottle(east, north, 11.0))[..., None].astype(np.float32)
    return np.broadcast_to(np.array(rgb, np.float32), east.shape + (3,))


def share_inside(east: np.ndarray, north: np.ndarray, ring: np.ndarray, reach: float) -> np.ndarray:
    """How much of an area each point of a grid has: 1 inside, 0 outside, and between the two within `reach` of its edge. A grid that is
    only ever in or out shows a slanting edge as steps."""
    off = np.full(east.shape, reach, np.float32)
    x, y = east[0], north[:, 0]
    for (x0, y0), (x1, y1) in zip(ring, np.roll(ring, -1, axis=0)):
        cols = np.nonzero((x >= min(x0, x1) - reach) & (x <= max(x0, x1) + reach))[0]
        rows = np.nonzero((y >= min(y0, y1) - reach) & (y <= max(y0, y1) + reach))[0]
        if not len(cols) or not len(rows):
            continue
        near = (slice(rows[0], rows[-1] + 1), slice(cols[0], cols[-1] + 1))
        e, n = east[near] - x0, north[near] - y0
        dx, dy = x1 - x0, y1 - y0
        t = np.clip((e * dx + n * dy) / max(dx * dx + dy * dy, 1e-9), 0.0, 1.0)
        off[near] = np.minimum(off[near], np.hypot(e - t * dx, n - t * dy))
    return 0.5 + np.where(points_in_ring(east, north, ring), off, -off) / (2 * reach)


def paint(ground: Ground, painted: list, above_sea: np.ndarray, east: np.ndarray, north: np.ndarray) -> np.ndarray:
    """The sRGB bytes of every point of a grid: the tiles' and the overview's alike. `east` grows along the columns and
    `north` falls along the rows."""
    colours = base_colours(ground, east, north)
    beach = np.zeros(east.shape, np.float32)
    lo, hi = (east.min(), north.min()), (east.max(), north.max())
    reach = EDGE_CELLS * float(east[0, 1] - east[0, 0])
    for box, ring, rgb in painted:
        box = box[0] - reach, box[1] - reach, box[2] + reach, box[3] + reach
        if box[2] < lo[0] or box[0] > hi[0] or box[3] < lo[1] or box[1] > hi[1]:
            continue
        cols = np.nonzero((east[0] >= box[0]) & (east[0] <= box[2]))[0]
        rows = np.nonzero((north[:, 0] >= box[1]) & (north[:, 0] <= box[3]))[0]
        if not len(cols) or not len(rows):
            continue
        window = (slice(rows[0], rows[-1] + 1), slice(cols[0], cols[-1] + 1))
        e, n = east[window], north[window]
        share = share_inside(e, n, ring, reach)
        inside = share > 0
        if rgb == BEACH:
            beach[window] = np.maximum(beach[window], share)
        colours[window][inside] = mix(colours[window][inside], area_colours(rgb, ring, e[inside], n[inside]), share[inside])
    out = np.clip(np.rint(colours), 0, 255).astype(np.uint8)
    paint_shore(out, ground.shore, above_sea, east, north, beach)
    return out


def way_colour(tags: dict, is_path: bool) -> tuple:
    """A road or a path: red-brown earth where it is not paved."""
    surface = tags.get("surface")
    if surface in EARTH_SURFACES or (tags.get("highway") == "track" and surface is None):
        return EARTH
    if not is_path:
        return ROAD
    return SAND if surface == "sand" else WALK if surface in WALK_SURFACES or tags.get("footway") == "sidewalk" else OLD_WALK


def way_width(tags: dict, usual: float) -> float:
    """A road's width where the map gives none: its lanes', if it counts them. A resort's service road is as wide as a street."""
    lanes = tags.get("lanes", "")
    return max(usual, int(lanes) * LANE_M) if lanes.isdigit() and 1 <= int(lanes) <= 8 else usual


def gutter_quads(line: np.ndarray, width: float):
    """A strip of concrete along each side of a road, in quads like mesh.ribbon_quads."""
    stations = ribbon_stations(line)
    if stations is None:
        return
    pts, side = stations
    for edge in (-0.5 * width - GUTTER_M, 0.5 * width):
        for i in range(len(pts) - 1):
            yield (pts[i] + side[i] * (edge + GUTTER_M), pts[i] + side[i] * edge,
                   pts[i + 1] + side[i + 1] * edge, pts[i + 1] + side[i + 1] * (edge + GUTTER_M))


def pool_rings(osm) -> list:
    return [clean_ring(ring) for f in osm.areas if f.tags.get("leisure") == "swimming_pool" for ring in f.rings]


def draw_pool(mesh, ring_utm: np.ndarray, origin: np.ndarray, ground) -> None:
    """A swimming pool: a level sheet of bright water in a pale deck, standing just clear of the ground under it."""
    ring = ring_utm - origin
    if len(ring) < 3:
        return
    decks = (inset_ring(ring, -share * POOL_DECK_M) for share in (1.0, 0.6, 0.3))    # a winding pool takes only a narrow one
    deck = next((d for d in decks if d is not None), ring)
    under = ground(deck + origin)
    top = float(under.max()) + POOL_LIFT
    b = Builder(mesh)
    b.walls(deck, float(under.min()) - 0.3, top, POOL_DECK)
    _sheet(mesh, b, deck, top, POOL_DECK)
    _sheet(mesh, b, ring, top + 0.04, POOL)


def _sheet(mesh, b: Builder, ring: np.ndarray, y: float, rgb: tuple) -> None:
    """A level polygon out of four-cornered faces, which is all a path mesh holds (lod.paint_ribbons): each triangle with a
    fourth corner in the middle of a side."""
    for i, j, k in triangulate(ring)[1]:
        a, c, d = (np.asarray(ring[n], float) for n in (i, j, k))
        if signed_area(np.array([a, c, d])) < 0:
            c, d = d, c
        mesh.quad(b.p(a, y), b.p(c, y), b.p(d, y), b.p((d + a) / 2, y), rgb)

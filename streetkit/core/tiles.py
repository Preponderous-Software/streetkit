"""Plans the tiles: which buildings, roads, paths and trees fall in which grid square, the terrain under each, and the
low-resolution overview of the whole area. Pure: elevation, lidar and the map arrive as arguments, and a tile sink
(adapters/streetkit_tiles.py for the binary format) writes the result.

A tile's coordinates are local to its north-west corner, so precision does not depend on where on the map the
tile is; the viewer adds the offset when it loads one. Heights are metres above the manifest's datum.
"""

from __future__ import annotations

import math
import multiprocessing
from dataclasses import dataclass, field

import numpy as np

from . import cyclades, tropical, tropical_buildings, tropical_hedges, tropical_hotels, tropical_planting, tropical_trees
from .cyclades_lanes import lane_faces
from .cyclades_terraces import Terrace, carve, floor_of
from .area import Area, tile_north_west, tile_of
from .buildings import colours, draw, parse_length, pick, plan_building
from .context import BuildingContext, Grid
from .trees import CONIFER_CROWN, Stands, leaf_class, mapped_height, treetops
from .mesh import Mesh, clean_ring, points_in_ring, ribbon_quads, signed_area
from .osm_model import OsmData
from .roof_planes import with_plane_roof
from .rocks import IN_MIN, Rocks
from .terrain import BARE_ROCK, OSM_ROCK, SCREE, cliff_ring, despike, ground_colours, paint_slopes, rock_tone
from .trails import TRAIL_HIGHWAYS, trail_style
from .roads import ASPHALT, CONCRETE, ROAD_WIDTHS, draw_roads, is_detailed_way, marking_style
from .workers import workers as worker_count

KINDS = {"buildings": 0, "roads": 1, "paths": 2}

GRASS = (112, 142, 84)
AREA_COLOURS = [
    (lambda t: t.get("natural") == "water" or t.get("landuse") in ("reservoir", "basin") or "water" in t, (72, 108, 138)),
    (lambda t: t.get("natural") in ("wood", "scrub") or t.get("landuse") == "forest", (72, 104, 58)),
    (lambda t: t.get("leisure") in ("park", "garden", "pitch", "recreation_ground", "golf_course")
        or t.get("landuse") in ("grass", "recreation_ground", "cemetery", "meadow"), (100, 148, 76)),
    (lambda t: t.get("amenity") in ("parking", "fuel") or t.get("landuse") in ("commercial", "retail", "industrial", "railway", "construction")
        or t.get("place") == "square", (138, 136, 130)),
    (lambda t: t.get("landuse") == "residential", (118, 146, 90)),
]
PATH_WIDTHS = {"footway": 1.8, "path": 1.5, "cycleway": 2.5, "pedestrian": 4, "steps": 1.5, "track": 3}


@dataclass


class Overview:
    """The whole area at low resolution, always below the detailed tiles so they cover it where they are loaded."""
    east: float                  # UTM of the sample in the north-west corner
    north: float
    cell: float
    heights: np.ndarray          # rows from the north
    colours: np.ndarray          # sRGB bytes


HEIGHT_STEPS = 128.0             # of them a metre, in a tropical tile's ground: finer shows nowhere, and takes a quarter more to download
OVERVIEW_DROP = 1.0              # metres below the lowest detailed ground in reach of a sample
OVERVIEW_MAX_SAMPLES = 1025      # what one Strata terrain tile holds per side
OVERVIEW_ROOF = (120, 112, 104)  # roofs smaller than a sample tint it this colour


def overview_cell(area: Area) -> float:
    """The requested spacing, or the smallest whole number of metres that fits one terrain tile."""
    west, south, east, north = area.bounds()
    return max(area.overview_cell, float(math.ceil(max(east - west, north - south) / (OVERVIEW_MAX_SAMPLES - 1))))


def build_overview(area: Area, osm: OsmData, painted: list, dem, datum: float) -> Overview:
    west, south, east, north = area.bounds()
    cell = overview_cell(area)
    cols, rows = int(math.ceil((east - west) / cell)) + 1, int(math.ceil((north - south) / cell)) + 1
    ex, ny = west + np.arange(cols) * cell, north - np.arange(rows) * cell

    # A cell's lowest ground, sampled at the DEM's own spacing. Each corner takes the lowest of the cells around
    # it, so the interpolated surface stays below the detailed ground everywhere.
    per_cell = max(2, int(round(cell / dem.spacing)))
    fine = (np.arange(per_cell) + 0.5) / per_cell * cell
    lowest = np.empty((rows - 1, cols - 1), dtype=np.float32)
    for r in range(rows - 1):
        gx, gy = np.meshgrid(ex[:-1, None] + fine, ny[r] - fine, sparse=False, indexing="xy")
        lowest[r] = dem.height(gx.reshape(-1), gy.reshape(-1)).reshape(gx.shape).min(axis=0).reshape(-1, per_cell).min(axis=1)
    pad = np.pad(lowest, 1, mode="edge")
    heights = np.minimum.reduce([pad[:-1, :-1], pad[:-1, 1:], pad[1:, :-1], pad[1:, 1:]]) - datum - OVERVIEW_DROP

    gx, gy = np.meshgrid(ex, ny)
    colours = ground_colours(gx, gy, area.ground, GRASS)
    for box, ring, rgb in painted:
        c0, c1 = max(0, int((box[0] - west) // cell)), min(cols - 1, int((box[2] - west) // cell) + 1)
        r0, r1 = max(0, int((north - box[3]) // cell)), min(rows - 1, int((north - box[1]) // cell) + 1)
        if c0 > c1 or r0 > r1:
            continue
        window = (slice(r0, r1 + 1), slice(c0, c1 + 1))
        colours[window][points_in_ring(gx[window], gy[window], ring)] = rgb

    if area.style == "tropical":
        ground = tropical.ground_of(area, osm, dem)
        above_sea = tropical.without_waves(ground.shore, dem.height(gx, gy), gx, gy)
        colours = tropical.paint(ground, painted, above_sea, gx, gy).astype(np.float32)
        if ground.shore is not None:   # the detailed ground goes down under the sea, and this stays below it
            heights = tropical.under_water(heights + datum + OVERVIEW_DROP) - datum - OVERVIEW_DROP
    if area.style == "cyclades":
        shore = dem.height(gx, gy)
        cyclades.paint_sea(flat := np.clip(colours, 0, 255).astype(np.uint8), shore, gx, gy)
        colours = flat.astype(np.float32)

    # Roofs and roads are smaller than a sample, so they tint it by how much of it they cover.
    roofs, roads = np.zeros((rows, cols), np.float32), np.zeros((rows, cols), np.float32)
    def cover(grid, e, n, amount):
        c, r = int(round((e - west) / cell)), int(round((north - n) / cell))
        if 0 <= c < cols and 0 <= r < rows:
            grid[r, c] += amount
    for f in osm.areas:
        if "building" in f.tags:
            ring = f.rings[0]
            cover(roofs, *ring.mean(axis=0), abs(signed_area(ring)))
    for f in osm.lines:
        hw = f.tags.get("highway")
        width = ROAD_WIDTHS.get(hw)
        if width is None or f.line is None:
            continue
        for a, b in zip(f.line, f.line[1:]):
            cover(roads, *((a + b) / 2), float(np.linalg.norm(b - a)) * width)
    roof_rgb, road_rgb = {"cyclades": (cyclades.ROOFS[0], cyclades.ROAD), "tropical": (tropical.ROOF_FROM_AFAR, tropical.ROAD)}.get(
        area.style, (OVERVIEW_ROOF, ASPHALT))
    for grid, rgb in ((roofs, roof_rgb), (roads, road_rgb)):
        # Smoothed over its neighbours, so a suburb reads as an even tone rather than speckle.
        pad = np.pad(grid, 1, mode="edge")
        smooth = sum(pad[1 + dy:rows + 1 + dy, 1 + dx:cols + 1 + dx] for dy in (-1, 0, 1) for dx in (-1, 0, 1)) / 9
        share = np.minimum(1.0, smooth / (cell * cell))[..., None]
        colours = colours * (1 - share) + np.array(rgb, np.float32) * share
    return Overview(float(west), float(north), cell, heights.astype(np.float32), np.clip(colours, 0, 255).astype(np.uint8))


@dataclass


class Tile:
    ix: int
    iy: int
    meshes: dict = field(default_factory=lambda: {k: Mesh() for k in KINDS})
    footprints: list = field(default_factory=list)   # (N,2) UTM
    terraces: list = field(default_factory=list)     # cyclades ledges that reach into the tile (cyclades_terraces.py)
    trees: list = field(default_factory=list)
    rocks: object = None                             # core/rocks.py, when the area asks for real rock shapes
    ground: object = None                            # tropical.Ground, shared by every tile of a tropical area


def _inside(east: float, north: float, area: Area, keys: set) -> tuple[int, int] | None:
    key = tile_of(east, north, area.tile_size)
    return key if key in keys else None


_buildings_shared: dict = {}


def _buildings_of(key) -> tuple:
    """One tile's buildings, planned and drawn: (key, mesh, counts)."""
    import collections

    s = _buildings_shared
    context, mesh, counts = s["context"], Mesh(), collections.Counter()
    for f, ring, holes, tags in s["groups"][key]:
        plan = plan_building(ring, holes, tags, f.osm_id, s["lidar"], s["dem"].height, s["origin"], s["datum"])
        if s["style"] == "cyclades":
            dem, origin, datum = s["dem"], s["origin"], s["datum"]
            church = cyclades.is_church(tags, ring, s["spots"])
            terrace = cyclades.shape(plan, tags, f.osm_id, church, dem.height(ring[:, 0], ring[:, 1]) - datum)
            floor_at = lambda p: float(dem.height(p[0] + origin[0], p[1] + origin[1])) - datum
            counts[f"roof {cyclades.draw(mesh, plan, tags, f.osm_id, church, floor_at, context.party(f), context.street_side, terrace)}"] += 1
            continue
        if s["roof_points"] is not None:
            plan = with_plane_roof(plan, ring, s["origin"], s["roof_points"], s["lidar"])
        if s["style"] == "tropical":
            tropical_buildings.settle(plan, tags)
            look = tropical_buildings.look_of(plan, tags, f.osm_id, context.kind(f, tags, ring), context.roof(f), context.shopfront(f, tags, ring))
            tropical_buildings.draw(mesh, plan, look, context.party(f), context.street_side)
        else:
            look = colours(tags, f.osm_id, context.kind(f, tags, ring), context.roof(f), context.shopfront(f, tags, ring), plan)
            draw(mesh, plan, look, context.party(f), context.street_side)
        counts[f"height from {plan.source}"] += 1
        counts[f"roof {plan.style}" if plan.roof is None else "roof planes"] += 1
        counts["towers"] += len(plan.towers)
        counts["stepped"] += bool(plan.steps)
    return key, mesh, counts


def build_tiles(area: Area, osm: OsmData, dem, lidar=None, roof_colours=None, stats=None, overrides=None,
                roof_points=None) -> tuple[dict, float]:
    """Assigns each feature to the tile holding its centre. Geometry may cross a tile edge, which hides seams.
    With `roof_points` (core/roof_points.py), roofs the points describe better than the lidar grid does are drawn as planes."""
    stats = {} if stats is None else stats
    keys = set(area.tiles())
    tiles = {k: Tile(*k) for k in keys}
    west, south, east, north = area.bounds()
    datum = float(round(float(dem.height((west + east) / 2, (south + north) / 2))))
    ox, on = west, south   # meshes stay in small numbers while they are built

    context = BuildingContext(osm, (ox, on), lidar, roof_colours, overrides)
    groups: dict = {}
    for item in context.drawable():
        ce, cn = item[1].mean(axis=0)
        key = _inside(ce, cn, area, keys)
        if key is not None:
            groups.setdefault(key, []).append(item)
    _buildings_shared.update(groups=groups, context=context, lidar=lidar, dem=dem, origin=np.array([ox, on]), datum=datum,
                             roof_points=roof_points, style=area.style,
                             spots=cyclades.worship_spots(osm) if area.style == "cyclades" else [])
    # Measuring a roof against the lidar is the slow part of a build, so tiles' buildings are planned in forked
    # workers that share everything parsed so far. A tile's buildings go in the same order either way.
    order = sorted(groups)
    workers = worker_count(len(order))
    if workers > 1:
        with multiprocessing.get_context("fork").Pool(workers) as pool:
            done = list(pool.imap_unordered(_buildings_of, order, chunksize=2))
    else:
        done = [_buildings_of(k) for k in order]
    for key, mesh, counts in done:
        tiles[key].meshes["buildings"] = mesh
        for name, n in counts.items():
            context.stats[name] += n
    if area.style == "cyclades":
        _place_terraces(tiles, area, [item for key in order for item in groups[key]], dem, datum)
    for f in context.footprints():
        ce, cn = f.rings[0].mean(axis=0)
        key = _inside(ce, cn, area, keys)
        if key is not None:
            tiles[key].footprints.extend(clean_ring(r) for r in f.rings)
    stats.update(context.stats)

    if area.style == "tropical":
        _place_pools(tiles, area, osm, dem, datum, (ox, on), keys)
        ground = tropical.ground_of(area, osm, dem)
        for tile in tiles.values():
            tile.ground = ground
    detailed = area.roads == "detailed"
    if detailed:
        _place_roads(tiles, area, osm, dem, datum, (ox, on), keys)
    for f in osm.lines:
        hw = f.tags.get("highway")
        if hw is None or f.tags.get("tunnel") in ("yes", "culvert") or f.tags.get("area") == "yes":
            continue
        if detailed and is_detailed_way(f.tags):
            continue
        is_path = hw in PATH_WIDTHS
        width = parse_length(f.tags.get("width")) or PATH_WIDTHS.get(hw) or ROAD_WIDTHS.get(hw)
        if width is None:
            continue
        kind, rgb, lift = ("paths", CONCRETE, 0.20) if is_path else ("roads", ASPHALT, 0.12)
        if area.terrain == "mountain" and hw in TRAIL_HIGHWAYS:
            trail_width, rgb = trail_style(f.tags)
            width = parse_length(f.tags.get("width")) or trail_width
        if area.style == "cyclades":
            rgb = cyclades.ROAD
            if is_path:
                _place_lane(tiles, f.line, width, hw == "steps", dem, datum, (ox, on), keys, area)
                continue
        if area.style == "tropical":
            rgb = tropical.way_colour(f.tags, is_path)
            if not is_path:
                width = parse_length(f.tags.get("width")) or tropical.way_width(f.tags, width)
        pieces = [(quad, lift, rgb) for quad in ribbon_quads(f.line, width)]
        if area.style == "tropical" and rgb == tropical.ROAD:      # lower than the road, so that it runs under the ones it meets
            pieces += [(quad, tropical.GUTTER_LIFT, tropical.GUTTER) for quad in tropical.gutter_quads(f.line, width)]
        for quad, lift, rgb in pieces:
            ce, cn = np.mean(quad, axis=0)
            key = _inside(float(ce), float(cn), area, keys)
            if key is None:
                continue
            pts = np.array(quad)
            ys = dem.height(pts[:, 0], pts[:, 1]) - datum + lift
            corner = [(p[0] - ox, y, -(p[1] - on)) for p, y in zip(pts, ys)]
            a, b, d = (np.array(corner[i]) for i in (0, 1, 3))
            order = corner if np.cross(b - a, d - a)[1] > 0 else corner[::-1]
            tiles[key].meshes[kind].quad(*order, rgb)

    palette = [(84, 118, 62), (98, 132, 70), (74, 108, 58), (108, 136, 74), (88, 114, 70)]
    conifer_palette = [(78, 116, 66), (70, 108, 70), (86, 120, 72), (64, 104, 78), (92, 124, 70)]   # ponderosa and Douglas fir greens
    stands = Stands(osm, default_conifer=area.terrain == "mountain" and area.style != "cyclades")
    mapped, planted = [], []
    palms = area.style == "tropical"
    if palms and lidar is None:      # the survey sees the trees of a row; without one the map's rows are planted
        for f in osm.lines:
            for e, n in tropical_trees.row_points(f.line) if f.tags.get("natural") == "tree_row" else ():
                key = _inside(e, n, area, keys)
                if key is not None:
                    tiles[key].trees.append(tropical_trees.tree(ground, e, n, None, None, f"{e:.0f},{n:.0f}", f.tags))
    for f in osm.points:
        if f.tags.get("natural") != "tree":
            continue
        key = _inside(*f.point, area, keys)
        if key is None:
            continue
        if palms:
            if lidar is None:
                tiles[key].trees.append(tropical_trees.tree(ground, *f.point, parse_length(f.tags.get("height")), None, f.osm_id, f.tags))
            else:
                planted.append(f)
            continue
        height = parse_length(f.tags.get("height")) or (mapped_height(lidar, *f.point) if lidar else None) or (cyclades.TREE_HEIGHT if area.style == "cyclades" else 9.0)
        if stands.conifers(*np.array([[f.point[0]], [f.point[1]]]), [leaf_class(f.tags)])[0]:
            tiles[key].trees.append((*f.point, height, pick(conifer_palette, f.osm_id), height * CONIFER_CROWN, True))
        else:
            tiles[key].trees.append((f.point[0], f.point[1], height, pick(palette, f.osm_id)))
        mapped.append(f.point)
    if lidar is not None:
        near_mapped = Grid()
        for e, n in mapped:
            near_mapped.add((e - 4, n - 4, e + 4, n + 4), (e, n))
        roads = Grid()   # a crown over a road stands at the kerb: its top is no place for a trunk
        for f in osm.lines:
            width = ROAD_WIDTHS.get(f.tags.get("highway"))
            if width and f.tags.get("tunnel") not in ("yes", "culvert"):
                width = parse_length(f.tags.get("width")) or width
                for a, b in zip(f.line, f.line[1:]):
                    roads.add((min(a[0], b[0]) - width, min(a[1], b[1]) - width, max(a[0], b[0]) + width, max(a[1], b[1]) + width),
                              (a, b, width / 2 + 0.8))

        def on_road(e, n) -> bool:
            p = np.array([e, n])
            for a, b, half in roads.near(e, n):
                d = b - a
                u = np.clip(np.dot(p - a, d) / max(np.dot(d, d), 1e-9), 0, 1)
                if np.hypot(*(p - (a + d * u))) < half:
                    return True
            return False

        roofs = tropical_planting.Roofs(lidar, [clean_ring(f.rings[0]) for f in context.footprints()]) if palms else context.built
        built = tropical_hotels.with_edges(roofs, osm, lidar)
        if area.rock_surface:   # what stands on a rock is the rock, not a tree
            rocks = Rocks(osm, lidar)
            for tile in tiles.values():
                tile.rocks = rocks
            walls = built
            built = lambda e, n: walls(e, n) | (rocks.at(e, n) > 0)
        if palms:
            stats.update(_plant(tiles, area, lidar, ground, planted, built, on_road, dem, datum, np.array((ox, on)), keys))
            return tiles, datum
        found = [(e, n, height, crown) for e, n, height, crown in treetops(lidar, built)
                 if not on_road(e, n) and not any(np.hypot(e - me, n - mn) < 4 for me, mn in near_mapped.near(e, n))
                 and _inside(e, n, area, keys) is not None]
        conifer = stands.conifers([t[0] for t in found], [t[1] for t in found])
        for (e, n, height, crown), is_conifer in zip(found, conifer):
            tree = (e, n, height, pick(palette, f"{e:.0f},{n:.0f}"), crown)
            if is_conifer:
                tree = (e, n, height, pick(conifer_palette, f"{e:.0f},{n:.0f}"), min(crown, height * CONIFER_CROWN), True)
            tiles[_inside(e, n, area, keys)].trees.append(tree)
        stats["trees from lidar"] = len(found)
    return tiles, datum


def _plant(tiles: dict, area: Area, lidar, ground, mapped: list, built, on_road, dem, datum: float, origin: np.ndarray, keys: set) -> dict:
    """A tropical area's trees and hedges, from the survey. Returns how many."""
    trees = tropical_planting.trees(ground, lidar, mapped, built, on_road)
    for tree in trees:
        key = _inside(tree[0], tree[1], area, keys)
        if key is not None:
            tiles[key].trees.append(tree)
    hedges = tropical_planting.hedges(ground, lidar, built, on_road)
    for hedge in hedges:
        key = _inside(hedge.east, hedge.north, area, keys)
        if key is not None:
            tropical_hedges.draw(tiles[key].meshes["buildings"], hedge, origin, lambda east, north: dem.height(east, north) - datum)
    return {"trees from lidar": len(trees) - len(mapped), "pieces of hedge": len(hedges)}


def _place_terraces(tiles: dict, area: Area, buildings: list, dem, datum: float) -> None:
    """Each sloping footprint's ledge, listed in every tile whose ground it cuts, so tiles agree along their edges."""
    for _, ring, _, tags in buildings:
        floor = None if cyclades.is_windmill(tags) else floor_of(dem.height(ring[:, 0], ring[:, 1]) - datum)
        if floor is None:
            continue
        lo, hi = ring.min(axis=0) - area.cell, ring.max(axis=0) + area.cell
        for ix, iy in {tile_of(e, n, area.tile_size) for e in (lo[0], hi[0]) for n in (lo[1], hi[1])}:
            if (ix, iy) in tiles:
                tiles[(ix, iy)].terraces.append(Terrace(ring, floor))


def _place_pools(tiles: dict, area: Area, osm: OsmData, dem, datum: float, origin: tuple, keys: set) -> None:
    ground = lambda ring: dem.height(ring[:, 0], ring[:, 1]) - datum
    for ring in tropical.pool_rings(osm):
        key = _inside(*ring.mean(axis=0), area, keys)
        if key is not None:
            tropical.draw_pool(tiles[key].meshes["paths"], ring, np.array(origin), ground)


def _place_lane(tiles: dict, line, width: float, stairs: bool, dem, datum: float, origin: tuple, keys: set, area: Area) -> None:
    ground = lambda east, north: dem.height(east, north) - datum
    for corners, rgb in lane_faces(np.asarray(line, float), width, stairs, ground):
        key = _inside(float(np.mean([c[0] for c in corners])), float(np.mean([c[1] for c in corners])), area, keys)
        if key is None:
            continue
        pts = [(e - origin[0], y, -(n - origin[1])) for e, n, y in corners]
        a, b, d = (np.array(pts[i]) for i in (0, 1, 3))
        normal = np.cross(b - a, d - a)
        if normal[1] < -1e-9:                  # a tread seen from below: turn it over
            pts = pts[::-1]
        tiles[key].meshes["paths"].quad(*pts, rgb)


def _place_roads(tiles: dict, area: Area, osm: OsmData, dem, datum: float, origin: tuple, keys: set) -> None:
    """Detailed roads, each face in the tile holding its centre."""
    style = marking_style(area.marking_style, area.centre_lat, area.centre_lon)
    ground = lambda east, north: dem.height(east, north) - datum
    for face in draw_roads(osm, ground, style):
        key = _inside(*face.points[:, :2].mean(axis=0), area, keys)
        if key is None:
            continue
        corner = [(e - origin[0], y, -(n - origin[1])) for e, n, y in face.points]
        a, b, c = (np.array(corner[i]) for i in (0, 1, 2))
        want = np.array([face.facing[0], face.facing[2], -face.facing[1]])
        order = corner if np.dot(np.cross(b - a, c - a), want) > 0 else corner[::-1]
        tiles[key].meshes[face.kind].face(order, [(0, i, i + 1) for i in range(1, len(order) - 1)], face.rgb)


ROCK_PAINT = (BARE_ROCK, SCREE)


def terrain_grids(area: Area, tile: Tile, osm_painted: list, dem, datum: float):
    size, cell = area.tile_size, area.cell
    samples = int(round(size / cell)) + 1
    tw, tn = tile_north_west(tile.ix, tile.iy, size)
    ticks = np.arange(-1, samples + 1) * cell
    gx, gz = np.meshgrid(tw + ticks, tn - ticks)
    heights = dem.height(gx, gz) - datum
    east, north = gx[1:-1, 1:-1], gz[1:-1, 1:-1]
    colours = np.clip(np.rint(ground_colours(east, north, area.ground, GRASS)), 0, 255).astype(np.uint8)
    if tile.ground is not None:
        above_sea = tropical.without_waves(tile.ground.shore, heights + datum, gx, gz)
        built = tropical.under_water(above_sea) if tile.ground.shore is not None else above_sea
        return samples, (np.round((built - datum) * HEIGHT_STEPS) / HEIGHT_STEPS).astype(np.float32), tropical.paint(tile.ground, osm_painted, above_sea[1:-1, 1:-1], east, north)
    mountain = area.terrain == "mountain"
    island = area.style == "cyclades"
    if mountain:
        heights = despike(heights, cell)
    raised, rocks = None, tile.rocks
    if rocks is not None:   # after the despike, which would take a fin for a fault
        raised = rocks.at(gx, gz)
        heights = heights + raised
    if island:
        carve(heights, gx, gz, tile.terraces)
    # Rock the map names is painted last, over what the slope made of the ground; the rest goes first, so a park does
    # not hide a cliff.
    for rock in ((False, True) if mountain else (None,)):
        for box, ring, rgb in osm_painted:
            if rock is not None and (rgb in ROCK_PAINT) != rock:
                continue
            if box[2] < east.min() or box[0] > east.max() or box[3] < north.min() or box[1] > north.max():
                continue
            mask = points_in_ring(east, north, ring)
            colours[mask] = cyclades.paint_of(rgb, east, north, heights[1:-1, 1:-1] + datum, mask) if island else rgb
        if rock is False:
            if island:
                cyclades.paint_ground(colours, east, north)
                cyclades.paint_slopes(colours, heights, east, north, cell, datum)
            else:
                paint_slopes(colours, heights, east, north, cell)
    if island:
        cyclades.paint_village(colours, east, north, tile.footprints)
        cyclades.paint_sea(colours, heights[1:-1, 1:-1] + datum, east, north)
    if raised is not None:
        stone = raised[1:-1, 1:-1] >= IN_MIN
        colours[stone] = np.clip(np.rint(rock_tone(east, north, heights[1:-1, 1:-1], climb=0.8)), 0, 255).astype(np.uint8)[stone]
    return samples, heights.astype(np.float32), colours


def painted_areas(osm: OsmData, terrain: str = "", style: str = "") -> list:
    """Every area OSM paints, largest first so smaller ones lie on top. A mountain terrain also paints bare rock, scree
    and the strip along a cliff. The tropical style has its own list."""
    if style == "tropical":
        return tropical.painted_areas(osm)
    out = []
    for f in osm.areas:
        if "building" in f.tags:
            continue
        rgb = next((c for test, c in AREA_COLOURS if test(f.tags)), None)
        if terrain == "mountain":
            rgb = OSM_ROCK.get(f.tags.get("natural"), rgb)
        if rgb is None:
            continue
        for ring in f.rings:
            out.append((abs(signed_area(ring)), ring, rgb))
    if terrain == "mountain":
        for f in osm.lines:
            ring = cliff_ring(f.line) if f.tags.get("natural") == "cliff" and f.line is not None else None
            if ring is not None:
                out.append((abs(signed_area(ring)), ring, OSM_ROCK["cliff"]))
    out.sort(key=lambda t: -t[0])
    return [((r[:, 0].min(), r[:, 1].min(), r[:, 0].max(), r[:, 1].max()), r, c) for _, r, c in out]

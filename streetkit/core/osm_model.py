"""OpenStreetMap elements, from any source, into buildings, ways, areas and trees in the grid's projected metres."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..ports.projection import Projection

# What the build reads of an element's tags. Names, addresses and contributor details are not among them, so they
# cannot reach a tile or a committed sample.
KEPT_TAGS = frozenset({"amenity", "area", "building", "building:levels", "height", "highway", "landuse", "leisure",
                       "leaf_type", "natural", "place", "sac_scale", "surface", "tunnel", "type", "water", "width", "wood",
                       # how a road is laid out: lanes, direction, pavements, crossings, bridges
                       "bridge", "crossing", "crossing:markings", "direction", "footway", "lanes", "lanes:backward",
                       "lanes:forward", "layer", "oneway", "sidewalk", "sidewalk:both", "sidewalk:left",
                       "sidewalk:right", "turn:lanes", "turn:lanes:backward", "turn:lanes:forward",
                       # how a building looks: its parts, roof and colours, none of which says who is inside
                       "building:part", "building:min_level", "min_height", "building:colour", "building:material",
                       "roof:shape", "roof:height", "roof:levels", "roof:colour", "roof:material", "roof:direction",
                       "roof:orientation",
                       "lanai"})    # ours, in an area's own map file: "round" balconies of a tower, a "walled" terrace


@dataclass
class Feature:
    osm_id: str
    tags: dict
    rings: list = field(default_factory=list)   # (N,2) UTM east, north: the outer rings
    holes: list = field(default_factory=list)   # inner rings of a multipolygon: courtyards and light wells
    line: np.ndarray | None = None
    point: tuple | None = None


@dataclass
class OsmData:
    areas: list = field(default_factory=list)
    lines: list = field(default_factory=list)
    points: list = field(default_factory=list)


def join_ways(ways: list[list]) -> list[list]:
    """Joins open way segments end to end into closed rings."""
    rings, open_ways = [], [list(w) for w in ways]
    while open_ways:
        cur = open_ways.pop()
        grew = True
        while grew and cur[0] != cur[-1]:
            grew = False
            for i, w in enumerate(open_ways):
                if w[0] == cur[-1]:
                    cur += w[1:]
                elif w[-1] == cur[-1]:
                    cur += w[-2::-1]
                elif w[-1] == cur[0]:
                    cur = w[:-1] + cur
                elif w[0] == cur[0]:
                    cur = w[:0:-1] + cur
                else:
                    continue
                open_ways.pop(i)
                grew = True
                break
        if cur[0] == cur[-1] and len(cur) >= 4:
            rings.append(cur)
    return rings


def assemble(nodes: dict, node_tags: dict, ways: dict, relations: dict, projection: Projection) -> OsmData:
    """nodes: id -> (lon, lat); ways: id -> (node ids, tags); relations: id -> ((type, ref, role), tags)."""

    ids = list(nodes)
    east, north = projection.to_projected(np.array([nodes[i][0] for i in ids]), np.array([nodes[i][1] for i in ids]))
    utm = {i: (float(e), float(n)) for i, e, n in zip(ids, east, north)}

    def coords(refs):
        return np.array([utm[r] for r in refs]) if all(r in utm for r in refs) else None

    out = OsmData()
    outer_only = set()
    for rid, (members, tags) in relations.items():
        if tags.get("type") != "multipolygon":
            continue
        outers = [ways[ref][0] for typ, ref, role in members if typ == "way" and role == "outer" and ref in ways]
        inners = [ways[ref][0] for typ, ref, role in members if typ == "way" and role == "inner" and ref in ways]
        rings = [c for c in (coords(r) for r in join_ways(outers)) if c is not None]
        holes = [c for c in (coords(r) for r in join_ways(inners)) if c is not None]
        if rings:
            out.areas.append(Feature("r" + rid, tags, rings=rings, holes=holes))
            outer_only |= {ref for typ, ref, role in members if typ == "way" and role == "outer" and ref in ways and not ways[ref][1]}
    area_keys = ("building", "building:part", "landuse", "leisure", "amenity", "natural", "water")
    for wid, (refs, tags) in ways.items():
        if not tags or wid in outer_only:
            continue
        c = coords(refs)
        if c is None or len(c) < 2:
            continue
        closed = refs[0] == refs[-1] and len(refs) >= 4
        if closed and "highway" not in tags and tags.get("area") != "no" and any(k in tags for k in area_keys):
            out.areas.append(Feature("w" + wid, tags, rings=[c]))
        else:
            out.lines.append(Feature("w" + wid, tags, line=c))
    for nid, tags in node_tags.items():
        if nid in utm:
            out.points.append(Feature("n" + nid, tags, point=utm[nid]))
    return out

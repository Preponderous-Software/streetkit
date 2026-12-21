"""Draws every road of an area in detail: the pieces between junctions, the junctions, bridges, crossings and stop
lines. The only function other modules call is `draw_roads`."""

from __future__ import annotations

import numpy as np

from ..context import Grid
from ..osm_model import OsmData
from .bridge import draw_bridge
from .carriageway import draw_carriageway
from .centreline import Centreline
from .classes import ROAD_WIDTHS
from .faces import Face, Faces
from .graph import Piece, Road, build_graph, node_key
from .junction import Mouth, draw_junction
from .markings import draw_stop_line, draw_zebra
from .section import read_section, turn_lanes
from .style import MarkingStyle

MARKED_CROSSINGS = {"", "marked", "zebra", "uncontrolled", "traffic_signals"}
SAME_CROSSING = 4.0            # metres within which a crossing way and a crossing node are one crossing
NEAR_ROAD = 3.0                # a stop sign this close to a road belongs to it


def _is_road(tags: dict) -> bool:
    return tags.get("highway") in ROAD_WIDTHS and tags.get("tunnel") not in ("yes", "culvert") and tags.get("area") != "yes"


def is_bridge(tags: dict) -> bool:
    return tags.get("bridge") not in (None, "no")


def road_ways(osm: OsmData) -> list[Road]:
    return [Road(f.osm_id, f.tags, read_section(f.tags), f.line) for f in osm.lines if _is_road(f.tags) and len(f.line) >= 2]


def is_detailed_way(tags: dict) -> bool:
    """Whether detailed roads draw this way, so that the plain ribbon pass can leave it out."""
    return _is_road(tags) or (tags.get("highway") == "footway" and tags.get("footway") == "crossing")


class RoadIndex:
    """Which road runs where, to find the one beside a point."""

    def __init__(self, roads: list[Road]):
        self.grid = Grid()
        for road in roads:
            reach = road.section.width + 1.0
            for a, b in zip(road.line, road.line[1:]):
                box = (min(a[0], b[0]) - reach, min(a[1], b[1]) - reach, max(a[0], b[0]) + reach, max(a[1], b[1]) + reach)
                self.grid.add(box, (a, b, road))

    def nearest(self, point) -> tuple | None:
        """(road, direction of the road there, distance) for the nearest road, or None."""
        best = None
        p = np.asarray(point, dtype=np.float64)
        for a, b, road in self.grid.near(*p):
            d = b - a
            u = float(np.clip(np.dot(p - a, d) / max(np.dot(d, d), 1e-9), 0, 1))
            dist = float(np.linalg.norm(p - (a + d * u)))
            if best is None or dist < best[2]:
                best = (road, d / max(np.linalg.norm(d), 1e-9), dist, u)
        return best


def draw_roads(osm: OsmData, ground, style: MarkingStyle) -> list[Face]:
    """Faces for every road, junction, bridge, crossing and stop line of the map. `ground` gives heights above the datum."""
    faces = Faces(ground)
    roads = road_ways(osm)
    flat = [r for r in roads if not is_bridge(r.tags)]
    pieces, junctions = build_graph(flat)
    for piece in pieces:
        _draw_piece(faces, piece, style)
    mouths = {id(m.arm): m for j in junctions.values() for m in draw_junction(faces, j)}
    _signal_stop_lines(faces, osm, junctions, mouths)
    for road in roads:
        if is_bridge(road.tags):
            _draw_bridge(faces, road, style)
    index = RoadIndex(roads)
    _stop_signs(faces, osm, index, junctions)
    for centre, along, width in _crossings(osm, index):
        draw_zebra(faces, centre, along, width)
    return faces.items


def _draw_piece(faces: Faces, piece: Piece, style: MarkingStyle) -> None:
    line = piece.trimmed()
    if line is None:
        return
    centre = Centreline(line)
    if centre.valid:
        draw_carriageway(faces, centre, piece.road.section, style, turn_lanes(piece.road.tags))


def _draw_bridge(faces: Faces, road: Road, style: MarkingStyle) -> None:
    centre = Centreline(road.line)
    if not centre.valid:
        return
    draw_bridge(faces, centre, road.section, _layer(road.tags),
                lambda deck: draw_carriageway(faces, deck, road.section, style, turn_lanes(road.tags)))


def _layer(tags: dict) -> int:
    try:
        return int(tags.get("layer", 1))
    except ValueError:
        return 1


def _signal_stop_lines(faces: Faces, osm: OsmData, junctions: dict, mouths: dict) -> None:
    signalled = {node_key(f.point) for f in osm.points if f.tags.get("highway") == "traffic_signals"}
    for key in signalled & set(junctions):
        for arm in junctions[key].arms:
            _stop_line_at(faces, mouths[id(arm)])


def _stop_line_at(faces: Faces, mouth: Mouth) -> None:
    near, far = mouth.arm.piece.road.section.approach(mouth.arm.at_start)
    if far > near:
        draw_stop_line(faces, mouth.point, mouth.outward, near, far)


def _stop_signs(faces: Faces, osm: OsmData, index: RoadIndex, junctions: dict) -> None:
    for f in osm.points:
        if f.tags.get("highway") != "stop" or node_key(f.point) in junctions:
            continue
        found = index.nearest(f.point)
        if found is None or found[2] > NEAR_ROAD:
            continue
        road, d, _, _ = found
        # Traffic stops on its way to the nearer end of the way; the line lies across the lanes that bring it there.
        arc_to_end = float(np.linalg.norm(road.line[-1] - np.asarray(f.point)))
        arc_to_start = float(np.linalg.norm(road.line[0] - np.asarray(f.point)))
        toward_start = arc_to_start < arc_to_end
        near, far = road.section.approach(toward_start)
        outward = d if toward_start else -d
        if far > near:
            draw_stop_line(faces, np.asarray(f.point) - outward * 0.4, outward, near, far)


def _crossings(osm: OsmData, index: RoadIndex):
    """(centre, direction of the road, carriageway width) of each marked crossing, nodes first."""
    sites = [np.asarray(f.point) for f in osm.points if f.tags.get("highway") == "crossing" and _marked(f.tags)]
    for f in osm.lines:
        if f.tags.get("highway") == "footway" and f.tags.get("footway") == "crossing" and _marked(f.tags):
            mid = f.line[len(f.line) // 2] if len(f.line) % 2 else (f.line[len(f.line) // 2 - 1] + f.line[len(f.line) // 2]) / 2
            if all(np.linalg.norm(mid - s) > SAME_CROSSING for s in sites):
                sites.append(mid)
    for site in sites:
        found = index.nearest(site)
        if found is not None and found[2] <= found[0].section.width / 2 + 1.0:
            yield site, found[1], found[0].section.width


def _marked(tags: dict) -> bool:
    return tags.get("crossing", "") in MARKED_CROSSINGS and tags.get("crossing:markings") != "no"

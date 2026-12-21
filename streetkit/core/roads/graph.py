"""The road network as pieces of way between junctions, and how far each piece must stop short of a junction so that
a junction polygon can take its place."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .section import Section

CORNER_BEVEL = 1.5            # extra setback that cuts each corner of a junction instead of leaving it sharp
MAX_SETBACK = 14.0
MIN_PIECE = 0.5


@dataclass
class Road:
    osm_id: str
    tags: dict
    section: Section
    line: np.ndarray


@dataclass
class Piece:
    road: Road
    line: np.ndarray
    start: tuple | None            # junction node keys, None where the piece ends in a dead end
    end: tuple | None
    trim_start: float = 0.0
    trim_end: float = 0.0

    @property
    def length(self) -> float:
        return float(np.linalg.norm(np.diff(self.line, axis=0), axis=1).sum())

    def trimmed(self) -> np.ndarray | None:
        """The line without the stretches that belong to junctions, or None when nothing is left."""
        if self.length - self.trim_start - self.trim_end < MIN_PIECE:
            return None
        return cut_line(self.line, self.trim_start, self.length - self.trim_end)


@dataclass
class Arm:
    piece: Piece
    at_start: bool
    direction: np.ndarray = None   # unit vector away from the junction
    angle: float = 0.0

    @property
    def half_width(self) -> float:
        return self.piece.road.section.width / 2


@dataclass
class Junction:
    key: tuple
    centre: np.ndarray
    arms: list = field(default_factory=list)


def node_key(p) -> tuple:
    return round(float(p[0]), 3), round(float(p[1]), 3)


def cut_line(line: np.ndarray, start: float, end: float) -> np.ndarray:
    """The part of a polyline between two arc lengths."""
    arc = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))]
    inside = (arc > start) & (arc < end)
    ends = [np.array([np.interp(s, arc, line[:, k]) for k in (0, 1)]) for s in (start, end)]
    return np.array([ends[0], *line[inside], ends[1]])


def _split(road: Road, junctions: set) -> list[Piece]:
    line, cuts = road.line, [0]
    for i in range(1, len(line) - 1):
        if node_key(line[i]) in junctions:
            cuts.append(i)
    cuts.append(len(line) - 1)
    out = []
    for a, b in zip(cuts, cuts[1:]):
        ends = [node_key(line[a]) if node_key(line[a]) in junctions else None,
                node_key(line[b]) if node_key(line[b]) in junctions else None]
        out.append(Piece(road, line[a:b + 1], *ends))
    return out


def build_graph(roads: list[Road]) -> tuple[list[Piece], dict]:
    """Pieces of every road, and the junctions (nodes where three or more ways leave) that join them."""
    arms_at: dict = {}
    for road in roads:
        last = len(road.line) - 1
        for i, p in enumerate(road.line):
            arms_at[node_key(p)] = arms_at.get(node_key(p), 0) + (1 if i in (0, last) else 2)
    nodes = {k for k, n in arms_at.items() if n >= 3}
    pieces = [piece for road in roads for piece in _split(road, nodes)]
    junctions: dict = {}
    for piece in pieces:
        for at_start, key in ((True, piece.start), (False, piece.end)):
            if key is not None:
                end = piece.line[0] if at_start else piece.line[-1]
                arm = Arm(piece, at_start)
                junctions.setdefault(key, Junction(key, np.array(end))).arms.append(arm)
    for junction in junctions.values():
        for arm in junction.arms:
            arm.direction, arm.angle = _heading(arm, junction.centre)
        junction.arms.sort(key=lambda a: a.angle)
    _set_setbacks(junctions)
    return pieces, junctions


def _heading(arm: Arm, centre: np.ndarray) -> tuple[np.ndarray, float]:
    line = arm.piece.line if arm.at_start else arm.piece.line[::-1]
    reach = cut_line(line, 0.0, min(6.0, arm.piece.length))
    d = reach[-1] - centre
    d = d / max(float(np.linalg.norm(d)), 1e-9)
    return d, math.atan2(d[1], d[0])


def _corner_distance(arm: Arm, other: Arm, gap: float) -> float:
    """How far along `arm` the edge of its carriageway meets the edge of `other`, `gap` radians counter-clockwise."""
    if gap >= math.pi - 0.15:
        return arm.half_width
    return (other.half_width + arm.half_width * math.cos(gap)) / max(math.sin(gap), 1e-3)


def _set_setbacks(junctions: dict) -> None:
    for junction in junctions.values():
        arms = junction.arms
        for i, arm in enumerate(arms):
            ahead, behind = arms[(i + 1) % len(arms)], arms[i - 1]
            gap_ahead = (ahead.angle - arm.angle) % (2 * math.pi)
            gap_behind = (arm.angle - behind.angle) % (2 * math.pi)
            reach = max(_corner_distance(arm, ahead, gap_ahead), _corner_distance(arm, behind, gap_behind), arm.half_width)
            setback = min(reach + CORNER_BEVEL, MAX_SETBACK, 0.45 * arm.piece.length)
            if arm.at_start:
                arm.piece.trim_start = max(arm.piece.trim_start, setback)
            else:
                arm.piece.trim_end = max(arm.piece.trim_end, setback)

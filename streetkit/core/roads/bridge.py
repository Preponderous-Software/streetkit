"""A bridge: a deck that meets the ground at both ends and rides over whatever lies between, with railings, a fascia
and piers where the ground falls away."""

from __future__ import annotations

import numpy as np

from .centreline import Centreline
from .classes import CONCRETE, KERB_FACE
from .faces import DOWN, Faces
from .pavement import PAVEMENT_WIDTH
from .section import Section

DECK_DEPTH = 0.6
CLEARANCE = 0.3                # least height of the deck above the ground along its span
RAIL_HEIGHT = 1.1
LAYER_CLEARANCE = 4.5          # extra height for each layer above the first
RAMP = 20.0
PIER_GAP = 2.0                 # a pier is built where the deck is at least this high above the ground
PIER_SPACING, PIER_SIZE = 14.0, 1.0
RAIL = (120, 118, 114)


def _smoothstep(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def deck_heights(line: Centreline, ground, layer: int) -> np.ndarray:
    """Deck height at each station: level with the ground at both ends, raised by layer, and clear of the ground between."""
    ground_at = ground(line.points[:, 0], line.points[:, 1])
    t = line.arc / max(line.length, 1e-9)
    profile = ground_at[0] + (ground_at[-1] - ground_at[0]) * t
    ramp = min(RAMP, line.length / 3)
    hump = _smoothstep(line.arc / ramp) * _smoothstep((line.length - line.arc) / ramp)
    return np.maximum(profile + max(0, layer - 1) * LAYER_CLEARANCE * hump, ground_at + CLEARANCE * hump)


def deck_surface(line: Centreline, heights: np.ndarray):
    """A function of (east, north) arrays that gives the deck height beside the line."""
    def surface(east, north):
        p = np.stack([np.asarray(east, np.float64), np.asarray(north, np.float64)], axis=1)
        a, b = line.points[:-1], line.points[1:]
        d = b - a
        u = np.clip(((p[:, None, :] - a) * d).sum(axis=2) / np.maximum((d * d).sum(axis=1), 1e-12), 0, 1)
        nearest = np.linalg.norm(p[:, None, :] - (a + d * u[..., None]), axis=2).argmin(axis=1)
        s = line.arc[nearest] + u[np.arange(len(p)), nearest] * (line.arc[nearest + 1] - line.arc[nearest])
        return np.interp(s, line.arc, heights)
    return surface


def draw_bridge(faces: Faces, line: Centreline, sec: Section, layer: int, draw_deck_surface) -> None:
    """Draws the bridge. `draw_deck_surface(line)` paints the carriageway on the deck while the deck is the surface."""
    heights = deck_heights(line, faces.ground, layer)
    faces.base = deck_surface(line, heights)
    try:
        draw_deck_surface(line)
        reach = _reach(sec)
        for side in (1, -1):
            _side(faces, line, side * reach)
        _underside(faces, line, reach)
    finally:
        faces.base = faces.ground
    _piers(faces, line, sec, heights)


def _reach(sec: Section) -> float:
    """Half the width of the deck: the carriageway and a pavement on either side."""
    return sec.width / 2 + PAVEMENT_WIDTH * max(sec.left_pavement, sec.right_pavement)


def _side(faces: Faces, line: Centreline, offset: float) -> None:
    side = 1 if offset > 0 else -1
    for s0, s1 in zip(line.arc, line.arc[1:]):
        a, b = line.at(s0, offset), line.at(s1, offset)
        d = line.direction(s0)
        outward = side * np.array([-d[1], d[0]])
        faces.wall(a, b, -DECK_DEPTH, 0.0, KERB_FACE, outward)
        faces.wall(a, b, 0.0, RAIL_HEIGHT, RAIL, outward)
        faces.wall(a, b, 0.0, RAIL_HEIGHT, RAIL, -outward)


def _underside(faces: Faces, line: Centreline, reach: float) -> None:
    for quad in line.strips(-reach, reach, across=reach):
        faces.flat(quad, -DECK_DEPTH, CONCRETE, facing=DOWN)


def _piers(faces: Faces, line: Centreline, sec: Section, heights: np.ndarray) -> None:
    half = PIER_SIZE / 2
    for s in np.arange(PIER_SPACING / 2, line.length, PIER_SPACING):
        d = line.direction(s)
        top = float(np.interp(s, line.arc, heights)) - DECK_DEPTH
        reach = sec.width / 2 * 0.5
        for offset in (-reach, reach):
            c = line.at(s, offset)
            bottom = float(faces.ground(np.array([c[0]]), np.array([c[1]]))[0])
            if top - bottom < PIER_GAP - DECK_DEPTH:
                continue
            _pier(faces, c, d, half, bottom - 0.5, top)


def _pier(faces: Faces, centre: np.ndarray, along: np.ndarray, half: float, bottom: float, top: float) -> None:
    across = np.array([-along[1], along[0]])
    corners = [centre + along * half + across * half, centre - along * half + across * half,
               centre - along * half - across * half, centre + along * half - across * half]
    for a, b in zip(corners, corners[1:] + corners[:1]):
        outward = (a + b) / 2 - centre
        pts = np.array([[*a, bottom], [*b, bottom], [*b, top], [*a, top]])
        faces.raw(pts, (float(outward[0]), float(outward[1]), 0.0), CONCRETE)

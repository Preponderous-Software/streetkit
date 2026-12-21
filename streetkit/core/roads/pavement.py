"""Pavements beside a carriageway: a raised strip of concrete and the kerb face that holds it up."""

from __future__ import annotations

import numpy as np

from .centreline import Centreline
from .classes import ASPHALT_LIFT, CONCRETE, KERB_FACE, KERB_HEIGHT
from .faces import Faces
from .section import Section

PAVEMENT_WIDTH = 1.8
PAVEMENT_LIFT = ASPHALT_LIFT + KERB_HEIGHT


def draw_pavements(faces: Faces, line: Centreline, sec: Section) -> None:
    for side, present in ((1, sec.left_pavement), (-1, sec.right_pavement)):
        if not present:
            continue
        edge = side * sec.width / 2
        for quad in line.strips(edge, edge + side * PAVEMENT_WIDTH, across=PAVEMENT_WIDTH):
            faces.flat(quad, PAVEMENT_LIFT, CONCRETE, "paths")
        for s0, s1 in zip(line.arc, line.arc[1:]):
            draw_kerb(faces, line.at(s0, edge), line.at(s1, edge), -side * np.array([-line.direction(s0)[1], line.direction(s0)[0]]))


def draw_kerb(faces: Faces, a: np.ndarray, b: np.ndarray, facing: np.ndarray) -> None:
    """The face of a kerb from a to b, looking toward the road along `facing`."""
    faces.wall(a, b, ASPHALT_LIFT, PAVEMENT_LIFT, KERB_FACE, facing, "paths")


def draw_corner(faces: Faces, road_a: np.ndarray, out_a: np.ndarray, road_b: np.ndarray, out_b: np.ndarray, towards: np.ndarray) -> None:
    """The pavement round a junction corner between two roads: each gives the carriageway edge point where it meets
    the junction and the unit vector from there away from the road, and `towards` looks at the junction."""
    faces.flat(np.array([road_a, road_a + out_a * PAVEMENT_WIDTH, road_b + out_b * PAVEMENT_WIDTH, road_b]),
               PAVEMENT_LIFT, CONCRETE, "paths")
    if np.linalg.norm(road_a - road_b) > 0.2:
        draw_kerb(faces, road_a, road_b, towards)

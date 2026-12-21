"""One stretch of road between junctions: asphalt, pavements and paint."""

from __future__ import annotations

from .centreline import Centreline
from .classes import ASPHALT, ASPHALT_LIFT
from .faces import Faces
from .markings import draw_lines
from .pavement import draw_pavements
from .section import Section
from .style import MarkingStyle


def draw_carriageway(faces: Faces, line: Centreline, sec: Section, style: MarkingStyle, turns: tuple) -> None:
    for quad in line.strips(-sec.width / 2, sec.width / 2):
        faces.flat(quad, ASPHALT_LIFT, ASPHALT)
    draw_pavements(faces, line, sec)
    draw_lines(faces, line, sec, style, *turns)

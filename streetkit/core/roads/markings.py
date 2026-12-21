"""Paint on a carriageway: centre and lane lines, edge lines, zebra crossings and stop lines. All of it lies a few
centimetres above the asphalt as thin strips."""

from __future__ import annotations

import numpy as np

from .centreline import Centreline
from .classes import CROSSING_LIFT, LANE_WIDTHS, PAINT_LIFT, PAINT_WHITE
from .faces import Faces
from .section import Section
from .style import MarkingStyle

LINE_WIDTH = 0.12
DASH, GAP = 3.0, 6.0
TURN_ZONE = 25.0               # metres before a junction where lanes that part ways are divided by a solid line
EDGE_INSET = 0.3
BAR, BAR_LENGTH = 0.5, 3.0     # zebra bars: width across the crossing, length along the road
STOP_LINE_DEPTH = 0.5


def _paint(faces: Faces, line: Centreline, offset: float, rgb, solid: tuple = (0.0, 0.0), dashed: tuple = None) -> None:
    """A line at `offset`: solid over the arc range `solid`, dashed over the range `dashed`."""
    near, far = offset - LINE_WIDTH / 2, offset + LINE_WIDTH / 2
    if solid[1] > solid[0]:
        for quad in line.strips(near, far, *solid, across=LINE_WIDTH):
            faces.flat(quad, PAINT_LIFT, rgb)
    if dashed and dashed[1] > dashed[0]:
        for quad in line.dashes(near, far, DASH, GAP, *dashed):
            faces.flat(quad, PAINT_LIFT, rgb)


def _divides(turns: list, lane: int) -> bool:
    """Whether the lanes on either side of the line after `lane` are meant for different movements."""
    if len(turns) <= lane + 1:
        return False
    plain = {"", "through", "none"}
    return {t for t in turns[lane].split(";") if t not in plain} != {t for t in turns[lane + 1].split(";") if t not in plain}


def _lane_divider(faces: Faces, line: Centreline, offset: float, solid_end: str | None, parting: bool) -> None:
    zone = min(TURN_ZONE, line.length) if parting else 0.0
    if solid_end == "end":
        _paint(faces, line, offset, PAINT_WHITE, (line.length - zone, line.length), (0.0, line.length - zone))
    else:
        _paint(faces, line, offset, PAINT_WHITE, (0.0, zone), (zone, line.length))


def _centre(faces: Faces, line: Centreline, sec: Section, style: MarkingStyle, offset: float) -> None:
    rgb, lw = style.centre_rgb, sec.lane_width
    if sec.centre_lane:
        # A turn lane both ways: a solid line on the side of each carriageway, a dashed one on the side of the lane.
        for edge, inward in ((offset, 1), (offset + lw, -1)):
            if style.centre_double_solid:
                _paint(faces, line, edge - inward * 0.1, rgb, (0.0, line.length))
                _paint(faces, line, edge + inward * 0.1, rgb, dashed=(0.0, line.length))
            else:
                _paint(faces, line, edge, rgb, dashed=(0.0, line.length))
    elif style.centre_double_solid:
        _paint(faces, line, offset - 0.15, rgb, (0.0, line.length))
        _paint(faces, line, offset + 0.15, rgb, (0.0, line.length))
    else:
        _paint(faces, line, offset, rgb, dashed=(0.0, line.length))


def draw_lines(faces: Faces, line: Centreline, sec: Section, style: MarkingStyle, turns_forward: list, turns_backward: list) -> None:
    if not sec.painted or line.length < 1.0:
        return
    half, lw = sec.width / 2, sec.lane_width
    if sec.highway in LANE_WIDTHS:
        for side in (-1, 1):
            _paint(faces, line, side * (half - EDGE_INSET), PAINT_WHITE, (0.0, line.length))
    for j in range(1, sec.forward):
        _lane_divider(faces, line, -half + j * lw, "end", _divides(turns_forward, sec.forward - 1 - j))
    for j in range(1, sec.backward):
        _lane_divider(faces, line, half - j * lw, "start", _divides(turns_backward, sec.backward - 1 - j))
    if sec.two_way:
        _centre(faces, line, sec, style, -half + sec.forward * lw)


def draw_zebra(faces: Faces, centre: np.ndarray, along: np.ndarray, width: float) -> None:
    """Bars parallel to the traffic at `centre`, spread across a carriageway `width` wide whose direction is `along`."""
    across = np.array([-along[1], along[0]])
    count = max(1, int((width - 0.8) / (2 * BAR)))
    start = -(2 * count - 1) * BAR / 2
    for k in range(count):
        mid = centre + across * (start + 2 * k * BAR + BAR / 2)
        a, b = along * BAR_LENGTH / 2, across * BAR / 2
        faces.flat(np.array([mid - a - b, mid - a + b, mid + a + b, mid + a - b]), CROSSING_LIFT, PAINT_WHITE)


def draw_stop_line(faces: Faces, mouth: np.ndarray, outward: np.ndarray, near: float, far: float) -> None:
    """A line across the approaching lanes, set back from the junction mouth at `mouth`. `near` and `far` are offsets
    to the left of `outward`, the direction away from the junction."""
    left = np.array([-outward[1], outward[0]])
    back = outward * STOP_LINE_DEPTH
    start = mouth + outward * 0.4
    faces.flat(np.array([start + left * near, start + left * far, start + back + left * far, start + back + left * near]),
               PAINT_LIFT, PAINT_WHITE)

"""The polygon that fills a junction where trimmed carriageways stop short, with the pavement round its corners."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .classes import ASPHALT, ASPHALT_LIFT
from .faces import Faces
from .graph import Arm, Junction, cut_line
from .pavement import draw_corner


@dataclass
class Mouth:
    """Where an arm's carriageway meets its junction."""
    arm: Arm
    point: np.ndarray
    outward: np.ndarray            # unit vector away from the junction along the arm
    left: np.ndarray               # unit vector to the left of `outward`

    @property
    def ccw(self) -> np.ndarray:
        return self.point + self.left * self.arm.half_width

    @property
    def cw(self) -> np.ndarray:
        return self.point - self.left * self.arm.half_width

    @property
    def pavement_ccw(self) -> bool:
        sec = self.arm.piece.road.section
        return sec.left_pavement if self.arm.at_start else sec.right_pavement

    @property
    def pavement_cw(self) -> bool:
        sec = self.arm.piece.road.section
        return sec.right_pavement if self.arm.at_start else sec.left_pavement


def mouth_of(arm: Arm) -> Mouth:
    piece = arm.piece
    line = piece.line if arm.at_start else piece.line[::-1]
    trim = piece.trim_start if arm.at_start else piece.trim_end
    ahead = cut_line(line, trim, min(trim + 1.0, piece.length))
    d = ahead[-1] - ahead[0]
    outward = d / np.linalg.norm(d) if np.linalg.norm(d) > 1e-6 else arm.direction
    return Mouth(arm, ahead[0], outward, np.array([-outward[1], outward[0]]))


def draw_junction(faces: Faces, junction: Junction) -> list[Mouth]:
    mouths = [mouth_of(arm) for arm in junction.arms]
    ring = [corner for m in mouths for corner in (m.cw, m.ccw)]
    faces.fan(junction.centre, [tuple(p) for p in ring], ASPHALT_LIFT, ASPHALT)
    for m, ahead in zip(mouths, mouths[1:] + mouths[:1]):
        gap = (ahead.arm.angle - m.arm.angle) % (2 * math.pi)
        if m.pavement_ccw and ahead.pavement_cw and gap < math.pi - 0.15:
            mid = (m.ccw + ahead.cw) / 2
            towards = junction.centre - mid
            draw_corner(faces, m.ccw, m.left, ahead.cw, -ahead.left, towards / max(np.linalg.norm(towards), 1e-9))
    return mouths

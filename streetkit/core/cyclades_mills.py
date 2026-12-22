"""The windmills of an island ("style": "cyclades"): a white round tower, a thatched cone and a wheel of spoked sails
turned to the west, for a footprint OpenStreetMap maps as `man_made=windmill`. Pure."""

from __future__ import annotations

import math

import numpy as np

from .buildings import Builder
from .cyclades_terraces import arched
from .mesh import signed_area

WALL = (244, 242, 236)
THATCH = (168, 138, 94)
WOOD = (112, 90, 66)
CLOTH = (236, 232, 220)
DOOR = (34, 88, 168)
SIDES = 16
SPOKES = 12
TOWER = 6.4            # metres of white wall
CONE = 2.6


def is_windmill(tags: dict) -> bool:
    return tags.get("man_made") == "windmill"


def windmill(b: Builder, ring: np.ndarray, base_y: float, floor: float) -> None:
    """`ring` is the local footprint; the tower stands at its middle, as wide as its area allows."""
    x, y = ring.mean(axis=0)
    radius = float(np.clip(math.sqrt(abs(signed_area(ring)) / math.pi), 2.0, 3.2))
    turns = [2 * math.pi * k / SIDES for k in range(SIDES)]
    around = lambda r: np.array([(x + r * math.cos(t), y + r * math.sin(t)) for t in turns])
    body = around(radius)
    top = floor + TOWER
    b.walls(body, base_y, top, WALL)
    south = SIDES * 3 // 4                                   # the door faces south, between two corners
    a, c = body[south - 1], body[south]
    along = (c - a) / np.linalg.norm(c - a)
    arched(b, (a + c) / 2, along, floor, 1.0, 2.1, DOOR)
    b.wall(a + (c - a) * 0.3, a + (c - a) * 0.7, floor + 3.6, floor + 4.4, DOOR, push=0.04)
    eaves = around(radius + 0.35)
    b.flat(eaves, top, THATCH, down=True)
    for i in range(SIDES):
        j = (i + 1) % SIDES
        t = turns[i] + math.pi / SIDES
        b.face([b.p(eaves[i], top), b.p(eaves[j], top), b.p((x, y), top + CONE)], [(0, 1, 2)], THATCH,
               (math.cos(t), 0.8, -math.sin(t)))
    sails(b, x - radius - 0.6, y, floor + TOWER - 0.8, radius * 1.75)


def sails(b: Builder, hub_x: float, hub_y: float, hub_h: float, length: float) -> None:
    """Spokes in the north-south upright plane, each with a small triangle of cloth, and a rope round their tips."""
    at = lambda angle, r, out=0.0: b.p((hub_x - out, hub_y + r * math.cos(angle)), hub_h + r * math.sin(angle))
    def both(pts, rgb):
        tris = [(0, i, i + 1) for i in range(1, len(pts) - 1)]
        b.face(pts, tris, rgb, (-1, 0, 0))
        b.face(pts, tris, rgb, (1, 0, 0))
    step = 2 * math.pi / SPOKES
    for k in range(SPOKES):
        angle = k * step
        wide = 0.07 / length
        both([at(angle - 1.6 * wide, 0.3), at(angle + 1.6 * wide, 0.3), at(angle + wide, length), at(angle - wide, length)], WOOD)
        both([at(angle, length * 0.42, 0.04), at(angle, length * 0.94, 0.04), at(angle + step * 0.55, length * 0.8, 0.04)], CLOTH)
        both([at(angle, length - 0.05), at(angle, length), at(angle + step, length), at(angle + step, length - 0.05)], WOOD)
    both([at(k * math.pi / 4, 0.35, 0.08) for k in range(8)], WOOD)
    b.wall(np.array((hub_x, hub_y + 0.15)), np.array((hub_x + 1.2, hub_y + 0.15)), hub_h - 0.15, hub_h + 0.15, WOOD)
    b.wall(np.array((hub_x + 1.2, hub_y - 0.15)), np.array((hub_x, hub_y - 0.15)), hub_h - 0.15, hub_h + 0.15, WOOD)

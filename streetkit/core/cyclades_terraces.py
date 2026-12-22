"""Houses that step down a slope ("style": "cyclades"): each footprint on sloping ground sits on its own level ledge,
cut into the ground behind it and carried out in front on a whitewashed retaining wall. A 30 m elevation model smooths
the caldera's cliff and terraces away, and this puts the steps back under the houses. Pure."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .buildings import Builder, inset_ring
from .mesh import points_in_ring

RELIEF = 0.9          # metres the ground must fall across a footprint before it gets a ledge
SEAT = 0.4            # how far up that fall the floor sits: low, so a house is dug in rather than propped up
LEVEL = 0.75          # floors are whole multiples of this, so neighbours step rather than slope
LEDGE = 1.3           # metres the ledge reaches out from the walls
CUT = 0.25            # the ground is cut this far under the floor
FOOT = 1.2            # the retaining wall runs this far into the ground, which hides its foot
ARCH = 2.3            # a wall this tall below the ledge holds the door of the house dug in under it


@dataclass(frozen=True)
class Terrace:
    ring: np.ndarray      # (N, 2) footprint, projected metres
    floor: float          # metres above the datum


def floor_of(ground: np.ndarray) -> float | None:
    """The ledge's level from the ground at a footprint's corners, or None where the ground is near enough level."""
    low, high = float(ground.min()), float(ground.max())
    if high - low < RELIEF:
        return None
    return round((low + SEAT * (high - low)) / LEVEL) * LEVEL


def carve(heights: np.ndarray, east: np.ndarray, north: np.ndarray, terraces: list) -> None:
    """Cuts the ground under each terrace's footprint down to its floor, in place. Ground already lower stays."""
    for t in terraces:
        lo, hi = t.ring.min(axis=0), t.ring.max(axis=0)
        cols = np.nonzero((east[0] >= lo[0]) & (east[0] <= hi[0]))[0]
        rows = np.nonzero((north[:, 0] >= lo[1]) & (north[:, 0] <= hi[1]))[0]
        if not len(cols) or not len(rows):
            continue
        window = (slice(rows[0], rows[-1] + 1), slice(cols[0], cols[-1] + 1))
        inside = points_in_ring(east[window], north[window], t.ring)
        heights[window] = np.where(inside, np.minimum(heights[window], t.floor - CUT), heights[window])


def ledge(b: Builder, ring: np.ndarray, floor: float, ground_at, wall_rgb, floor_rgb, door_rgb) -> None:
    """The paved ledge around a house and the retaining wall under it. `ring` is local, `ground_at(xy)` the ground."""
    outer = inset_ring(ring, -LEDGE)
    if outer is None:
        outer = ring
    ground = [ground_at(p) for p in outer]
    foot = min(ground) - FOOT
    if floor - min(ground) < 0.3:
        return
    b.walls(outer, foot, floor, wall_rgb)
    b.flat(outer, floor, floor_rgb)
    drops = []
    for i, a in enumerate(outer):
        c = outer[(i + 1) % len(outer)]
        length = float(np.linalg.norm(c - a))
        drop = floor - ground_at((a + c) / 2)
        if length >= 2.2 and drop >= ARCH:
            drops.append((drop, i, a, (c - a) / length, length))
    if drops:
        _, _, a, along, length = max(drops, key=lambda d: (d[0], -d[1]))
        arched(b, a + along * (length / 2), along, floor - ARCH + 0.1, 1.1, 1.9, door_rgb)


def arched(b: Builder, mid: np.ndarray, along: np.ndarray, y: float, width: float, height: float, rgb,
           parts: int = 6, push: float = 0.05) -> None:
    """A doorway with a round head, drawn just proud of a wall that runs in the direction `along`."""
    out = np.array([along[1], -along[0]])
    half = width / 2
    spring = y + height - half
    head = [(half * np.cos(np.pi * k / parts), spring + half * np.sin(np.pi * k / parts)) for k in range(parts + 1)]
    outline = [(-half, y), (half, y)] + head
    pts = [b.p(mid + along * u + out * push, h) for u, h in outline]
    b.face(pts, [(0, i, i + 1) for i in range(1, len(pts) - 1)], rgb, (out[0], 0, -out[1]))

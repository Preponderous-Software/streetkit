"""What grows on a tropical coast where there is a lidar survey ("style": "tropical"): the trees of the map and those it lacks, each
with the whole of its crown, and the hedges."""

from __future__ import annotations

import numpy as np

from . import tropical_hedges
from .buildings import parse_length
from .mesh import points_in_ring
from .tropical_crowns import crowns
from .tropical_trees import BY_SEA_M, WIDEST_PALM_M, named_shape, shape_of, tree
from .trees import PALM, mapped_height

OWN_M, OWN_SHARE = 4.0, 0.6          # a mapped tree this near the middle of a crown, or within this share of its radius, is that tree
TENDED_M = 1.0                       # hedges are looked for this near what is watered: further off it is scrub
CLUMP_TALL_M, CLUMP_WIDE_M, CLUMP_SHARE = 9.0, 7.0, 0.6   # by the sea a crown this tall, no wider, and narrower than this share of its height is a clump of palms
PALM_APART_M, MOST_IN_CLUMP = 3.4, 5
KERB_M = 0.9                         # a hedge stands off a road by this


class Roofs:
    """Which cells of an area's grids are inside a footprint."""

    def __init__(self, lidar, footprints):
        self.chunks = [(c, np.zeros(c.height.shape, bool)) for c in getattr(lidar, "chunks", [lidar])]
        for ring in footprints:
            for c, mask in self.chunks:
                (w, s), (e, n) = ring.min(axis=0), ring.max(axis=0)
                rows = slice(max(int((c.n - n) / c.cell), 0), max(int((c.n - s) / c.cell) + 1, 0))
                cols = slice(max(int((w - c.w) / c.cell), 0), max(int((e - c.w) / c.cell) + 1, 0))
                window = mask[rows, cols]
                if window.size:
                    north, east = np.mgrid[rows, cols][:, :window.shape[0], :window.shape[1]] + 0.5
                    window |= points_in_ring(c.w + east.ravel() * c.cell, c.n - north.ravel() * c.cell, ring).reshape(window.shape)

    def __call__(self, east, north) -> np.ndarray:
        east, north = np.asarray(east, float), np.asarray(north, float)
        out = np.zeros(east.shape, bool)
        for c, mask in self.chunks:
            here = c.holds(east, north)
            rows, cols = c.index(east[here], north[here])
            out[here] = mask[rows, cols]
        return out


def trees(ground, lidar, mapped: list, built, on_road) -> list[tuple]:
    """A Tile's trees: first the map's (`mapped`, features), with the crowns the survey saw over them, then the others. Of a wide crown
    over a road the trunk stands beside it."""
    spots = np.array([f.point for f in mapped], float).reshape(-1, 2)
    seen: dict = {}
    rest = []
    for c in crowns(lidar, built):
        away = np.hypot(spots[:, 0] - c.east, spots[:, 1] - c.north)
        if len(away) and away.min() < max(OWN_M, OWN_SHARE * c.radius):
            seen.setdefault(int(np.argmin(away)), c.radius)
            continue
        rest.append(c)
    out = []
    for i, f in enumerate(mapped):
        height = parse_length(f.tags.get("height")) or mapped_height(lidar, *f.point)
        crown = None if named_shape(f.tags) == PALM else seen.get(i)
        out.append(tree(ground, *f.point, height, crown if height else None, f.osm_id, f.tags))
    for c in rest:
        if _clump(ground, c):
            out += [tree(ground, e, n, h, None, f"{e:.0f},{n:.0f}", {"genus": "cocos"}) for e, n, h in _palms(c, lidar) if not on_road(e, n)]
            continue
        foot = _foot(c, on_road)
        if foot is not None:
            out.append(tree(ground, *foot, c.height, c.radius, f"{c.east:.0f},{c.north:.0f}"))
    return out


def _clump(ground, c) -> bool:
    """Whether a crown is palms that stand so close that the survey has them as one."""
    if ground.shore is None or c.height < CLUMP_TALL_M or c.radius > min(CLUMP_WIDE_M, CLUMP_SHARE * c.height):
        return False
    by_sea = float(ground.shore.inland.at(np.array([c.east]), np.array([c.north]))[0]) < BY_SEA_M
    return by_sea and shape_of(ground, c.east, c.north, c.height, c.radius) != PALM


def _palms(c, lidar) -> list[tuple]:
    """Where the palms of a clump stand and how tall they are: its highest places that are far enough apart."""
    heights = lidar.sample(c.cells[:, 0], c.cells[:, 1])[0]
    out: list = []
    for i in np.argsort(-heights, kind="stable"):
        east, north = c.cells[i]
        if all(np.hypot(east - e, north - n) >= PALM_APART_M for e, n, _ in out):
            out.append((float(east), float(north), float(max(heights[i], CLUMP_SHARE * c.height))))
        if len(out) == MOST_IN_CLUMP:
            break
    return out


def _foot(crown, on_road) -> tuple | None:
    """Where the trunk stands: under the middle, or the nearest place under the crown that is not in a road."""
    if not on_road(crown.east, crown.north):
        return crown.east, crown.north
    if crown.radius <= WIDEST_PALM_M:                 # a palm stands under its crown: one in a road is not there
        return None
    away = np.hypot(*(crown.cells - (crown.east, crown.north)).T)
    for east, north in crown.cells[np.argsort(away, kind="stable")]:
        if not on_road(east, north):
            return float(east), float(north)
    return None


def hedges(ground, lidar, built, on_road) -> list:
    """The hedges in the gardens, none of them in a road."""
    wild = lambda east, north: built(east, north) | (ground.watered.at(east, north) >= TENDED_M)
    return [h for h in tropical_hedges.hedges(lidar, wild)
            if not any(on_road(h.east + h.along[0] * u + h.along[1] * v, h.north + h.along[1] * u - h.along[0] * v)
                       for u in (-h.long / 2, 0.0, h.long / 2) for v in (-h.wide / 2 - KERB_M, h.wide / 2 + KERB_M))]

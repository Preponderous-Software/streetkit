"""Eras: one place as several lidar surveys saw it (docs/ERAS.md).

OpenStreetMap is current-only, so an era's buildings are today's footprints; what a survey adds is whether something
stood on each footprint then and how high. A footprint the survey saw bare is left out of that era's tiles ("not built
yet", or, in the later era, "gone"); one it could not judge (a tree over it, too few cells) stays, as in a build without
eras. Comparing two eras' readings gives the change list that games draw.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from .buildings import LEAFY
from .mesh import points_in_ring
from .osm_model import OsmData

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*$")   # an era's name is a folder name and a word in a text file
MIN_CELLS = 4         # cells inside a footprint below which the survey says nothing
MIN_CLEAR = 0.3       # share of them that must not be under a tree
BARE_BELOW = 2.0      # metres: a footprint whose cells (90th percentile) stay under this was bare ground, a lawn or low clutter
HEIGHT_STEP = 2.5     # metres a building must rise or fall between eras to count as changed
NOT_A_BUILDING = ("no", "construction", "proposed", "demolished")   # as BuildingContext leaves them out


@dataclass(frozen=True)
class Era:
    name: str
    survey: str       # the lidar survey it is read from


def parse_eras(entries: list) -> tuple:
    """The eras of area.json, in the order given: at least two, each a unique name and a survey."""
    eras = tuple(Era(str(e.get("name", "")), str(e.get("lidar_survey", ""))) for e in entries)
    if len(eras) < 2:
        raise ValueError('"eras" needs at least two entries')
    for era in eras:
        if not NAME.match(era.name) or not era.survey:
            raise ValueError(f'an era needs a "name" of letters, digits, - and _, and a "lidar_survey": {era}')
    if len({e.name for e in eras}) != len(eras):
        raise ValueError('"eras" names must differ')
    return eras


@dataclass(frozen=True)
class Standing:
    """What one survey says of one footprint: `built` is None when it cannot say. `top` is the roof height, metres above ground."""
    built: bool | None
    top: float = 0.0


UNKNOWN = Standing(None)


def stand(lidar, ring: np.ndarray) -> Standing:
    _, _, height, leafy = lidar.cells_in(ring)
    if len(height) < MIN_CELLS:
        return UNKNOWN
    clear = height[leafy < LEAFY]
    if len(clear) < max(3, MIN_CLEAR * len(height)):
        return UNKNOWN
    top = float(np.percentile(clear, 90))
    return Standing(top >= BARE_BELOW, top)


def footprints(osm: OsmData) -> list:
    """The buildings the build draws, as (feature, outer ring)."""
    return [(f, f.rings[0]) for f in osm.areas
            if "building" in f.tags and f.tags["building"] not in NOT_A_BUILDING and f.rings and len(f.rings[0]) >= 3]


def survey_standings(osm: OsmData, lidar) -> dict:
    """osm_id -> Standing of every footprint in one survey's grid."""
    return {f.osm_id: stand(lidar, ring) for f, ring in footprints(osm)}


def as_built_then(osm: OsmData, standings: dict) -> OsmData:
    """The map without the buildings the survey saw bare, and without the parts that were drawn inside them."""
    absent = [ring for f, ring in footprints(osm) if standings[f.osm_id].built is False]
    areas = []
    for f in osm.areas:
        if "building" in f.tags and standings.get(f.osm_id, UNKNOWN).built is False:
            continue
        if "building:part" in f.tags and f.rings and _inside_any(f.rings[0].mean(axis=0), absent):
            continue
        areas.append(f)
    return OsmData(areas, osm.lines, osm.points)


def _inside_any(point: np.ndarray, rings: list) -> bool:
    x, y = np.array([point[0]]), np.array([point[1]])
    return any(points_in_ring(x, y, ring)[0] for ring in rings)


@dataclass(frozen=True)
class Change:
    kind: str                 # new, gone, taller or lower
    osm_id: str
    ring: np.ndarray          # UTM east, north
    before: str               # era names
    after: str
    top_before: float | None  # roof height, None where the footprint was bare
    top_after: float | None


def changes_between(osm: OsmData, before: tuple, after: tuple) -> list:
    """What changed on each footprint from one era to the next. (name, standings) pairs. A footprint either survey could
    not judge is not listed."""
    (name_a, then), (name_b, now) = before, after
    out = []
    for f, ring in footprints(osm):
        a, b = then[f.osm_id], now[f.osm_id]
        if a.built is None or b.built is None:
            continue
        kind = _kind(a, b)
        if kind:
            out.append(Change(kind, f.osm_id, ring, name_a, name_b, a.top if a.built else None, b.top if b.built else None))
    return sorted(out, key=lambda c: c.osm_id)


def _kind(a: Standing, b: Standing) -> str:
    if a.built != b.built:
        return "new" if b.built else "gone"
    if a.built and abs(b.top - a.top) >= HEIGHT_STEP:
        return "taller" if b.top > a.top else "lower"
    return ""

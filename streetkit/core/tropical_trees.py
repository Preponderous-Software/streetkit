"""Which trees of a tropical coast ("style": "tropical") are palms. A map or a survey seldom says, so the rule goes by what
is known of each tree, first match first:

1. its `species`, `genus` or `taxon`, where the map has one: a palm if it is one of PALM_GENERA, else a broad tree;
2. its `leaf_type`: a conifer if it is needleleaved, and a broad tree if it is broadleaved;
3. its shape in the lidar, which has the whole crown (tropical_crowns.py): a palm if that is no wider than a palm's (WIDEST_PALM_M)
   and narrow for its height (SLENDER, or SLENDER_BY_SEA close to the beach), and it stands where palms are planted, on watered
   ground or near the sea;
4. without lidar, by where it stands: most trees near the beach are palms, half of those in the gardens, none beyond.

Every other tree is a broad one that is green all year."""

from __future__ import annotations

import numpy as np

from .buildings import pick
from .terrain import lattice_noise
from .trees import CONIFER, EVERGREEN, PALM, leaf_class
from .tropical_shore import LAVA_REACH_M

PALM_GENERA = {"cocos", "roystonea", "phoenix", "washingtonia", "pritchardia", "dypsis", "adonidia", "sabal", "syagrus", "veitchia",
               "caryota", "livistona", "wodyetia", "areca", "archontophoenix", "bismarckia"}
MIN_PALM_M = 4.5              # lower than this it is a shrub or a young palm nobody can tell from one
WIDEST_PALM_M = 4.0                           # the radius of the circle with as many cells as the survey has of a palm
SLENDER, SLENDER_BY_SEA = 0.33, 0.36          # crown radius over height
BY_SEA_M = 2.5 * LAVA_REACH_M                 # this near the water is close to the beach
WATERED_REACH_M = 45.0                        # and this near a lawn is among the gardens
PALM_HEIGHT, TREE_HEIGHT = 11.0, 7.0          # metres, where nothing says
PALM_CROWN = (2.1, 3.3)                       # the radius of a palm's crown, whatever the survey took for it
BROAD_CROWN, BROAD_SEEN = 0.36, 0.28          # and a broad tree's at least this share of its height, where nobody saw it and where the survey did
ROW_SPACING_M = 7.0                           # between the trees of a mapped row
PALM_GREENS = [(114, 134, 62), (126, 144, 68), (106, 126, 60), (132, 146, 76), (118, 140, 74)]
BROAD_GREENS = [(106, 126, 78), (116, 136, 84), (100, 120, 80), (122, 142, 88), (112, 130, 74), (126, 140, 88)]


def named_shape(tags: dict) -> int | None:
    """What the map's own words make of a tree, or None."""
    words = " ".join(tags.get(k, "") for k in ("genus", "species", "taxon")).lower().split()
    if words:
        return PALM if PALM_GENERA & set(words) else EVERGREEN
    return {1: CONIFER, 0: EVERGREEN}.get(leaf_class(tags))


def shape_of(ground, east: float, north: float, height: float, crown: float | None, tags: dict | None = None) -> int:
    """The shape of a tree at a point. `crown` is its radius as the lidar saw it, None where it did not."""
    named = named_shape(tags or {})
    if named is not None:
        return named
    e, n = np.array([east]), np.array([north])
    by_sea = ground.shore is not None and float(ground.shore.inland.at(e, n)[0]) < BY_SEA_M
    watered = float(ground.watered.at(e, n)[0]) < WATERED_REACH_M
    if height < MIN_PALM_M or not (by_sea or watered):
        return EVERGREEN
    if crown is not None:
        return PALM if crown <= min(WIDEST_PALM_M, (SLENDER_BY_SEA if by_sea else SLENDER) * height) else EVERGREEN
    lot = float(lattice_noise(np.floor(e), np.floor(n))[0])
    return PALM if lot < (0.75 if by_sea else 0.5) else EVERGREEN


def tree(ground, east: float, north: float, height: float | None, crown: float | None, key: str, tags: dict | None = None) -> tuple:
    """A Tile's tree: east, north, height, colour, crown radius and shape."""
    shape = shape_of(ground, east, north, height or PALM_HEIGHT, crown, tags)
    if height is None:
        height = (PALM_HEIGHT if shape == PALM else TREE_HEIGHT) * (0.8 + 0.4 * float(lattice_noise(np.floor(np.array([north])), np.floor(np.array([east])))[0]))
    if shape == PALM:
        return east, north, height, pick(PALM_GREENS, key), float(np.clip(crown or 0.24 * height, *PALM_CROWN)), PALM
    radius = (max(crown, BROAD_SEEN * height) if crown else BROAD_CROWN * height) if shape == EVERGREEN else 0.15 * height
    return east, north, height, pick(BROAD_GREENS, key), radius, shape


def row_points(line: np.ndarray) -> list:
    """Where the trees of a mapped `tree_row` stand: ROW_SPACING_M apart, one at each end."""
    line = np.asarray(line, float)
    legs = np.hypot(*np.diff(line, axis=0).T)
    along = np.concatenate([[0.0], np.cumsum(legs)])
    count = max(2, int(round(along[-1] / ROW_SPACING_M)) + 1)
    at = np.linspace(0.0, along[-1], count)
    return [(float(e), float(n)) for e, n in zip(np.interp(at, along, line[:, 0]), np.interp(at, along, line[:, 1]))]

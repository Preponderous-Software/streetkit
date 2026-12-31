"""An area without the tropical style builds what it built before the style existed: the digests here were made then."""

import hashlib

import numpy as np
import pytest

from streetkit.adapters.streetkit_tiles import StreetkitTiles
from streetkit.adapters.streetkit_tiles_v2 import read_v1_tiles
from streetkit.build import build_all
from streetkit.core.area import Area
from streetkit.core.osm_model import Feature, OsmData


class Coast:
    """A DEM that rises from the sea in the west to a slope in the east."""

    spacing = 10.0

    def height(self, east, north):
        east, north = np.asarray(east, float), np.asarray(north, float)
        return np.maximum(0.0, (east - 150.0) * 0.08 + np.maximum(0.0, east - 350.0) * 0.5 + (north % 64.0) * 0.01)


class Fake:
    def to_projected(self, lon, lat):
        return 250.0, 250.0


def box(x, y, w, h):
    return np.array([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], float)


def coast_map():
    return OsmData(
        areas=[Feature("w1", {"building": "hotel", "building:levels": "6"}, rings=[box(200, 100, 40, 18)]),
               Feature("w2", {"building": "house"}, rings=[box(260, 200, 12, 9)]),
               Feature("w3", {"natural": "beach"}, rings=[box(150, 60, 30, 300)]),
               Feature("w4", {"leisure": "golf_course"}, rings=[box(280, 260, 90, 120)]),
               Feature("w5", {"leisure": "swimming_pool"}, rings=[box(205, 130, 14, 8)]),
               Feature("w6", {"landuse": "orchard"}, rings=[box(380, 60, 80, 80)])],
        lines=[Feature("w7", {"highway": "residential"}, line=np.array([[190.0, 20.0], [300.0, 480.0]])),
               Feature("w8", {"highway": "footway"}, line=np.array([[190.0, 90.0], [250.0, 90.0]])),
               Feature("w9", {"highway": "track"}, line=np.array([[320.0, 20.0], [480.0, 300.0]]))],
        points=[Feature("n1", {"natural": "tree"}, point=(195.0, 160.0)),
                Feature("n2", {"natural": "tree", "leaf_type": "needleleaved"}, point=(300.0, 180.0))])


def coast(**more):
    return Area("t", 20.9, -156.7, 500.0, 1, 5.0, overview_cell=10.0, keys=((0, 0),), epsg=32604, projection=Fake(), **more)


def digest_of(folder) -> str:
    """Of what a tile set says, to the centimetre, so that it does not hang on a last bit of a machine's arithmetic."""
    total = hashlib.sha256()
    say = lambda a: total.update(np.round(np.asarray(a, np.float64) * 100 + 0.137).astype(np.int64).tobytes())
    for tile in read_v1_tiles(folder)[1].values():
        for part in (tile.heights, tile.colours, tile.trees, *tile.footprints):
            say(part)
        for kind, mesh in sorted(tile.meshes.items()):
            total.update(bytes([kind]))
            for part in (mesh.positions, mesh.normals, mesh.colours, mesh.indices):
                say(part)
    total.update((folder / "overview.bin").read_bytes()[-3 * 51 * 51:])
    return total.hexdigest()[:16]


@pytest.mark.parametrize("options, digest", [
    ({}, "14c8c825000ffc0f"),
    ({"ground": "dry", "terrain": "mountain"}, "51d50ea54f34aace"),
    ({"style": "cyclades"}, "137b812a847827ea"),
])
def test_other_areas_build_as_before(tmp_path, options, digest):
    build_all(coast(**options), coast_map(), Coast(), StreetkitTiles(tmp_path))
    assert digest_of(tmp_path) == digest

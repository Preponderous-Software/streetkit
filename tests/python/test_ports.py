"""The area owns its projection, and a build runs from in-memory adapters: no network, no filesystem."""

import json

import numpy as np
import pytest

from streetkit.adapters.streetkit_tiles import StreetkitTiles, read_manifest
from streetkit.adapters.utm_projection import UtmProjection
from streetkit.build import build_all
from streetkit.core.area import Area, utm_epsg
from streetkit.core.osm_model import Feature, OsmData


@pytest.mark.parametrize("name, lon, lat, epsg", [
    ("Fort Collins", -105.08, 40.585, 32613),
    ("Denver", -104.99, 39.74, 32613),
    ("Amsterdam", 4.90, 52.37, 32631),
    ("Sydney", 151.21, -33.87, 32756),
    ("Quito", -78.47, -0.18, 32717),
    ("date line", 179.99, 10.0, 32660),
    ("antimeridian", -180.0, 10.0, 32601),
])
def test_the_utm_zone_comes_from_the_centre(name, lon, lat, epsg):
    assert utm_epsg(lon, lat) == epsg


def write_area(tmp_path, **extra):
    path = tmp_path / "area.json"
    path.write_text(json.dumps({"name": "a", "centre_lat": 52.37, "centre_lon": 4.90, "tile_size_m": 100, "tiles_across": 2,
                                "cell_m": 10, **extra}))
    return path


def test_an_area_derives_its_crs_unless_area_json_names_one(tmp_path):
    assert Area.load(write_area(tmp_path)).epsg == 32631
    assert Area.load(write_area(tmp_path, epsg=28992)).epsg == 28992


def test_load_builds_the_projection_of_the_areas_crs(tmp_path):
    area = Area.load(write_area(tmp_path), UtmProjection)
    assert area.projection.epsg == 32631
    east, north = area.centre_utm()
    assert 600000 < east < 700000 and 5.8e6 < north < 5.81e6


class GridProjection:
    """lon/lat degrees are thousands of metres: a projection with no network and no pyproj."""
    epsg = 99999

    def to_projected(self, lon, lat):
        return np.asarray(lon) * 1000.0, np.asarray(lat) * 1000.0

    def to_lonlat(self, east, north):
        return np.asarray(east) / 1000.0, np.asarray(north) / 1000.0


class FakeMap:
    def load(self, box):
        osm = OsmData()
        osm.areas.append(Feature("w1", {"building": "house"}, rings=[np.array(
            [(950.0, 1950.0), (960.0, 1950.0), (960.0, 1956.0), (950.0, 1956.0), (950.0, 1950.0)])]))
        osm.lines.append(Feature("w2", {"highway": "residential"}, line=np.array([(910.0, 2010.0), (1090.0, 2010.0)])))
        return osm


class FlatGround:
    spacing = 10.0

    def height(self, east, north):
        return np.asarray(east, np.float64) * 0.0 + 1500.0


class MemorySink:
    def __init__(self):
        self.tiles, self.manifest = {}, None

    def write_tile(self, area, tile, painted, dem, datum, resume):
        key = (tile.ix, tile.iy)
        self.tiles[key] = tile
        return key, 1, "digest"

    def write_overview(self, overview):
        return "overview.bin", 0

    def write_manifest(self, area, datum, sizes, streets, overview):
        self.manifest = (area, datum, sizes)


def fake_area():
    return Area("fake", 2.0, 1.0, 100.0, 2, 10.0).projected_by(GridProjection())


def test_a_build_runs_offline_from_fakes():
    area, sink = fake_area(), MemorySink()
    osm = FakeMap().load(None)
    summary = build_all(area, osm, FlatGround(), sink)
    assert summary["tiles"] == 4 and summary["buildings"] == 1
    manifest_area, datum, sizes = sink.manifest
    assert manifest_area.epsg == area.epsg and datum == 1500 and len(sizes) == 4
    assert sum(len(t.meshes["roads"].positions) > 0 for t in sink.tiles.values()) >= 2


def test_the_manifest_names_the_areas_crs(tmp_path):
    area = Area("fake", 52.37, 4.90, 100.0, 2, 10.0).projected_by(UtmProjection(32631))
    east, north = area.centre_utm()
    osm = OsmData()
    osm.lines.append(Feature("w2", {"highway": "residential"}, line=np.array([(east - 40, north), (east + 40, north)])))
    build_all(area, osm, FlatGround(), StreetkitTiles(tmp_path))
    assert read_manifest(tmp_path / "manifest.txt")["epsg"] == "32631"

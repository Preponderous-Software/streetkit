"""Elevation and lidar sources outside the United States: how they are chosen, which tiles they ask for, and how
their points and rasters land on the area's grid. No network: fakes stand in for every download."""

import json

import numpy as np
import pytest

from streetkit import cli
from streetkit.adapters import ahn_elevation, ahn_lidar, copernicus_dem
from streetkit.adapters.grid_resample import read_raster, resample, target_grid, write_dem
from streetkit.adapters.lidar_gridding import HeightGrid
from streetkit.adapters.usgs_3dep_dem import Dem, Usgs3depFetcher
from streetkit.adapters.utm_projection import UtmProjection
from streetkit.core.area import Area
from streetkit.fetch import fetch


def make_area(tmp_path, **extra):
    path = tmp_path / "area.json"
    path.write_text(json.dumps({"name": "delft", "centre_lat": 52.0143, "centre_lon": 4.3552, "tile_size_m": 500,
                                "tiles_across": 2, "cell_m": 2, **extra}))
    return Area.load(path, UtmProjection)


def test_sources_default_to_the_usgs_ones(tmp_path):
    area = make_area(tmp_path)
    assert (area.elevation, area.lidar, area.osm_block_m) == ("3dep", "usgs", 1000.0)
    area = make_area(tmp_path, elevation="ahn", lidar="ahn", osm_block_m=500)
    assert (area.elevation, area.lidar, area.osm_block_m) == ("ahn", "ahn", 500.0)


def test_an_unknown_source_is_named_with_the_choices():
    with pytest.raises(SystemExit, match="unknown elevation .nope.*copernicus"):
        cli._choose(cli.ELEVATION, "nope", "elevation")


def test_every_choice_has_the_file_the_build_reads():
    assert {name: cls.file for name, cls in cli.ELEVATION.items()} == {
        "3dep": "dem-3dep.tif", "copernicus": "dem-copernicus.tif", "ahn": "dem-ahn.tif"}


def test_the_class_codes_of_ahn_make_the_ndsm():
    grid = HeightGrid((0.0, 0.0, 2.0, 1.0), ahn_lidar.NOISE)
    #                 ground, building, noise above the roof, an unclassified tree top
    x, y = np.array([0.5, 1.5, 1.5, 0.5, 1.5]), np.array([0.5] * 5)
    z = np.array([10.0, 17.0, 90.0, 14.0, 19.0])
    classes = np.array([2, 6, 18, 1, 1])
    grid.add(x, y, z, classes, np.ones(5, int))
    height, leafy, seen = grid.result()
    assert height[0, 0] == pytest.approx(4.0)   # the unclassified point is the highest left in cell 0
    assert height[0, 1] > 0 and seen.all()      # filled from the ground beside it; the noise at 90 m is dropped
    assert height.max() < 20


def test_points_outside_the_grid_or_of_noise_classes_are_ignored():
    grid = HeightGrid((0.0, 0.0, 2.0, 2.0), (7, 18))
    grid.add(np.array([5.0, 0.5]), np.array([0.5, 0.5]), np.array([30.0, 40.0]), np.array([2, 18]), np.ones(2, int))
    assert not grid.result()[2].any()


def test_split_pulses_make_a_cell_leafy():
    grid = HeightGrid((0.0, 0.0, 1.0, 1.0), ())
    grid.add(np.array([0.5, 0.5]), np.array([0.5, 0.5]), np.array([5.0, 6.0]), np.array([2, 1]), np.array([1, 3]))
    assert grid.result()[1][0, 0] == pytest.approx(0.5)


SHEET = ("37EN1", 80000.0, 443750.0, 85000.0, 450000.0)


@pytest.mark.parametrize("number, west, north", [(1, 79980, 450020), (10, 83980, 448770), (15, 83980, 447520),
                                                  (20, 83980, 446270), (25, 83980, 445020)])
def test_ahn_tiles_are_numbered_west_to_east_and_north_to_south(number, west, north):
    box = ahn_lidar.tile_extents(SHEET, number)
    assert (box[0], box[3]) == (west, north)
    assert box[2] - box[0] == 1040 and box[3] - box[1] == 1290


def test_an_area_inside_one_tile_asks_for_that_tile_only():
    x, y = np.array([84100.0, 84900.0]), np.array([447600.0, 448600.0])
    assert ahn_lidar.tiles_over([SHEET], x, y) == ["37EN1_10"]


def test_a_point_in_the_overlap_does_not_pull_in_the_neighbour():
    x, y = np.array([84100.0, 83990.0]), np.array([447600.0, 447600.0])
    assert ahn_lidar.tiles_over([SHEET], x, y) == ["37EN1_10"]


def test_a_point_outside_every_sheet_is_an_error():
    with pytest.raises(RuntimeError, match="no AHN tile"):
        ahn_lidar.tiles_over([SHEET], np.array([10.0]), np.array([10.0]))


def test_a_point_past_the_overlap_does_():
    x, y = np.array([84100.0, 83900.0]), np.array([447600.0, 447600.0])
    assert ahn_lidar.tiles_over([SHEET], x, y) == ["37EN1_09", "37EN1_10"]


def test_the_sheet_index_gives_names_and_extents():
    ring = [[80000, 443750], [85000, 443750], [85000, 450000], [80000, 450000], [80000, 443750]]
    index = {"features": [{"properties": {"kaartbladNr": "M_37EN1"}, "geometry": {"coordinates": [ring]}}]}
    assert ahn_lidar._sheets(index) == [SHEET]


def test_copernicus_tiles_are_named_by_their_south_west_corner():
    assert copernicus_dem.tile_name(4, 52) == "Copernicus_DSM_COG_10_N52_00_E004_00_DEM"
    assert copernicus_dem.tile_name(-71, -34) == "Copernicus_DSM_COG_10_S34_00_W071_00_DEM"


def test_an_area_over_a_degree_line_needs_both_tiles():
    assert copernicus_dem.tiles_over([(3.99, 52.5), (4.01, 52.6)]) == [(3, 52), (4, 52)]


def test_ahn_asks_pdok_for_the_dtm_in_the_dutch_grid(tmp_path):
    box = ahn_elevation.rd_box(make_area(tmp_path))
    url = ahn_elevation.coverage_url(box)
    assert "coverageid=dtm_05m" in url and "subset=x%28" in url
    assert 80000 < box[0] < box[2] < 90000 and 440000 < box[1] < box[3] < 450000


class Serves:
    """An HttpClient that hands out one prepared file for any download."""

    def __init__(self, source):
        self.source, self.asked = source, []

    def download(self, url, path):
        self.asked.append(url)
        path.write_bytes(self.source.read_bytes())

    def get(self, url, **kw):
        self.asked.append(url)
        return self.source.read_bytes()


def write_raster(path, values, west, north, dx, dy):
    import tifffile

    geo = {"extratags": [(33550, "d", 3, (dx, dy, 0.0)), (33922, "d", 6, (0.0, 0.0, 0.0, west, north, 0.0))]}
    tifffile.imwrite(path, values.astype(np.float32), **geo)


def test_a_raster_in_degrees_is_resampled_onto_the_grid(tmp_path):
    """Heights that rise one metre per degree of longitude come out as the same ramp at each cell centre."""
    area = make_area(tmp_path)
    cols = np.arange(400) * 0.0005 + 4.3
    values = np.tile(cols - 4.3, (400, 1)) * 1000
    source = tmp_path / "cop.tif"
    write_raster(source, values, 4.3, 52.1, 0.0005, 0.0005)
    out = resample(area, *read_raster(source)[:1], 4326, 4.3, 52.1, 0.0005, 0.0005)
    assert out.shape == (target_grid(area)[2],) * 2
    lon, _ = area.projection.to_lonlat(*area.centre_utm())
    centre = out[out.shape[0] // 2, out.shape[1] // 2]
    assert centre == pytest.approx((lon - 4.3) * 1000, abs=0.5)


def test_cells_the_raster_does_not_cover_are_nan_and_read_as_the_median(tmp_path):
    area = make_area(tmp_path)
    source = tmp_path / "small.tif"
    write_raster(source, np.full((10, 10), 3.0), 4.3552, 52.0143, 0.0005, 0.0005)
    out = resample(area, *read_raster(source)[:1], 4326, 4.3552, 52.0143, 0.0005, 0.0005)
    assert np.isnan(out).any() and np.nanmax(out) == pytest.approx(3.0)
    path = tmp_path / "dem.tif"
    write_dem(path, area, out)
    assert Dem(path).height(np.array([area.centre_utm()[0]]), np.array([area.centre_utm()[1]]))[0] == pytest.approx(3.0)


def test_copernicus_downloads_each_tile_once_and_writes_the_areas_grid(tmp_path):
    area = make_area(tmp_path)
    source = tmp_path / "tile.tif"
    write_raster(source, np.full((3600, 2400), 1.5), 4.0, 53.0, 1 / 2400, 1 / 3600)
    http = Serves(source)
    raw = tmp_path / "raw"
    path, where = copernicus_dem.CopernicusDem(http).fetch(area, raw, tmp_path / "cache")
    assert path == raw / "dem-copernicus.tif" and where.endswith("N52_00_E004_00_DEM.tif")
    assert len(http.asked) == 1 and Dem(path).spacing == area.cell
    copernicus_dem.CopernicusDem(http).fetch(area, raw, tmp_path / "cache")
    assert len(http.asked) == 1   # cached


class FakeFetcher:
    file = "dem-fake.tif"

    def fetch(self, area, raw, cache):
        path = raw / self.file
        path.write_bytes(b"dem")
        return path, "https://example.test/dem"


def test_fetch_pins_whatever_elevation_it_is_given(tmp_path, monkeypatch):
    monkeypatch.setattr("streetkit.fetch.block_urls", lambda area: [("osm-0-0.osm", "https://example.test/osm")])
    monkeypatch.setattr("streetkit.fetch.time.sleep", lambda s: None)
    http = Serves(tmp_path / "osm.src")
    (tmp_path / "osm.src").write_text("<osm/>")
    fetch(make_area(tmp_path), tmp_path / "raw", http, FakeFetcher())
    pinned = json.loads((tmp_path / "raw" / "SOURCES.json").read_text())
    assert set(pinned) == {"osm-0-0.osm", "dem-fake.tif"} and pinned["dem-fake.tif"]["url"] == "https://example.test/dem"


def test_3dep_fetch_keeps_a_file_it_already_has(tmp_path):
    area = make_area(tmp_path)
    http = Serves(tmp_path / "dem.src")
    (tmp_path / "dem.src").write_bytes(b"tif")
    fetcher = Usgs3depFetcher(http)
    path, url = fetcher.fetch(area, tmp_path / "raw", tmp_path / "cache")
    fetcher.fetch(area, tmp_path / "raw", tmp_path / "cache")
    assert path.name == "dem-3dep.tif" and len(http.asked) == 1 and "3DEPElevation" in url

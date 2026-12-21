"""The streetkit command's export and transit commands, run against a built tile set and a small feed."""

import json
import sys
from pathlib import Path

import numpy as np
import pytest

from streetkit import cli
from streetkit.adapters.streetkit_tiles import StreetkitTiles
from streetkit.adapters.utm_projection import UtmProjection
from streetkit.build import build_all
from streetkit.core.area import Area
from streetkit.core.osm_model import Feature, OsmData

sys.path.insert(0, str(Path(__file__).parent))
from test_transit import feed   # noqa: E402  (the same small GTFS zip the transit tests use)

AREA = {"name": "fixture", "centre_lat": 40.5877, "centre_lon": -105.0761, "tile_size_m": 100, "tiles_across": 2, "cell_m": 10}


class Flat:
    def height(self, east, north):
        return np.asarray(east, np.float64) * 0 + 1500.0


@pytest.fixture
def project(tmp_path):
    """An area.json and the tiles built from it, like a project folder."""
    area_json = tmp_path / "area.json"
    area_json.write_text(json.dumps(AREA))
    area = Area.load(area_json, UtmProjection)
    east, north = area.centre_utm()
    osm = OsmData()
    osm.areas.append(Feature("w1", {"building": "house"}, rings=[np.array(
        [(east - 20, north - 20), (east - 10, north - 20), (east - 10, north - 12), (east - 20, north - 12)])]))
    build_all(area, osm, Flat(), StreetkitTiles(tmp_path / "tiles"))
    return area_json, tmp_path / "tiles"


def test_export_writes_gltf_per_tile(project, tmp_path):
    area_json, tiles = project
    out = tmp_path / "gltf"
    assert cli.main(["export", "--area", str(area_json), "--out", str(tiles), "--format", "gltf", "--export-dir", str(out)]) == 0
    assert len(list(out.glob("*.glb"))) == 4 and not (out / "tileset.json").exists()


def test_export_3dtiles_with_a_viewer(project, tmp_path):
    area_json, tiles = project
    out = tmp_path / "3d"
    cli.main(["export", "--area", str(area_json), "--out", str(tiles), "--format", "3dtiles", "--viewer",
              "--geoid-offset-m", "-17", "--export-dir", str(out)])
    assert json.loads((out / "tileset.json").read_text())["asset"]["version"] == "1.1"
    assert (out / "index.html").exists()


def test_export_needs_a_format(project, capsys):
    with pytest.raises(SystemExit):
        cli.main(["export", "--area", str(project[0])])
    assert "--format" in capsys.readouterr().err


def test_a_viewer_needs_3d_tiles(project):
    with pytest.raises(SystemExit):
        cli.main(["export", "--area", str(project[0]), "--format", "gltf", "--viewer"])


def test_transit_writes_the_file_beside_the_tiles(project, tmp_path, capsys):
    area_json, tiles = project
    rows = "t1,08:00:00,08:00:00,s0,1\nt1,08:01:00,08:01:00,s1,2\nt1,08:02:00,08:02:00,s2,3\n"
    gtfs = feed(tmp_path, "t1,r1,wk,\n", rows)
    cli.main(["transit", "--area", str(area_json), "--out", str(tiles), "--feed", str(gtfs)])
    assert (tiles / "area.transit").stat().st_size > 0
    assert "1 routes" in capsys.readouterr().out


def test_transit_needs_a_feed(project):
    with pytest.raises(SystemExit):
        cli.main(["transit", "--area", str(project[0])])


def test_planes_are_not_for_cities(tmp_path):
    area_json = tmp_path / "area.json"
    area_json.write_text(json.dumps({**AREA, "boundary_relation": 123, "roofs": "planes"}))
    with pytest.raises(SystemExit):
        cli.main(["build", "--area", str(area_json)])

import json
import struct

import numpy as np
import pytest

from streetkit.export.__main__ import export
from streetkit.export import georef
from streetkit.export.georef import Georeference, geoid_undulation
from streetkit.export.glb import GlbBuilder
from streetkit.export.tile_reader import read_tile, read_tile_set
from streetkit.export.tile_to_glb import terrain_mesh, tile_to_glb, tree_mesh
from streetkit.export.tileset import tile_extent, write_tileset
from streetkit.geo import Area
from streetkit.osm import Feature, OsmData
from streetkit.adapters.streetkit_tiles import StreetkitTiles
from streetkit.build import build_all


class SlopingDem:
    def height(self, east, north):
        return 1500.0 + (np.asarray(east, np.float64) - 1000.0) * 0.01


class FixtureArea(Area):
    def centre_utm(self):
        return 1000.0, 2000.0


@pytest.fixture(scope="module")
def tiles(tmp_path_factory):
    """The C++ tests' fixture: a house, a road across a tile edge and a tree on sloping ground."""
    osm = OsmData()
    osm.areas.append(Feature("w1", {"building": "house"}, rings=[np.array([(950.0, 1950.0), (960.0, 1950.0), (960.0, 1956.0), (950.0, 1956.0)])]))
    osm.lines.append(Feature("w2", {"highway": "residential"}, line=np.array([(910.0, 2010.0), (1090.0, 2010.0)])))
    osm.points.append(Feature("n3", {"natural": "tree"}, point=(1040.0, 1940.0)))
    out = tmp_path_factory.mktemp("tiles")
    build_all(FixtureArea("fixture", 40.6, -105.0, 100.0, 2, 10.0), osm, SlopingDem(), StreetkitTiles(out))
    return out


def glb_json(data: bytes) -> dict:
    length = struct.unpack_from("<I", data, 12)[0]
    return json.loads(data[20:20 + length])


def test_reader_finds_every_tile_and_part(tiles):
    manifest, paths = read_tile_set(tiles)
    assert (manifest.epsg, manifest.tile_size, manifest.cell) == (32613, 100.0, 10.0)
    assert len(paths) == len(manifest.keys) == 4
    all_tiles = [read_tile(p) for p in paths]
    assert {m.kind for t in all_tiles for m in t.meshes} >= {"buildings", "roads"}
    assert sum(len(t.trees) for t in all_tiles) == 1
    tile = all_tiles[0]
    assert tile.samples == 11 and tile.heights.shape == (13, 13) and tile.colours.shape == (11, 11, 3)


def test_reader_rejects_other_files(tmp_path):
    (tmp_path / "x.tile").write_bytes(b"NOTATILE" + bytes(60))
    with pytest.raises(ValueError):
        read_tile(tmp_path / "x.tile")


def test_terrain_is_counter_clockwise_from_above_and_follows_the_slope(tiles):
    _, paths = read_tile_set(tiles)
    tile = read_tile(paths[0])
    positions, normals, colours, indices = terrain_mesh(tile)
    triangles = positions[indices.reshape(-1, 3)]
    face = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    assert (face[:, 1] > 0).all()
    assert (normals[:, 1] > 0.9).all() and normals[:, 0].max() < 0       # the ground rises to the east, so it faces west
    assert positions[:, 0].max() == pytest.approx(tile.size)
    assert positions[:, 2].max() == pytest.approx(tile.size)


def test_trees_are_whole_meshes_facing_outwards(tiles):
    trees = np.array([[10, 2, 20, 12, 3, 0.1, 0.3, 0.1], [40, 0, 5, 8, 2, 0.1, 0.3, 0.1]], np.float32)
    positions, normals, colours, indices = tree_mesh(trees)
    assert indices.max() < len(positions) == len(normals) == len(colours)
    assert positions[:, 1].max() == pytest.approx(14.0)
    assert (colours >= 0).all() and (colours <= 1).all()


def test_glb_is_aligned_and_names_every_kind(tiles):
    _, paths = read_tile_set(tiles)
    all_tiles = [read_tile(p) for p in paths]
    tile = next(t for t in all_tiles if t.meshes)
    data = tile_to_glb(tile)
    magic, version, total = struct.unpack_from("<4sII", data)
    assert (magic, version, total) == (b"glTF", 2, len(data)) and len(data) % 4 == 0
    doc = glb_json(data)
    kinds = [n["extras"]["kind"] for n in doc["nodes"]]
    assert kinds[0] == "terrain" and set(kinds) >= {m.kind for m in tile.meshes}
    with_trees = next(t for t in all_tiles if len(t.trees))
    assert "trees" in [n["extras"]["kind"] for n in glb_json(tile_to_glb(with_trees))["nodes"]]
    for accessor in doc["accessors"]:
        assert doc["bufferViews"][accessor["bufferView"]]["byteOffset"] % 4 == 0


def test_large_meshes_get_32_bit_indices():
    glb = GlbBuilder()
    n = 70000
    glb.add_mesh("m", np.zeros((n, 3)), np.zeros((n, 3)), np.zeros((n, 3)), np.array([0, 1, n - 1]))
    doc = glb_json(glb.build())
    assert doc["accessors"][3]["componentType"] == 5125


def test_tile_transform_puts_the_origin_on_the_ground_with_up_away_from_the_earth():
    geo = Georeference(32613)
    m = np.array(geo.tile_transform(500000.0, 4490000.0, 1500.0)).reshape(4, 4).T
    origin, east, north, up = m[:3, 3], m[:3, 0], m[:3, 1], m[:3, 2]
    assert np.linalg.norm(origin) == pytest.approx(6.37e6, rel=0.01)
    assert np.dot(up, origin / np.linalg.norm(origin)) > 0.999
    assert np.allclose(np.cross(east, north), up) and abs(np.dot(east, north)) < 1e-9
    assert east[0] * -origin[1] + east[1] * origin[0] > 0          # east runs anticlockwise seen from the north pole


def test_tileset_covers_every_tile_where_it_sits_on_earth(tiles):
    manifest, paths = read_tile_set(tiles)
    extents = {k: tile_extent(read_tile(p)) for k, p in zip(manifest.keys, paths)}
    tileset = write_tileset(manifest, extents, lambda key: f"{key[0]}_{key[1]}.glb", geoid_offset_m=0.0)
    assert tileset["asset"]["version"] == "1.1"
    children = tileset["root"]["children"]
    assert len(children) == 4 and all(c["content"]["uri"].endswith(".glb") for c in children)
    west, south, east, north, low, high = tileset["root"]["boundingVolume"]["region"]
    assert west < east and south < north and manifest.datum - 50 < low < high < manifest.datum + 50
    assert all(len(c["transform"]) == 16 for c in children)
    assert tileset["geometricError"] >= max(c["geometricError"] for c in children)


def test_export_writes_glb_tileset_and_viewer(tiles, tmp_path):
    export(tiles, tmp_path, "3dtiles", viewer=True, geoid_offset_m=0.0)
    assert len(list(tmp_path.glob("*.glb"))) == 4
    assert json.loads((tmp_path / "tileset.json").read_text())["root"]["children"]
    assert "tileset.json" in (tmp_path / "index.html").read_text()


def test_gltf_export_writes_no_tileset(tiles, tmp_path):
    export(tiles, tmp_path, "gltf", viewer=False)
    assert len(list(tmp_path.glob("*.glb"))) == 4 and not (tmp_path / "tileset.json").exists()


def _tileset_at(tiles, **kwargs):
    manifest, paths = read_tile_set(tiles)
    extents = {k: tile_extent(read_tile(p)) for k, p in zip(manifest.keys, paths)}
    return manifest, write_tileset(manifest, extents, lambda key: f"{key[0]}_{key[1]}.glb", **kwargs)


def test_geoid_offset_lowers_the_whole_tileset_by_the_undulation(tiles):
    _, level = _tileset_at(tiles, geoid_offset_m=0.0)
    _, lowered = _tileset_at(tiles, geoid_offset_m=-16.8)
    low0, high0 = level["root"]["boundingVolume"]["region"][4:]
    low1, high1 = lowered["root"]["boundingVolume"]["region"][4:]
    assert (low1 - low0, high1 - high0) == pytest.approx((-16.8, -16.8))
    up = np.array(level["root"]["children"][0]["transform"][8:11])
    moved = np.array(lowered["root"]["children"][0]["transform"][12:15]) - np.array(level["root"]["children"][0]["transform"][12:15])
    assert np.dot(moved, up) == pytest.approx(-16.8, abs=1e-6)


def test_missing_geoid_grid_warns_and_uses_no_offset(tiles, monkeypatch):
    monkeypatch.setattr(georef, "geoid_undulation", lambda lon, lat: None)
    with pytest.warns(UserWarning, match="geoid"):
        _, tileset = _tileset_at(tiles)
    _, level = _tileset_at(tiles, geoid_offset_m=0.0)
    assert tileset["root"]["boundingVolume"] == level["root"]["boundingVolume"]


def test_geoid_undulation_in_colorado_is_about_minus_17_metres():
    offset = geoid_undulation(-105.07, 40.58)
    if offset is None:
        pytest.skip("the GEOID18 grid could not be fetched (no network)")
    assert offset == pytest.approx(-16.8, abs=1.0)

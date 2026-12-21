import gzip
import struct

import numpy as np
import pytest

from streetkit.adapters.streetkit_tiles import StreetkitTiles
from streetkit.build import build_all
from streetkit.export.__main__ import main
from streetkit.export.block_palette import VANILLA
from streetkit.export.tile_reader import read_tile, read_tile_set
from streetkit.export.voxel_export import ATTRIBUTION, export_voxels, place_in_world
from streetkit.export.voxels import VoxelConfig, voxelise_tile
from streetkit.geo import Area
from streetkit.osm import Feature, OsmData


class SlopingDem:
    def height(self, east, north):
        return 1500.0 + (np.asarray(east, np.float64) - 1000.0) * 0.01


class FixtureArea(Area):
    def centre_utm(self):
        return 1000.0, 2000.0


@pytest.fixture(scope="module")
def tiles(tmp_path_factory):
    osm = OsmData()
    osm.areas.append(Feature("w1", {"building": "house"}, rings=[np.array([(950.0, 1950.0), (960.0, 1950.0), (960.0, 1956.0), (950.0, 1956.0)])]))
    osm.lines.append(Feature("w2", {"highway": "residential"}, line=np.array([(910.0, 2010.0), (1090.0, 2010.0)])))
    osm.points.append(Feature("n3", {"natural": "tree"}, point=(1040.0, 1940.0)))
    out = tmp_path_factory.mktemp("tiles")
    build_all(FixtureArea("fixture", 40.6, -105.0, 100.0, 2, 10.0), osm, SlopingDem(), StreetkitTiles(out))
    return out


@pytest.fixture(scope="module")
def grids(tiles):
    manifest, paths = read_tile_set(tiles)
    return {key: voxelise_tile(read_tile(path)) for key, path in zip(manifest.keys, paths)}


def names_in(grid):
    return {grid.palette[i] for i in np.unique(grid.blocks)}


def read_nbt(data: bytes):
    """A hand decoder for the tags the schematic uses, so the test does not trust the writer's own encoder."""
    at = 0

    def take(fmt):
        nonlocal at
        (value,) = struct.unpack_from(fmt, data, at)
        at += struct.calcsize(fmt)
        return value

    def text():
        nonlocal at
        n = take(">H")
        at += n
        return data[at - n:at].decode()

    def payload(tag):
        nonlocal at
        if tag == 2:
            return take(">h")
        if tag == 3:
            return take(">i")
        if tag == 7:
            n = take(">i")
            at += n
            return data[at - n:at]
        if tag == 8:
            return text()
        if tag == 10:
            out = {}
            while (inner := take(">B")) != 0:
                name = text()
                out[name] = payload(inner)
            return out
        if tag == 11:
            return [take(">i") for _ in range(take(">i"))]
        raise ValueError(tag)

    assert take(">B") == 10
    assert text() == ""
    return payload(10)


def test_palette_names_start_with_air_and_are_unique():
    names = VANILLA.names()
    assert names[0] == "minecraft:air" and len(set(names)) == len(names) < 128


def test_ground_is_filled_under_the_surface(grids):
    grid = grids[(0, 0)] if (0, 0) in grids else next(iter(grids.values()))
    column = grid.blocks[:, 5, 5]
    solid = np.flatnonzero(column)
    assert len(solid) == VoxelConfig.fill_depth and (np.diff(solid) == 1).all()
    assert grid.palette[column[solid[-1]]] == "minecraft:grass_block"
    assert grid.palette[column[solid[-2]]] == "minecraft:dirt"
    assert grid.palette[column[solid[0]]] == "minecraft:stone"


def test_the_road_house_and_tree_are_voxelised(grids):
    found = set().union(*(names_in(g) for g in grids.values()))
    assert VANILLA.road in found
    assert VANILLA.log in found
    assert any("leaves" in name for name in found)
    assert found & {name for _, name in VANILLA.roofs}
    assert found & {name for _, name in VANILLA.walls}


def test_a_house_is_solid_from_the_ground_to_its_roof(grids):
    roofs = {name for _, name in VANILLA.roofs}
    for grid in grids.values():
        roof_ids = [i for i, name in enumerate(grid.palette) if name in roofs]
        under_roof = np.isin(grid.blocks, roof_ids).any(axis=0)
        if under_roof.any():
            break
    heights = np.where(under_roof, (grid.blocks != 0).sum(axis=0), 0)
    z, x = np.unravel_index(heights.argmax(), heights.shape)
    layers = np.flatnonzero(grid.blocks[:, z, x])
    assert heights.max() > VoxelConfig.fill_depth + 2 and (np.diff(layers) == 1).all()


def test_world_placement_fits_the_height_range_and_aligns_tiles(grids):
    placed = place_in_world(grids, 100, VoxelConfig())
    assert len({g.shape[0] for g in placed.values()}) == 1
    assert len({g.y0 for g in placed.values()}) == 1
    assert {(g.x0, g.z0) for g in placed.values()} == {(0, 0), (100, 0), (0, 100), (100, 100)}
    lowest = min(g.y0 for g in placed.values())
    assert lowest == VoxelConfig().base_y - VoxelConfig().fill_depth + 1


def test_an_area_that_does_not_fit_is_refused(grids):
    with pytest.raises(ValueError, match="cannot fit"):
        place_in_world(grids, 100, VoxelConfig(base_y=319))


def test_schematic_round_trips(tiles, tmp_path):
    report = export_voxels(tiles, tmp_path, "schem")
    assert report.tiles == 4 and len(report.files) == 4
    schematic = read_nbt(gzip.decompress(report.files[0].read_bytes()))["Schematic"]
    width, height, length = schematic["Width"], schematic["Height"], schematic["Length"]
    assert (schematic["Version"], width, length) == (3, 100, 100)
    palette = {v: k for k, v in schematic["Blocks"]["Palette"].items()}
    data = np.frombuffer(schematic["Blocks"]["Data"], np.uint8).reshape(height, length, width)
    names = {palette[i] for i in np.unique(data)}
    assert "minecraft:grass_block" in names
    assert schematic["Metadata"]["Attribution"] == ATTRIBUTION and "OpenStreetMap" in ATTRIBUTION
    assert len(schematic["Offset"]) == 3


def test_schematic_reads_with_nbtlib(tiles, tmp_path):
    nbtlib = pytest.importorskip("nbtlib")
    report = export_voxels(tiles, tmp_path, "schem")
    root = nbtlib.load(report.files[0])
    assert int(root["Schematic"]["Version"]) == 3


def test_npz_merged_region(tiles, tmp_path):
    report = export_voxels(tiles, tmp_path, "npz", merged=True)
    assert [f.name for f in report.files] == ["region.npz"] and report.size[0] == report.size[2] == 200
    archive = np.load(report.files[0])
    assert archive["blocks"].shape == (report.size[1], 200, 200)
    assert archive["palette"][0] == "minecraft:air"
    assert "OpenStreetMap" in str(archive["attribution"])


def test_command_line_exports_chosen_tiles(tiles, tmp_path, capsys):
    manifest, _ = read_tile_set(tiles)
    key = manifest.keys[0]
    main([str(tiles), str(tmp_path), "--format", "voxels", "--only", f"{key[0]},{key[1]}"])
    assert [f.name for f in tmp_path.iterdir()] == [f"{key[0]}_{key[1]}.schem"]
    assert "1 tile(s)" in capsys.readouterr().out


def test_unknown_tile_is_an_error(tiles, tmp_path):
    with pytest.raises(ValueError, match="not in the set"):
        export_voxels(tiles, tmp_path, "schem", [(1, 1)])


def test_voxel_options_need_the_voxel_format(tiles, tmp_path):
    with pytest.raises(SystemExit):
        main([str(tiles), str(tmp_path), "--format", "gltf", "--merge"])

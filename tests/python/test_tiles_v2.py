import hashlib
import importlib.util
from pathlib import Path

import numpy as np
import pytest

from streetkit.adapters.streetkit_tiles_v2 import HEADER, MAGIC, StreetkitTilesV2, digest, read_v1_tile
from streetkit.core.tile_tree import children_mask, top_level
from streetkit.tiles_v2 import convert

FIXTURE = Path(__file__).parents[1] / "make_fixture.py"


def fixture_module():
    spec = importlib.util.spec_from_file_location("make_fixture", FIXTURE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def v1(tmp_path_factory):
    out = tmp_path_factory.mktemp("v1")
    fixture_module().main(out)
    return out


def files_of(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def test_top_level_is_where_the_tiles_first_share_one():
    assert top_level([(5, 5)]) == 0
    assert top_level([(9, 19), (10, 19), (9, 20), (10, 20)]) == 3
    assert top_level([(2, 0), (3, 1)]) == 1


def test_children_mask_has_east_in_bit_zero_and_north_in_bit_one():
    assert children_mask(1, 0, 0, {(1, 0), (0, 1)}) == 0b0110
    assert children_mask(1, 1, 1, {(3, 3)}) == 0b1000


def test_rebuilding_gives_the_same_files(v1, tmp_path):
    convert(v1, tmp_path / "a")
    convert(v1, tmp_path / "b")
    assert files_of(tmp_path / "a") == files_of(tmp_path / "b")


def test_every_file_is_named_by_its_hash(v1, tmp_path):
    report = convert(v1, tmp_path)
    names = files_of(tmp_path)
    for path, data in names.items():
        if path.startswith(("t/", "m/")):
            name = Path(path).stem
            assert name == hashlib.sha256(data).hexdigest()[:32] == digest(data) and Path(path).parent.name == name[:2]
    assert sum(1 for p in names if p.startswith("t/")) == sum(report.tiles.values())
    root = names["manifest2.txt"].decode().splitlines()
    assert root[0] == "streetkit-manifest 2" and "compression none" in root and f"levels {report.levels}" in root
    assert any(line.startswith(f"root {report.levels - 1} ") and line.endswith(report.root_hash) for line in root)


def test_level_zero_keeps_the_ground_and_gains_a_skirt(v1, tmp_path):
    convert(v1, tmp_path)
    old = read_v1_tile(sorted(v1.glob("*.tile"))[0].read_bytes())
    new = next(p for p in (tmp_path / "t").rglob("*.tile") if HEADER.unpack_from(p.read_bytes())[2:5] == (0, old.ix, old.iy))
    data = new.read_bytes()
    header = HEADER.unpack_from(data)
    assert header[0] == MAGIC and header[1] == 2 and header[8] == old.samples and header[9] == len(old.meshes) + 1 and header[12] == 0
    side = old.samples + 2
    heights = np.frombuffer(data, np.float32, side * side, HEADER.size)
    assert (heights == old.heights.reshape(-1)).all()


def test_geometric_error_never_shrinks_going_up(v1, tmp_path):
    convert(v1, tmp_path)
    errors = {}
    for m in (tmp_path / "m").rglob("*.manifest"):
        for line in m.read_text().splitlines():
            if line.startswith("tile "):
                _, level, ix, iy, _, _, error, *_ = line.split()
                errors[(int(level), int(ix), int(iy))] = float(error)
    assert all(e == 0 for k, e in errors.items() if k[0] == 0)
    for (level, ix, iy), error in errors.items():
        if level:
            assert error >= max(errors.get((level - 1, 2 * ix + a, 2 * iy + b), 0) for a in (0, 1) for b in (0, 1))


def test_the_sink_makes_the_same_pyramid_as_converting_the_v1_tiles(v1, tmp_path):
    convert(v1, tmp_path / "converted")
    fixture_module().main(tmp_path / "sunk", StreetkitTilesV2)
    assert files_of(tmp_path / "sunk") == files_of(tmp_path / "converted")


def test_the_world_file_holds_the_streets_places_and_start_of_the_v1_manifest(v1, tmp_path):
    convert(v1, tmp_path)
    root = (tmp_path / "manifest2.txt").read_text().splitlines()
    name = next(line.split()[1] for line in root if line.startswith("world "))
    world = (tmp_path / "w" / name[:2] / f"{name}.world").read_bytes()
    assert digest(world) == name
    lines = world.decode().splitlines()
    wanted = [line for line in (v1 / "manifest.txt").read_text().splitlines() if line.split()[0] in ("latitude", "start", "street", "road", "sign", "place")]
    assert lines[0] == "streetkit-world 1" and lines[1:] == wanted and any(line.startswith("start ") for line in lines)


def test_zstd_stores_each_tile_and_the_world_file_as_one_frame(v1, tmp_path):
    zstandard = pytest.importorskip("zstandard")
    plain, packed = tmp_path / "plain", tmp_path / "packed"
    convert(v1, plain)
    report = convert(v1, packed, compression="zstd")
    assert "compression zstd" in (packed / "manifest2.txt").read_text().splitlines()
    stored = sorted(p.stat().st_size for p in (packed / "t").rglob("*.tile"))
    assert sum(stored) == report.total_bytes
    raw = sorted(len(zstandard.ZstdDecompressor().decompress(p.read_bytes())) for p in (packed / "t").rglob("*.tile"))
    assert raw == sorted(p.stat().st_size for p in (plain / "t").rglob("*.tile"))
    assert sum(stored) < sum(raw)
    for path in (packed / "t").rglob("*.tile"):
        data = path.read_bytes()
        assert data[:4] == b"\x28\xb5\x2f\xfd" and path.stem == digest(data)
    again = tmp_path / "again"
    convert(v1, again, compression="zstd")
    assert files_of(packed) == files_of(again)

"""`python -m streetkit.export <tiles-dir> <out-dir> --format gltf|3dtiles [--viewer]`"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .georef import Georeference
from .tile_reader import read_tile, read_tile_set
from .tile_to_glb import tile_to_glb
from .tileset import tile_extent, write_tileset
from .viewer import viewer_page


def export(tiles_dir: Path, out_dir: Path, fmt: str, viewer: bool) -> None:
    manifest, paths = read_tile_set(tiles_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    extents = {}
    for key, path in zip(manifest.keys, paths):
        tile = read_tile(path)
        (out_dir / _glb_name(key)).write_bytes(tile_to_glb(tile))
        extents[key] = tile_extent(tile)
    if fmt == "3dtiles":
        tileset = write_tileset(manifest, extents, lambda key: _glb_name(key))
        (out_dir / "tileset.json").write_text(json.dumps(tileset, indent=1))
    if viewer:
        centre = Georeference(manifest.epsg).lonlat(*_centre(manifest))
        (out_dir / "index.html").write_text(viewer_page(manifest.name, centre[0]))


def _glb_name(key: tuple[int, int]) -> str:
    return f"{key[0]}_{key[1]}.glb"


def _centre(manifest) -> tuple[float, float]:
    xs = [ix for ix, _ in manifest.keys]
    ys = [iy for _, iy in manifest.keys]
    size = manifest.tile_size
    return (min(xs) + max(xs) + 1) * size / 2, (min(ys) + max(ys) + 1) * size / 2


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m streetkit.export", description=__doc__)
    parser.add_argument("tiles", type=Path, help="a built tile directory (manifest.txt and *.tile)")
    parser.add_argument("out", type=Path, help="directory for the exported files")
    parser.add_argument("--format", choices=["gltf", "3dtiles"], required=True)
    parser.add_argument("--viewer", action="store_true", help="also write index.html, a CesiumJS viewer (3dtiles only)")
    args = parser.parse_args(argv)
    if args.viewer and args.format != "3dtiles":
        parser.error("--viewer needs --format 3dtiles")
    export(args.tiles, args.out, args.format, args.viewer)


if __name__ == "__main__":
    main()

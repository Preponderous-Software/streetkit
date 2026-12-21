"""`python -m streetkit.export <tiles-dir> <out-dir> --format gltf|3dtiles|voxels [--viewer]`"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .georef import Georeference
from .tile_reader import read_tile, read_tile_set
from .tile_to_glb import tile_to_glb
from .tileset import centre_of, tile_extent, write_tileset
from .viewer import viewer_page
from .voxel_export import WRITERS, export_voxels
from .voxels import VoxelConfig


def export(tiles_dir: Path, out_dir: Path, fmt: str, viewer: bool, geoid_offset_m: float | None = None) -> None:
    manifest, paths = read_tile_set(tiles_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    extents = {}
    for key, path in zip(manifest.keys, paths):
        tile = read_tile(path)
        (out_dir / _glb_name(key)).write_bytes(tile_to_glb(tile))
        extents[key] = tile_extent(tile)
    if fmt == "3dtiles":
        tileset = write_tileset(manifest, extents, lambda key: _glb_name(key), geoid_offset_m)
        (out_dir / "tileset.json").write_text(json.dumps(tileset, indent=1))
    if viewer:
        centre = Georeference(manifest.epsg).lonlat(*centre_of(manifest))
        (out_dir / "index.html").write_text(viewer_page(manifest.name, centre[0]))


def _glb_name(key: tuple[int, int]) -> str:
    return f"{key[0]}_{key[1]}.glb"


def _export_voxels(args: argparse.Namespace) -> None:
    keys = [tuple(int(n) for n in text.split(",")) for text in args.only] if args.only else None
    config = VoxelConfig(fill_depth=args.fill_depth, base_y=args.base_y)
    report = export_voxels(args.tiles, args.out, args.voxel_format, keys, args.merge, config)
    width, height, length = report.size
    print(f"{len(report.files)} file(s), {report.tiles} tile(s): {width} x {height} x {length} blocks, "
          f"{report.solid_blocks:,} solid, layers {report.min_y}..{report.max_y}, {report.bytes_written / 1e6:.1f} MB")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m streetkit.export", description=__doc__)
    parser.add_argument("tiles", type=Path, help="a built tile directory (manifest.txt and *.tile)")
    parser.add_argument("out", type=Path, help="directory for the exported files")
    parser.add_argument("--format", choices=["gltf", "3dtiles", "voxels"], required=True)
    parser.add_argument("--viewer", action="store_true", help="also write index.html, a CesiumJS viewer (3dtiles only)")
    parser.add_argument("--geoid-offset-m", type=float, help="metres from the manifest's NAVD88 heights to ellipsoid heights "
                        "(default: GEOID18 at the centre, fetched by PROJ; 0 for heights that are already ellipsoidal)")
    voxels = parser.add_argument_group("voxels", "options for --format voxels, which writes one block per metre")
    voxels.add_argument("--voxel-format", choices=sorted(WRITERS), default="schem",
                        help="schem: Sponge schematic v3 for WorldEdit; npz: a numpy archive (default schem)")
    voxels.add_argument("--only", nargs="+", metavar="IX,IY", help="export only these tiles")
    voxels.add_argument("--merge", action="store_true", help="write one region file instead of one per tile")
    voxels.add_argument("--base-y", type=int, default=VoxelConfig.base_y, help="world height of the lowest ground block")
    voxels.add_argument("--fill-depth", type=int, default=VoxelConfig.fill_depth, help="ground layers kept under each surface")
    args = parser.parse_args(argv)
    if args.format == "voxels":
        return _export_voxels(args)
    if args.only or args.merge:
        parser.error("--only and --merge need --format voxels")
    if args.viewer and args.format != "3dtiles":
        parser.error("--viewer needs --format 3dtiles")
    export(args.tiles, args.out, args.format, args.viewer, args.geoid_offset_m)


if __name__ == "__main__":
    main()

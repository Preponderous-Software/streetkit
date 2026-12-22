"""Converts a folder of format v1 tiles into a format v2 pyramid: `python -m streetkit.tiles_v2 <v1 folder> <out folder>`.

Level 0 is the v1 tiles. Every level above is built from the four tiles under it (core/lod.py), so only one level and
the next are in memory at a time. Rebuilding from the same tiles gives the same files.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from .adapters.era_files import CHANGES_FILE, ERAS_FILE, read_eras, write_eras
from .adapters.streetkit_tiles_v2 import COMPRESSIONS, ROOT_MANIFEST, ContentStore, encode_tile, read_v1_tiles, world_text
from .core.lod import coarsen, height_range
from .core.tile_tree import SUBTREE_LEVELS, Entry, Subtrees, children_mask, root_manifest, top_level


@dataclass
class Report:
    levels: int = 0
    tiles: dict = field(default_factory=dict)    # level -> count
    bytes: dict = field(default_factory=dict)    # level -> bytes
    root_hash: str = ""

    @property
    def total_bytes(self) -> int:
        return sum(self.bytes.values())


def _write(store: ContentStore, tile, report: Report) -> Entry:
    name, stored = store.put_tile(encode_tile(tile))
    low, high = height_range(tile)
    report.tiles[tile.level] = report.tiles.get(tile.level, 0) + 1
    report.bytes[tile.level] = report.bytes.get(tile.level, 0) + stored
    return Entry(tile.level, tile.ix, tile.iy, name, stored, float(tile.error), low, high, tile.children)


def convert(v1: Path, out: Path, say=lambda text: None, subtree_levels: int = SUBTREE_LEVELS, compression: str = "none",
            root_name: str = ROOT_MANIFEST) -> Report:
    """Writes the pyramid of the v1 tile folder into `out`, its tiles stored as `compression` says, under the root manifest
    `root_name`."""
    start = time.time()
    manifest, level = read_v1_tiles(v1)
    store, report, entries = ContentStore(out, compression), Report(), []
    top = top_level(level)
    report.levels = top + 1
    for at in range(top + 1):
        entries += [_write(store, tile, report) for _, tile in sorted(level.items())]
        say(f"[{time.time() - start:5.0f} s] level {at}: {len(level)} tiles")
        if at == top:
            break
        keys = set(level)
        level = {(ix, iy): coarsen(level, at + 1, ix, iy) for ix, iy in sorted({(x >> 1, y >> 1) for x, y in keys})}
    top_entry = next(e for e in entries if e.level == top)
    subtrees = Subtrees(entries, report.levels, subtree_levels, store.put_manifest)
    top_subtree = subtrees.manifest(top_entry.level, top_entry.ix, top_entry.iy)
    store.write_root(root_manifest(manifest["name"], int(manifest["epsg"]), float(manifest["tile_size"]), float(manifest["datum"]),
                                   report.levels, subtree_levels, top_entry, top_subtree, compression, store.put_world(world_text(v1))), root_name)
    report.root_hash = top_entry.hash
    return report


def convert_eras(v1: Path, out: Path, say=lambda text: None, subtree_levels: int = SUBTREE_LEVELS, compression: str = "none") -> list:
    """The pyramids of every era of a v1 folder (an eras build, docs/ERAS.md) into one content store, so a tile that is the same in
    two eras is one file. Each era gets the root manifest manifest2-<era>.txt; the newest is also manifest2.txt, for a
    client that knows nothing of eras. Returns (era name, its Report)."""
    eras = read_eras(v1 / ERAS_FILE)
    reports = []
    for name, folder in eras:
        say(f"era {name}")
        reports.append((name, convert(v1 / folder, out, say, subtree_levels, compression, f"manifest2-{name}.txt")))
    write_eras(out / ERAS_FILE, [(name, f"manifest2-{name}.txt") for name, _ in eras])
    shutil.copy(out / f"manifest2-{eras[-1][0]}.txt", out / ROOT_MANIFEST)
    if (v1 / CHANGES_FILE).exists():
        shutil.copy(v1 / CHANGES_FILE, out / CHANGES_FILE)
    return reports


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Converts format v1 tiles into a format v2 pyramid.")
    parser.add_argument("v1", type=Path, help="folder with manifest.txt and the .tile files")
    parser.add_argument("out", type=Path, help="folder to write manifest2.txt, t/ and m/ into")
    parser.add_argument("--subtree-levels", type=int, default=SUBTREE_LEVELS, help="levels of the quadtree in each subtree manifest")
    parser.add_argument("--compression", choices=COMPRESSIONS, default="none", help="zstd needs the streetkit[zstd] extra")
    args = parser.parse_args(argv)
    say = lambda text: print(text, flush=True)
    if (args.v1 / ERAS_FILE).exists():
        for name, report in convert_eras(args.v1, args.out, say, args.subtree_levels, args.compression):
            print(f"era {name}: {report.levels} levels, {report.total_bytes} bytes")
        return 0
    report = convert(args.v1, args.out, say, args.subtree_levels, args.compression)
    for level in sorted(report.tiles):
        print(f"level {level}: {report.tiles[level]:6d} tiles {report.bytes[level]:12d} bytes")
    print(f"{report.levels} levels, {report.total_bytes} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())

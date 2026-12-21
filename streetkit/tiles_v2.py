"""Converts a folder of format v1 tiles into a format v2 pyramid: `python -m streetkit.tiles_v2 <v1 folder> <out folder>`.

Level 0 is the v1 tiles. Every level above is built from the four tiles under it (core/lod.py), so only one level and
the next are in memory at a time. Rebuilding from the same tiles gives the same files.
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from .adapters.streetkit_tiles_v2 import COMPRESSIONS, ContentStore, encode_tile, read_v1_tiles, world_text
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


def convert(v1: Path, out: Path, say=lambda text: None, subtree_levels: int = SUBTREE_LEVELS, compression: str = "none") -> Report:
    """Writes the pyramid of the v1 tile folder into `out`, its tiles stored as `compression` says."""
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
                                   report.levels, subtree_levels, top_entry, top_subtree, compression, store.put_world(world_text(v1))))
    report.root_hash = top_entry.hash
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Converts format v1 tiles into a format v2 pyramid.")
    parser.add_argument("v1", type=Path, help="folder with manifest.txt and the .tile files")
    parser.add_argument("out", type=Path, help="folder to write manifest2.txt, t/ and m/ into")
    parser.add_argument("--subtree-levels", type=int, default=SUBTREE_LEVELS, help="levels of the quadtree in each subtree manifest")
    parser.add_argument("--compression", choices=COMPRESSIONS, default="none", help="zstd needs the streetkit[zstd] extra")
    args = parser.parse_args(argv)
    report = convert(args.v1, args.out, lambda text: print(text, flush=True), args.subtree_levels, args.compression)
    for level in sorted(report.tiles):
        print(f"level {level}: {report.tiles[level]:6d} tiles {report.bytes[level]:12d} bytes")
    print(f"{report.levels} levels, {report.total_bytes} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())

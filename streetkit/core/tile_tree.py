"""The quadtree of a format v2 tile set as manifests (docs/TILES-v2.md): which tiles exist, grouped into subtrees of a
few levels each, and the root manifest over the top one. Pure: the hash of a text is a function passed in, so the
manifests of an unchanged tree are the same text with the same names."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

SUBTREE_LEVELS = 4


@dataclass(frozen=True)
class Entry:
    level: int
    ix: int
    iy: int
    hash: str
    bytes: int
    error: float
    min_height: float
    max_height: float
    children: int

    @property
    def key(self) -> tuple:
        return self.level, self.ix, self.iy


def top_level(keys) -> int:
    """The lowest level at which all the level 0 tiles fall in one tile."""
    level = 0
    while len({(ix >> level, iy >> level) for ix, iy in keys}) > 1:
        level += 1
    return level


def children_mask(level: int, ix: int, iy: int, below: set) -> int:
    """Bit q is set when the child in quadrant q (bit 0 east, bit 1 north) exists in `below`, a set of (ix, iy)."""
    return sum(1 << q for q in range(4) if (2 * ix + (q & 1), 2 * iy + (q >> 1)) in below)


def number(value: float) -> str:
    return f"{value:.9g}"


def _tile_line(e: Entry) -> str:
    return (f"tile {e.level} {e.ix} {e.iy} {e.hash} {e.bytes} {number(e.error)} {number(e.min_height)} "
            f"{number(e.max_height)} {e.children}")


class Subtrees:
    """Writes the subtree manifests of `entries` (every tile of the set) through `put(text) -> hash`."""

    def __init__(self, entries: list, levels: int, subtree_levels: int, put: Callable[[str], str]):
        self.by_key = {e.key: e for e in entries}
        self.levels, self.span, self.put = levels, subtree_levels, put

    def manifest(self, level: int, ix: int, iy: int) -> str:
        """Hash of the manifest of the subtree rooted at the tile, after those of the subtrees below it."""
        bottom = max(level - self.span + 1, 0)
        tiles, deeper = [], []
        level_tiles = [self.by_key[(level, ix, iy)]]
        for at in range(level, bottom - 1, -1):
            tiles += level_tiles
            below = []
            for e in level_tiles:
                for q in range(4):
                    if e.children >> q & 1:
                        below.append(self.by_key[(at - 1, 2 * e.ix + (q & 1), 2 * e.iy + (q >> 1))])
            if at == bottom:
                deeper = [(e.level, e.ix, e.iy) for e in below]
            level_tiles = below
        lines = ["streetkit-subtree 2", f"root {level} {ix} {iy}"]
        lines += [_tile_line(e) for e in sorted(tiles, key=lambda e: (e.level, e.iy, e.ix))]
        lines += [f"subtree {l} {x} {y} {self.manifest(l, x, y)}" for l, x, y in sorted(deeper, key=lambda k: (k[0], k[2], k[1]))]
        return self.put("\n".join(lines) + "\n")


def root_manifest(name: str, epsg: int, tile_size: float, datum: float, levels: int, subtree_levels: int,
                  top: Entry, top_subtree: str, compression: str, world: str) -> str:
    lines = ["streetkit-manifest 2", f"name {name}", f"epsg {epsg}", f"tile_size {number(tile_size)}", f"levels {levels}",
             f"datum {number(datum)}", f"subtree_levels {subtree_levels}", f"compression {compression}",
             f"root {top.level} {top.ix} {top.iy} {top.hash}", f"subtree {top.level} {top.ix} {top.iy} {top_subtree}", f"world {world}"]
    return "\n".join(lines) + "\n"

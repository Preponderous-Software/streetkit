"""The streetkit tile format: one binary file a grid square, an optional overview, and a text manifest. app/tile.cpp
reads the same layout.

A tile's coordinates are local to its north-west corner, so precision does not depend on where on the map the
tile is; the viewer adds the offset when it loads one. Heights are metres above the manifest's datum.

    tile     := header heights colors mesh* footprint* tree* [shapes]
    header   := "OTWTILE1" u32 version  i32 ix iy  f32 size cell  i32 samples meshes footprints trees
    heights  := (samples + 2)^2 f32, row by row from the north, with one extra sample all round for normals
    colors   := samples^2 sRGB bytes * 3, padded to 4 bytes
    mesh     := u32 kind  i32 vertices indices  xyz f32  normal i8[3]+pad  colour u8[3]+pad  index u16 or u32, padded
    footprint:= i32 points  x z f32
    tree     := x y z height crown r g b, f32     a conifer's crown is written negative
    shapes   := "TSHP" u32 bytes  u8 a tree, padded to 4     only where a tree is a palm or a broadleaf that is green all year

Indices are u16 when the mesh has fewer than 65536 vertices. Ponderosa wrote the same layout as "PDRTILE1", which
the reader also accepts.
"""

from __future__ import annotations

import hashlib
import os
import struct
from pathlib import Path

import numpy as np

from ..core.area import Area, tile_north_west
from ..core.trees import BALL, CONIFER, EVERGREEN, PALM
from ..core.tiles import KINDS, Overview, Tile, terrain_grids

MAGIC = b"OTWTILE1"
VERSION = 1
HEADER = struct.Struct("<8sIiiffiiii")
LATER_SHAPES = {PALM: 1, EVERGREEN: 2}   # what a tile calls them (TreeShape in include/streetkit/tile.h)
TREE = struct.Struct("<8f")
TREE_SHAPES = b"TSHP"
OVERVIEW_MAGIC = b"PDROVER1"     # the format's name from Ponderosa, where it began
OVERVIEW_HEADER = struct.Struct("<8sIiifdd")
OVERVIEW_FILE = "overview.bin"
MANIFEST_FILE = "manifest.txt"


def write_overview(path: Path, o: Overview) -> None:
    rows, cols = o.heights.shape
    pad = b"\0" * (-o.colours.size % 4)
    with open(path, "wb") as f:
        f.write(OVERVIEW_HEADER.pack(OVERVIEW_MAGIC, 1, cols, rows, o.cell, o.east, o.north))
        f.write(o.heights.tobytes())
        f.write(o.colours.tobytes() + pad)


def write_tile(path: Path, area: Area, tile: Tile, painted: list, dem, datum: float) -> None:
    samples, heights, colours = terrain_grids(area, tile, painted, dem, datum)
    size = area.tile_size
    tw, tn = tile_north_west(tile.ix, tile.iy, size)
    west, south, _, _ = area.bounds()
    meshes = [(k, m) for k, m in tile.meshes.items() if m.positions]
    pad = lambda n: b"\0" * (-n % 4)
    with open(path, "wb") as f:
        f.write(HEADER.pack(MAGIC, VERSION, tile.ix, tile.iy, size, area.cell, samples, len(meshes),
                            len(tile.footprints), len(tile.trees)))
        f.write(heights.tobytes())
        f.write(colours.tobytes() + pad(colours.size))
        for kind, m in meshes:
            pos = np.array(m.positions, np.float32)
            pos[:, 0] += float(west - tw)
            pos[:, 2] += float(tn - south)
            normal = np.zeros((len(pos), 4), np.int8)
            normal[:, :3] = np.round(np.array(m.normals) * 127).astype(np.int8)
            colour = np.zeros((len(pos), 4), np.uint8)
            colour[:, :3] = np.array(m.colors, np.uint8)
            index = np.array(m.indices, np.uint16 if len(pos) < 65536 else np.uint32)
            f.write(struct.pack("<Iii", KINDS[kind], len(pos), len(index)))
            f.write(pos.tobytes() + normal.tobytes() + colour.tobytes() + index.tobytes() + pad(index.nbytes))
        for ring in tile.footprints:
            f.write(struct.pack("<i", len(ring)))
            f.write(np.column_stack((ring[:, 0] - tw, tn - ring[:, 1])).astype(np.float32).tobytes())
        shapes = bytearray()
        for east, north, height, rgb, *shape in tile.trees:
            y = float(dem.height(east, north)) - datum
            radius = shape[0] if shape else height * 0.32
            kind = int(shape[1]) if len(shape) > 1 else BALL
            if kind == CONIFER:
                radius = -radius   # the sign is the shape (include/streetkit/tile.h)
            shapes.append(LATER_SHAPES.get(kind, 0))
            f.write(TREE.pack(east - tw, y, tn - north, height, radius, *[(c / 255) ** 2.2 for c in rgb]))
        f.write(shapes_block(shapes))


def shapes_block(shapes: bytes) -> bytes:
    """The block that says which trees have a shape the crown's sign cannot, or nothing when none has: an older reader stops
    at the last tree, and a tile without such trees is what it always was."""
    if not any(shapes):
        return b""
    body = bytes(shapes) + b"\0" * (-len(shapes) % 4)
    return TREE_SHAPES + struct.pack("<I", len(body)) + body


def read_shapes(data: bytes, at: int, trees: int) -> np.ndarray:
    """The shape of each tree from the block at `at`, zeros where the tile has none."""
    if data[at:at + 4] != TREE_SHAPES:
        return np.zeros(trees, np.uint8)
    return np.frombuffer(data, np.uint8, trees, at + 8)


def write_manifest(path: Path, area: Area, datum: float, sizes: dict, streets: list = (), overview: str = "") -> None:
    e, n = area.centre_utm()
    lines = ["streetkit-manifest 1", f"name {area.name}", f"epsg {area.epsg}", f"tile_size {area.tile_size:g}", f"cell {area.cell:g}",
             f"datum {datum:g}", f"latitude {area.centre_lat}", f"start {e:.1f} {n:.1f}", f"tiles {len(sizes)}"]
    if overview:
        lines.insert(-1, f"overview {overview}")
    lines += [f"tile {ix} {iy} {size} {digest}" for (ix, iy), (size, digest) in sorted(sizes.items())]
    lines += streets
    path.write_text("\n".join(lines) + "\n")


def read_manifest(path: Path) -> dict:
    out, tiles = {}, {}
    for line in Path(path).read_text().splitlines():
        word, _, rest = line.partition(" ")
        if word == "tile":
            ix, iy, size, digest = rest.split()
            tiles[(int(ix), int(iy))] = (int(size), digest)
        elif word not in ("streetkit-manifest", "old-town-walk-manifest", "ponderosa-manifest", "tiles"):
            out[word] = rest
    out["tiles"] = tiles
    return out


def tile_name(ix: int, iy: int) -> str:
    return f"{ix}_{iy}.tile"


class StreetkitTiles:
    """A TileSink writing the streetkit format into one folder."""

    def __init__(self, out: Path):
        self.out = out
        out.mkdir(parents=True, exist_ok=True)

    def write_tile(self, area: Area, tile: Tile, painted: list, dem, datum: float, resume: bool) -> tuple:
        """One tile, under its name only once it is whole, so a tile file that exists is a finished tile."""
        key = (tile.ix, tile.iy)
        path = self.out / tile_name(*key)
        if not (resume and path.exists()):
            part = path.with_suffix(f".part{os.getpid()}")
            write_tile(part, area, tile, painted, dem, datum)
            part.replace(path)
        return key, path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest()[:16]

    def write_overview(self, overview: Overview) -> tuple[str, int]:
        write_overview(self.out / OVERVIEW_FILE, overview)
        return OVERVIEW_FILE, (self.out / OVERVIEW_FILE).stat().st_size

    def write_manifest(self, area: Area, datum: float, sizes: dict, streets: list, overview: str) -> None:
        write_manifest(self.out / MANIFEST_FILE, area, datum, sizes, streets, overview)

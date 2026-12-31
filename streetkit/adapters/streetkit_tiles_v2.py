"""Tile format v2 on disk (docs/TILES-v2.md): reads format v1 tiles, writes v2 tiles and manifests under their hashes.

    tile   := header heights colors mesh* footprint* tree* extension*
    header := "SKTILE02" u32 version  i32 level ix iy  f32 size cell geometric_error  i32 samples meshes footprints trees extensions

The body is format v1's (adapters/streetkit_tiles.py) with the level's own skirt as one more mesh. With `compression
zstd` each tile file, and the world file, is stored as one zstd frame; hashes and sizes are of the stored bytes.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import struct
from pathlib import Path

import numpy as np

from ..core.area import Area
from ..core.lod import BUILDINGS, KINDS, PATHS, ROADS, SKIRT, MeshData, TileContent, skirt
from ..core.tiles import Overview, Tile
from .streetkit_tiles import (HEADER as V1_HEADER, MAGIC as V1_MAGIC, TREE, StreetkitTiles, read_manifest, read_shapes,
                              shapes_block, tile_name)

MAGIC = b"SKTILE02"
VERSION = 2
HEADER = struct.Struct("<8sIiiifffiiiii")
V1_MAGICS = (V1_MAGIC, b"PDRTILE1")
ROOT_MANIFEST = "manifest2.txt"
HASH_DIGITS = 32
STAGING = ".v1-staging"
COMPRESSIONS = ("none", "zstd")
ZSTD_LEVEL = 12   # about as small as level 19 on tiles, several times faster to write
WORLD_WORDS = ("latitude", "start", "street", "road", "sign", "place")   # the v1 manifest lines that are not about tiles
WORLD_HEADER = "streetkit-world 1"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:HASH_DIGITS]


def compress(data: bytes, compression: str) -> bytes:
    """The bytes as stored under `compression`. The same input always gives the same output."""
    if compression == "none":
        return data
    try:
        import zstandard
    except ImportError as e:
        raise SystemExit("compression zstd needs the zstandard package: pip install 'streetkit[zstd]'") from e
    return zstandard.ZstdCompressor(level=ZSTD_LEVEL, write_content_size=True).compress(data)


def world_text(v1: Path) -> str:
    """The streets, places and start position of a format v1 folder, as the world file of a v2 set."""
    lines = (Path(v1) / "manifest.txt").read_text().splitlines()
    return "\n".join([WORLD_HEADER] + [line for line in lines if line.partition(" ")[0] in WORLD_WORDS]) + "\n"


def _padded(n: int) -> int:
    return n + (-n % 4)


def read_v1_tile(data: bytes) -> TileContent:
    """A level 0 tile from the bytes of a format v1 tile."""
    magic, version, ix, iy, size, cell, samples, meshes, footprints, trees = V1_HEADER.unpack_from(data)
    if magic not in V1_MAGICS or version != 1:
        raise ValueError("not a format v1 tile")
    at = V1_HEADER.size
    side = samples + 2
    heights = np.frombuffer(data, np.float32, side * side, at).reshape(side, side)
    at += heights.nbytes
    colours = np.frombuffer(data, np.uint8, samples * samples * 3, at).reshape(samples, samples, 3)
    at += _padded(colours.size)
    parts = {}
    for _ in range(meshes):
        kind, vertices, indices = struct.unpack_from("<Iii", data, at)
        at += 12
        positions = np.frombuffer(data, np.float32, vertices * 3, at).reshape(-1, 3)
        at += positions.nbytes
        normals = np.frombuffer(data, np.int8, vertices * 4, at).reshape(-1, 4)[:, :3]
        at += vertices * 4
        rgb = np.frombuffer(data, np.uint8, vertices * 4, at).reshape(-1, 4)[:, :3]
        at += vertices * 4
        wide = np.uint16 if vertices < 65536 else np.uint32
        index = np.frombuffer(data, wide, indices, at).astype(np.uint32)
        at += _padded(indices * np.dtype(wide).itemsize)
        parts[kind] = MeshData(positions, normals, rgb, index)
    rings = []
    for _ in range(footprints):
        (points,) = struct.unpack_from("<i", data, at)
        at += 4
        rings.append(np.frombuffer(data, np.float32, points * 2, at).reshape(-1, 2))
        at += points * 8
    tree = np.frombuffer(data, np.float32, trees * 8, at).reshape(-1, 8)
    return TileContent(0, ix, iy, size, cell, samples, heights, colours, parts, rings, tree, read_shapes(data, at + tree.nbytes, trees))


def read_v1_tiles(folder: Path) -> tuple:
    """(manifest fields, {(ix, iy): level 0 TileContent}) of a format v1 tile folder."""
    manifest = read_manifest(folder / "manifest.txt")
    tiles = {key: read_v1_tile((folder / tile_name(*key)).read_bytes()) for key in sorted(manifest["tiles"])}
    return manifest, tiles


def _mesh_bytes(kind: int, m: MeshData) -> bytes:
    normal = np.zeros((len(m), 4), np.int8)
    normal[:, :3] = m.normals
    colour = np.zeros((len(m), 4), np.uint8)
    colour[:, :3] = m.colours
    index = m.indices.astype(np.uint16 if len(m) < 65536 else np.uint32)
    pad = b"\0" * (-index.nbytes % 4)
    return (struct.pack("<Iii", kind, len(m), len(index)) + m.positions.astype(np.float32).tobytes() + normal.tobytes()
            + colour.tobytes() + index.tobytes() + pad)


def encode_tile(t: TileContent) -> bytes:
    """The tile's bytes, its skirt included. The same content always gives the same bytes."""
    shapes = shapes_block(b"" if t.tree_shapes is None else t.tree_shapes.tobytes())
    meshes = [(k, t.meshes[k]) for k in (BUILDINGS, ROADS, PATHS) if k in t.meshes and len(t.meshes[k])] + [(SKIRT, skirt(t))]
    colours = t.colours.astype(np.uint8)
    out = [HEADER.pack(MAGIC, VERSION, t.level, t.ix, t.iy, t.size, t.cell, t.error, t.samples, len(meshes),
                       len(t.footprints), len(t.trees), 1 if shapes else 0),
           t.heights.astype(np.float32).tobytes(), colours.tobytes(), b"\0" * (-colours.size % 4)]
    out += [_mesh_bytes(k, m) for k, m in meshes]
    out += [struct.pack("<i", len(r)) + r.astype(np.float32).tobytes() for r in t.footprints]
    out.append(t.trees.astype(np.float32).tobytes() + shapes)
    return b"".join(out)


class ContentStore:
    """Files named by the hash of their stored bytes: t/<2 hex>/<hash>.tile, m/<2 hex>/<hash>.manifest and
    w/<2 hex>/<hash>.world under a folder. Tiles and the world file are compressed as `compression` says."""

    def __init__(self, out: Path, compression: str = "none"):
        self.out = out
        self.compression = compression

    def _put(self, folder: str, extension: str, data: bytes) -> tuple:
        name = digest(data)
        path = self.out / folder / name[:2] / (name + extension)
        if not path.exists():   # the same name is the same bytes
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_suffix(f".part{os.getpid()}")
            part.write_bytes(data)
            part.replace(path)
        return name, len(data)

    def put_tile(self, data: bytes) -> tuple:
        """(name, stored size) of the tile."""
        return self._put("t", ".tile", compress(data, self.compression))

    def put_world(self, text: str) -> str:
        return self._put("w", ".world", compress(text.encode(), self.compression))[0]

    def put_manifest(self, text: str) -> str:
        return self._put("m", ".manifest", text.encode())[0]

    def write_root(self, text: str, name: str = ROOT_MANIFEST) -> None:
        (self.out / name).write_text(text)


class StreetkitTilesV2:
    """A TileSink writing format v2: the build's tiles go to a staging folder as format v1, and the manifest step turns
    them into the pyramid and removes the staging."""

    def __init__(self, out: Path, compression: str = "none"):
        self.out = out
        self.compression = compression
        self.staging = out / STAGING
        self.v1 = StreetkitTiles(self.staging)

    def write_tile(self, area: Area, tile: Tile, painted: list, dem, datum: float, resume: bool) -> tuple:
        return self.v1.write_tile(area, tile, painted, dem, datum, resume)

    def write_overview(self, overview: Overview) -> tuple:
        return "", 0   # the top level of the pyramid replaces the overview

    def write_manifest(self, area: Area, datum: float, sizes: dict, streets: list, overview: str) -> None:
        from ..tiles_v2 import convert
        self.v1.write_manifest(area, datum, sizes, streets, "")
        convert(self.staging, self.out, compression=self.compression)
        shutil.rmtree(self.staging)

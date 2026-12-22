"""Reads a streetkit tile file; mirrors parseTile in src/tile.cpp, with the layout documented in streetkit/tiles.py."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..adapters.streetkit_tiles import HEADER, read_manifest, tile_name

MAGICS = (b"OTWTILE1", b"PDRTILE1")
KIND_NAMES = {0: "buildings", 1: "roads", 2: "paths"}
MAX_SAMPLES = 2049


@dataclass
class TileMeshData:
    kind: str
    positions: np.ndarray   # (n, 3) float32, tile-local: x east, y up, z south
    normals: np.ndarray     # (n, 3) float32, unit
    colours: np.ndarray     # (n, 3) uint8 sRGB
    indices: np.ndarray     # (m,) uint32


@dataclass
class TileData:
    ix: int
    iy: int
    size: float
    cell: float
    samples: int
    heights: np.ndarray     # (samples + 2, samples + 2) float32, rows from the north, one border sample all round
    colours: np.ndarray     # (samples, samples, 3) uint8 sRGB
    meshes: list[TileMeshData]
    footprints: list[np.ndarray]   # each (points, 2) float32 x, z
    trees: np.ndarray       # (n, 8) float32: x y z height crown r g b, colours linear


@dataclass
class Manifest:
    name: str
    epsg: int
    tile_size: float
    cell: float
    datum: float
    keys: list[tuple[int, int]]


class _Cursor:
    def __init__(self, data: bytes):
        self.data, self.at = data, 0

    def take(self, dtype, count: int) -> np.ndarray:
        dtype = np.dtype(dtype)
        end = self.at + dtype.itemsize * count
        if end > len(self.data):
            raise ValueError("truncated tile")
        out = np.frombuffer(self.data, dtype, count, self.at)
        self.at = end
        return out

    def unpack(self, layout: struct.Struct) -> tuple:
        if self.at + layout.size > len(self.data):
            raise ValueError("truncated tile")
        out = layout.unpack_from(self.data, self.at)
        self.at += layout.size
        return out

    def pad(self, byte_count: int) -> None:
        self.at += -byte_count % 4


def read_tile(path: Path) -> TileData:
    cursor = _Cursor(Path(path).read_bytes())
    magic, version, ix, iy, size, cell, samples, mesh_count, footprint_count, tree_count = cursor.unpack(HEADER)
    if magic not in MAGICS:
        raise ValueError(f"{path}: not a tile")
    if version != 1:
        raise ValueError(f"{path}: unsupported version {version}")
    if not 2 <= samples <= MAX_SAMPLES:
        raise ValueError(f"{path}: bad header")
    ring = samples + 2
    heights = cursor.take("<f4", ring * ring).reshape(ring, ring)
    colours = cursor.take(np.uint8, samples * samples * 3).reshape(samples, samples, 3)
    cursor.pad(samples * samples * 3)
    meshes = [_read_mesh(cursor) for _ in range(mesh_count)]
    footprints = []
    for _ in range(footprint_count):
        (points,) = cursor.unpack(struct.Struct("<i"))
        footprints.append(cursor.take("<f4", points * 2).reshape(points, 2))
    trees = cursor.take("<f4", tree_count * 8).reshape(tree_count, 8).copy()
    trees[:, 4] = np.abs(trees[:, 4])   # a conifer's crown is stored negative; the exporters draw one shape
    return TileData(ix, iy, size, cell, samples, heights, colours, meshes, footprints, trees)


def _read_mesh(cursor: _Cursor) -> TileMeshData:
    kind, vertices, index_count = cursor.unpack(struct.Struct("<Iii"))
    if vertices <= 0 or index_count <= 0:
        raise ValueError("bad mesh header")
    positions = cursor.take("<f4", vertices * 3).reshape(vertices, 3)
    normals = cursor.take(np.int8, vertices * 4).reshape(vertices, 4)[:, :3] / 127.0
    colours = cursor.take(np.uint8, vertices * 4).reshape(vertices, 4)[:, :3]
    index_type = np.uint16 if vertices < 65536 else np.uint32
    raw = cursor.take(index_type, index_count)
    cursor.pad(raw.nbytes)
    indices = raw.astype(np.uint32)
    if indices.max() >= vertices:
        raise ValueError("mesh index out of range")
    return TileMeshData(KIND_NAMES.get(kind, f"kind{kind}"), positions, normals.astype(np.float32), colours, indices)


def read_tile_set(directory: Path) -> tuple[Manifest, list[Path]]:
    fields = read_manifest(Path(directory) / "manifest.txt")
    keys = sorted(fields["tiles"])
    manifest = Manifest(fields.get("name", "streetkit"), int(fields.get("epsg", 32613)), float(fields["tile_size"]),
                        float(fields["cell"]), float(fields["datum"]), keys)
    return manifest, [Path(directory) / tile_name(*key) for key in keys]

"""Roof points on disk: a small header, then the points as centimetres from the file's origin, compressed.

    8 bytes   b"SKROOFP1"
    2 x f64   origin east, north (metres)
    u32       point count
    zlib      east (i32 cm), north (i32 cm), height (u16 cm), each a run of `count` values

Writing the same points gives the same bytes, so the file can be pinned by hash in SOURCES.json."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import numpy as np

from ..core.roof_points import RoofPoints

MAGIC = b"SKROOFP1"
HEADER = struct.Struct("<8sddI")
CM = 100.0


def write(path: Path, points: RoofPoints) -> None:
    origin = (float(np.floor(points.east.min())), float(np.floor(points.north.min()))) if len(points) else (0.0, 0.0)
    east = np.round((points.east - origin[0]) * CM).astype("<i4")
    north = np.round((points.north - origin[1]) * CM).astype("<i4")
    height = np.clip(np.round(points.height * CM), 0, 65535).astype("<u2")
    body = zlib.compress(east.tobytes() + north.tobytes() + height.tobytes(), 9)
    path.write_bytes(HEADER.pack(MAGIC, *origin, len(points)) + body)


def read(path: Path) -> RoofPoints:
    raw = path.read_bytes()
    magic, east0, north0, count = HEADER.unpack_from(raw)
    if magic != MAGIC:
        raise ValueError(f"{path} is not a roof points file")
    body = zlib.decompress(raw[HEADER.size:])
    east = np.frombuffer(body, "<i4", count)
    north = np.frombuffer(body, "<i4", count, offset=4 * count)
    height = np.frombuffer(body, "<u2", count, offset=8 * count)
    return RoofPoints.of(east0 + east / CM, north0 + north / CM, height / CM)

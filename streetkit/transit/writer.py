"""Writes the transit file that include/streetkit/transit.h reads, next to the tiles.

Positions are metres east and north of the file's origin, which is the south-west corner of the area in the tile
grid's UTM zone, so a vehicle and a tile share one frame. Heights are left to the client, which has the ground.
Everything is little-endian.

    file     := header route* shape* service* trip* [stop_names]
    header   := "SKTRANS1" u32 version  f64 origin_east origin_north  u32 routes shapes services trips
    route    := u16 name_length, name bytes (UTF-8), u8 r g b
    shape    := u32 points, (f32 east north) * points
    service  := u8 weekday_mask (bit 0 is Monday), u32 start end (yyyymmdd, inclusive), u32 added, u32 removed,
                u32 date * added, u32 date * removed
    trip     := u32 route shape service stops, stop * stops
    stop     := i32 arrive depart (seconds after the service day began; may pass 86400), f32 metres_along_shape

    stop_names := u32 names, (u16 length, name bytes (UTF-8)) * names, then for each trip in order, u32 name * stops
                  (an index into the names, or 0xFFFFFFFF when the stop's name is not known)

Version 2 added stop_names after the trips. A reader of version 1 stops reading after the trips and never sees them, so
it reads a version 2 file; a version 2 reader takes a file that ends after the trips as one with no names.

A trip that runs past midnight keeps its service day: its times go beyond 86400 and the reader looks back a day.
"""

from __future__ import annotations

import struct
from pathlib import Path

from .build import TransitData

MAGIC = b"SKTRANS1"
VERSION = 2
NO_NAME = 0xFFFFFFFF
HEADER = struct.Struct("<8sIddIIII")


def write_transit(data: TransitData, path: Path) -> None:
    out = bytearray(HEADER.pack(MAGIC, VERSION, *data.origin, len(data.routes), len(data.shapes), len(data.services),
                                len(data.trips)))
    for name, colour in data.routes:
        raw = name.encode("utf-8")
        out += struct.pack(f"<H{len(raw)}s3B", len(raw), raw, *colour)
    for line in data.shapes:
        out += struct.pack("<I", len(line)) + line.astype("<f4").tobytes()
    for s in data.services:
        out += struct.pack("<B3xIIII", s.mask, s.start, s.end, len(s.added), len(s.removed))
        out += struct.pack(f"<{len(s.added) + len(s.removed)}I", *s.added, *s.removed)
    for t in data.trips:
        out += struct.pack("<4I", t.route, t.shape, t.service, len(t.stops))
        for arrive, depart, metres in t.stops:
            out += struct.pack("<iif", arrive, depart, metres)
    out += struct.pack("<I", len(data.stop_names))
    for name in data.stop_names:
        raw = name.encode("utf-8")
        out += struct.pack(f"<H{len(raw)}s", len(raw), raw)
    for t in data.trips:
        names = t.names or [NO_NAME] * len(t.stops)
        out += struct.pack(f"<{len(names)}I", *names)
    Path(path).write_bytes(bytes(out))


def read_summary(path: Path) -> dict:
    magic, version, e, n, routes, shapes, services, trips = HEADER.unpack_from(Path(path).read_bytes())
    if magic != MAGIC:
        raise ValueError(f"{path} is not a transit file")
    return {"version": version, "origin": (e, n), "routes": routes, "shapes": shapes, "services": services, "trips": trips}

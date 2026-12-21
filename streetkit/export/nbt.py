"""A small writer for Minecraft's NBT: compounds of numbers, strings and arrays are all the schematic needs."""

from __future__ import annotations

import struct

import numpy as np


class Short(int):
    pass


class Int(int):
    pass


class ByteArray(bytes):
    pass


class IntArray(tuple):
    pass


_COMPOUND, _SHORT, _INT, _BYTE_ARRAY, _STRING, _INT_ARRAY = 10, 2, 3, 7, 8, 11


def encode_root(name: str, compound: dict) -> bytes:
    return bytes([_COMPOUND]) + _string(name) + _compound_body(compound)


def _string(text: str) -> bytes:
    raw = text.encode("utf-8")
    return struct.pack(">H", len(raw)) + raw


def _compound_body(fields: dict) -> bytes:
    out = bytearray()
    for name, value in fields.items():
        tag, body = _tag(value)
        out += bytes([tag]) + _string(name) + body
    return bytes(out) + b"\x00"


def _tag(value) -> tuple[int, bytes]:
    if isinstance(value, dict):
        return _COMPOUND, _compound_body(value)
    if isinstance(value, Short):
        return _SHORT, struct.pack(">h", value)
    if isinstance(value, Int):
        return _INT, struct.pack(">i", value)
    if isinstance(value, ByteArray):
        return _BYTE_ARRAY, struct.pack(">i", len(value)) + bytes(value)
    if isinstance(value, IntArray):
        return _INT_ARRAY, struct.pack(">i", len(value)) + np.asarray(value, ">i4").tobytes()
    if isinstance(value, str):
        return _STRING, _string(value)
    raise TypeError(f"no NBT tag for {type(value).__name__}; wrap numbers in Short or Int")

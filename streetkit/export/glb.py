"""A minimal glTF 2.0 binary writer: triangle meshes with normals and vertex colours, one node per mesh."""

from __future__ import annotations

import json
import struct

import numpy as np

ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER = 34962, 34963
FLOAT, UNSIGNED_SHORT, UNSIGNED_INT = 5126, 5123, 5125


class GlbBuilder:
    """Collects meshes, then `build()` returns the .glb bytes."""

    def __init__(self, generator: str = "streetkit"):
        self.generator = generator
        self.blob = bytearray()
        self.views: list[dict] = []
        self.accessors: list[dict] = []
        self.meshes: list[dict] = []
        self.nodes: list[dict] = []

    def add_mesh(self, name: str, positions: np.ndarray, normals: np.ndarray, colours: np.ndarray,
                 indices: np.ndarray, extras: dict | None = None) -> None:
        """Adds one node. Colours are linear RGB floats in 0..1; positions are metres, y up."""
        positions = np.ascontiguousarray(positions, np.float32)
        attributes = {
            "POSITION": self._accessor(positions, FLOAT, "VEC3", ARRAY_BUFFER, bounds=True),
            "NORMAL": self._accessor(np.ascontiguousarray(normals, np.float32), FLOAT, "VEC3", ARRAY_BUFFER),
            "COLOR_0": self._accessor(_normalised_u16(colours), UNSIGNED_SHORT, "VEC4", ARRAY_BUFFER, normalized=True),
        }
        wide = len(positions) >= 65536
        index_array = np.ascontiguousarray(indices, np.uint32 if wide else np.uint16)
        primitive = {"attributes": attributes, "material": 0, "mode": 4,
                     "indices": self._accessor(index_array, UNSIGNED_INT if wide else UNSIGNED_SHORT, "SCALAR",
                                               ELEMENT_ARRAY_BUFFER)}
        node = {"name": name, "mesh": len(self.meshes)}
        if extras:
            node["extras"] = extras
        self.meshes.append({"name": name, "primitives": [primitive]})
        self.nodes.append(node)

    def _accessor(self, array: np.ndarray, component: int, kind: str, target: int, bounds: bool = False,
                  normalized: bool = False) -> int:
        while len(self.blob) % 4:
            self.blob.append(0)
        self.views.append({"buffer": 0, "byteOffset": len(self.blob), "byteLength": array.nbytes, "target": target})
        self.blob += array.tobytes()
        accessor = {"bufferView": len(self.views) - 1, "componentType": component, "count": len(array), "type": kind}
        if normalized:
            accessor["normalized"] = True
        if bounds:
            accessor["min"] = array.min(axis=0).tolist()
            accessor["max"] = array.max(axis=0).tolist()
        self.accessors.append(accessor)
        return len(self.accessors) - 1

    def build(self) -> bytes:
        document = {
            "asset": {"version": "2.0", "generator": self.generator},
            "scene": 0,
            "scenes": [{"nodes": list(range(len(self.nodes)))}],
            "nodes": self.nodes,
            "meshes": self.meshes,
            "materials": [{"name": "vertex colour", "pbrMetallicRoughness": {"metallicFactor": 0.0, "roughnessFactor": 1.0}}],
            "accessors": self.accessors,
            "bufferViews": self.views,
            "buffers": [{"byteLength": len(self.blob) + -len(self.blob) % 4}],
        }
        text = json.dumps(document, separators=(",", ":")).encode()
        text += b" " * (-len(text) % 4)
        blob = bytes(self.blob) + b"\0" * (-len(self.blob) % 4)
        total = 12 + 8 + len(text) + 8 + len(blob)
        return (struct.pack("<4sII", b"glTF", 2, total) + struct.pack("<I4s", len(text), b"JSON") + text
                + struct.pack("<I4s", len(blob), b"BIN\0") + blob)


def _normalised_u16(colours: np.ndarray) -> np.ndarray:
    """RGB floats as opaque RGBA u16; three u16 would be 6 bytes per vertex, which glTF does not allow."""
    rgba = np.ones((len(colours), 4), np.float32)
    rgba[:, :3] = np.clip(colours, 0.0, 1.0)
    return np.ascontiguousarray(np.round(rgba * 65535), np.uint16)

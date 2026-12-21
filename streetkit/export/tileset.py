"""Writes the OGC 3D Tiles 1.1 tileset.json over a set of tile .glb files.

3D Tiles reads glTF as Y-up and turns it Z-up (x, y, z) -> (x, -z, y), so a tile's x east, y up, z south becomes east,
north, up, which is what Georeference.tile_transform expects."""

from __future__ import annotations

import math

from .georef import Georeference
from .tile_reader import Manifest, TileData

LEAF_ERROR = 0.0
VERTICAL_MARGIN = 1.0   # metres kept above and below a tile's extremes, so a flat tile still has volume


def tile_extent(tile: TileData) -> tuple[float, float]:
    """Lowest and highest local y of a tile's terrain, meshes and trees."""
    lows = [tile.heights.min()] + [m.positions[:, 1].min() for m in tile.meshes]
    highs = [tile.heights.max()] + [m.positions[:, 1].max() for m in tile.meshes]
    if len(tile.trees):
        lows.append(tile.trees[:, 1].min())
        highs.append((tile.trees[:, 1] + tile.trees[:, 3]).max())
    return float(min(lows)) - VERTICAL_MARGIN, float(max(highs)) + VERTICAL_MARGIN


def write_tileset(manifest: Manifest, extents: dict[tuple[int, int], tuple[float, float]], uri_of) -> dict:
    """The tileset as a dict. `extents` maps a tile key to its (low, high) local y; `uri_of(key)` names its glb."""
    geo = Georeference(manifest.epsg)
    size, datum = manifest.tile_size, manifest.datum
    children = [_tile(geo, key, size, datum, extents[key], uri_of(key)) for key in manifest.keys]
    low = min(lo for lo, _ in extents.values())
    high = max(hi for _, hi in extents.values())
    root_error = size * len(manifest.keys) ** 0.5 * math.sqrt(2)
    return {
        "asset": {"version": "1.1", "tilesetVersion": "1", "generator": "streetkit"},
        "geometricError": root_error,
        "root": {"boundingVolume": {"region": _region(geo, manifest, low, high)}, "geometricError": root_error,
                 "refine": "ADD", "children": children},
    }


def _tile(geo: Georeference, key, size: float, datum: float, extent: tuple[float, float], uri: str) -> dict:
    low, high = extent
    north_west = (key[0] * size, (key[1] + 1) * size)
    half_height = (high - low) / 2
    return {
        "boundingVolume": {"box": [size / 2, -size / 2, (low + high) / 2, size / 2, 0, 0, 0, size / 2, 0, 0, 0, half_height]},
        "geometricError": LEAF_ERROR,
        "transform": geo.tile_transform(*north_west, datum),
        "content": {"uri": uri},
    }


def _region(geo: Georeference, manifest: Manifest, low: float, high: float) -> list[float]:
    size = manifest.tile_size
    corners = [(ix * size + dx, (iy + 1) * size - dy) for ix, iy in manifest.keys for dx in (0, size) for dy in (0, size)]
    lonlats = [geo.lonlat(*corner) for corner in corners]
    lons, lats = zip(*lonlats)
    rad = math.radians
    return [rad(min(lons)), rad(min(lats)), rad(max(lons)), rad(max(lats)), manifest.datum + low, manifest.datum + high]

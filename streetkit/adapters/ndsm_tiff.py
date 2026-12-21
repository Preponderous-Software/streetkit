"""The nDSM grid files: the height grid of core/lidar.py as a two-page GeoTIFF, one-metre cells, in the area's CRS.
Any lidar source writes this, and the build reads it offline."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..core.lidar import CELL, Chunk, Lidar


def write(path: Path, bounds, height: np.ndarray, leafy: np.ndarray) -> None:
    import tifffile

    w, _, _, n = bounds
    geo = {"extratags": [(33550, "d", 3, (CELL, CELL, 0.0)), (33922, "d", 6, (0.0, 0.0, 0.0, w, n, 0.0))]}
    with tifffile.TiffWriter(path) as tif:
        tif.write(np.round(np.clip(np.nan_to_num(height), 0, 655) * 100).astype(np.uint16), compression="zlib", predictor=True, **geo)
        tif.write(np.round(np.clip(leafy, 0, 1) * 100).astype(np.uint8), compression="zlib", predictor=True, **geo)


def read_chunk(path: Path) -> Chunk:
    import tifffile

    with tifffile.TiffFile(path) as tif:
        height = tif.pages[0].asarray().astype(np.float32) / 100
        leafy = tif.pages[1].asarray().astype(np.float32) / 100
        scale, tie = tif.pages[0].tags["ModelPixelScaleTag"].value, tif.pages[0].tags["ModelTiepointTag"].value
    return Chunk(height, leafy, float(scale[0]), float(tie[3]), float(tie[4]))


def read_lidar(*paths: Path) -> Lidar:
    return Lidar(*(read_chunk(p) for p in paths))

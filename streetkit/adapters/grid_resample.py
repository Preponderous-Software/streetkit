"""Moves a north-up elevation raster in any CRS onto the area's grid and writes it as the GeoTIFF `Dem` reads."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..core.area import Area

BORDER_CELLS = 2   # the same border the USGS export has, so every source's file covers the same ground


def target_grid(area: Area) -> tuple[float, float, int]:
    """(west, north, pixels a side) of the area's DEM file, one pixel to a cell."""
    w, s, e, n = area.bounds()
    border = BORDER_CELLS * area.cell
    return w - border, n + border, int(round((e - w + 2 * border) / area.cell))


def resample(area: Area, values: np.ndarray, source_epsg: int, west: float, north: float,
             dx: float, dy: float) -> np.ndarray:
    """The raster `values` (rows run south from `north`, pixels `dx` by `dy` in `source_epsg`) bilinearly sampled at
    each cell centre of the area's grid. Cells the raster does not cover, or holds no data for, are NaN."""
    from pyproj import Transformer

    w, n, px = target_grid(area)
    centres = (np.arange(px) + 0.5) * area.cell
    east, nort = np.meshgrid(w + centres, n - centres)
    x, y = Transformer.from_crs(area.epsg, source_epsg, always_xy=True).transform(east, nort)
    col, row = (x - west) / dx - 0.5, (north - y) / dy - 0.5
    rows, cols = values.shape
    outside = (col < 0) | (row < 0) | (col > cols - 1) | (row > rows - 1)
    c, r = np.clip(np.floor(col).astype(int), 0, cols - 2), np.clip(np.floor(row).astype(int), 0, rows - 2)
    fc, fr = np.clip(col - c, 0, 1), np.clip(row - r, 0, 1)
    top = values[r, c] * (1 - fc) + values[r, c + 1] * fc
    bottom = values[r + 1, c] * (1 - fc) + values[r + 1, c + 1] * fc
    out = (top * (1 - fr) + bottom * fr).astype(np.float32)
    out[outside] = np.nan
    return out


def write_dem(path: Path, area: Area, heights: np.ndarray) -> None:
    import tifffile

    w, n, _ = target_grid(area)
    geo = {"extratags": [(33550, "d", 3, (area.cell, area.cell, 0.0)), (33922, "d", 6, (0.0, 0.0, 0.0, w, n, 0.0))]}
    with tifffile.TiffWriter(path) as tif:
        tif.write(heights.astype(np.float32), compression="zlib", **geo)


def read_raster(path: Path) -> tuple[np.ndarray, float, float, float, float]:
    """(values, west, north, pixel width, pixel height) of a north-up GeoTIFF; no-data and huge values become NaN."""
    import tifffile

    with tifffile.TiffFile(path) as tif:
        page = tif.pages[0]
        values = page.asarray().astype(np.float32)
        scale, tie = page.tags["ModelPixelScaleTag"].value, page.tags["ModelTiepointTag"].value
    values[~(np.abs(values) < 1e6)] = np.nan
    return values, float(tie[3]), float(tie[4]), float(scale[0]), float(scale[1])

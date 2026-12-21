"""USGS 3DEP elevation: the National Map's image service to fetch it, and GeoTIFFs to read it."""

from __future__ import annotations

import math
import urllib.parse
from pathlib import Path

import numpy as np

DEM_EXPORT = "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/exportImage"
DEM_CHUNK_M = 5000.0   # a city's elevation is fetched in squares this wide
DEM_BORDER_M = 8.0     # beyond a tile's edge, for the normals and for geometry that crosses it


def export_url(bbox: str, epsg: int, pixels: int) -> str:
    """A square F32 GeoTIFF of `pixels` a side over the projected box "west,south,east,north"."""
    query = {"bbox": bbox, "bboxSR": epsg, "imageSR": epsg,
             "size": f"{pixels},{pixels}", "format": "tiff", "pixelType": "F32",
             "interpolation": "RSP_BilinearInterpolation", "noDataInterpretation": "esriNoDataMatchAny", "f": "image"}
    return DEM_EXPORT + "?" + urllib.parse.urlencode(query)


def area_url(area) -> tuple[str, str]:
    """(file name, export call) for one file over the whole area, one pixel to a cell, with a two-cell border."""
    w, s, e, n = area.bounds()
    border = 2 * area.cell
    px = int(round((e - w + 2 * border) / area.cell))
    return "dem-3dep.tif", export_url(f"{w - border},{s - border},{e + border},{n + border}", area.epsg, px)


def dem_chunks(area, keys: list) -> list[tuple[int, int]]:
    """The DEM_CHUNK_M squares that hold any tile, each with the border its tiles' normals read."""
    size = area.tile_size
    out = set()
    for ix, iy in keys:
        for e in (ix * size - DEM_BORDER_M, (ix + 1) * size + DEM_BORDER_M):
            for n in (iy * size - DEM_BORDER_M, (iy + 1) * size + DEM_BORDER_M):
                out.add((math.floor(e / DEM_CHUNK_M), math.floor(n / DEM_CHUNK_M)))
    return sorted(out)


def chunk_urls(area, keys: list) -> list[tuple[str, str]]:
    """(file name, export call) for each square of a city's elevation."""
    px = int(DEM_CHUNK_M / area.cell)
    out = []
    for ce, cn in dem_chunks(area, keys):
        e, n = int(ce * DEM_CHUNK_M), int(cn * DEM_CHUNK_M)
        out.append((f"dem-{ce}-{cn}.tif", export_url(f"{e},{n},{e + DEM_CHUNK_M:.0f},{n + DEM_CHUNK_M:.0f}", area.epsg, px)))
    return out


class Dem:
    """North-up float32 GeoTIFFs in the grid's CRS, sampled bilinearly at pixel centres.

    Several files of the same pixel size become one mosaic. They may overlap, and may leave gaps at the corners
    of an area that is not a rectangle; a gap reads as the median height.
    """

    def __init__(self, *paths: Path):
        import tifffile
        parts = []
        for path in paths:
            with tifffile.TiffFile(path) as tif:
                page = tif.pages[0]
                parts.append((page.asarray().astype(np.float32), page.tags["ModelPixelScaleTag"].value,
                              page.tags["ModelTiepointTag"].value))
        self.sx, self.sy = float(parts[0][1][0]), float(parts[0][1][1])
        self.spacing = self.sx
        self.e0, self.n0 = min(float(p[2][3]) for p in parts), max(float(p[2][4]) for p in parts)
        cols = max(round((float(p[2][3]) - self.e0) / self.sx) + p[0].shape[1] for p in parts)
        rows = max(round((self.n0 - float(p[2][4])) / self.sy) + p[0].shape[0] for p in parts)
        self.z = np.full((rows, cols), np.nan, dtype=np.float32)
        for z, _, tie in parts:
            c, r = round((float(tie[3]) - self.e0) / self.sx), round((self.n0 - float(tie[4])) / self.sy)
            self.z[r:r + z.shape[0], c:c + z.shape[1]] = z
        bad = ~(self.z > -1000)
        if bad.any():
            self.z[bad] = np.median(self.z[~bad])

    def height(self, east, north):
        col = np.clip((np.asarray(east, np.float64) - self.e0) / self.sx - 0.5, 0, self.z.shape[1] - 1.000001)
        row = np.clip((self.n0 - np.asarray(north, np.float64)) / self.sy - 0.5, 0, self.z.shape[0] - 1.000001)
        c, r = np.floor(col).astype(int), np.floor(row).astype(int)
        fc, fr = col - c, row - r
        top = self.z[r, c] * (1 - fc) + self.z[r, c + 1] * fc
        bottom = self.z[r + 1, c] * (1 - fc) + self.z[r + 1, c + 1] * fc
        return top * (1 - fr) + bottom * fr


class Usgs3depFetcher:
    """An ElevationFetcher over the National Map's image service."""

    file = "dem-3dep.tif"

    def __init__(self, http):
        self._http = http

    def fetch(self, area, raw: Path, cache: Path) -> tuple[Path, str]:
        name, url = area_url(area)
        raw.mkdir(parents=True, exist_ok=True)
        path = raw / name
        if not path.exists():
            path.write_bytes(self._http.get(url))
        return path, url

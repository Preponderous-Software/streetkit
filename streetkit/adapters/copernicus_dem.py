"""Copernicus GLO-30 elevation, anywhere on Earth: 1 arc-second (about 30 m) cloud-optimised GeoTIFF tiles in the
public AWS bucket `copernicus-dem-30m`, no account needed. Needs `imagecodecs` (the `world` extra) to unpack them.

GLO-30 is a surface model: it includes roofs and treetops, smoothed to 30 m. It is the fallback for places with no
national lidar; where there is one, prefer it."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from ..core.area import Area
from ..ports.http import HttpClient
from .grid_resample import read_raster, resample, write_dem

BUCKET = "https://copernicus-dem-30m.s3.amazonaws.com/"
FILE = "dem-copernicus.tif"
WGS84 = 4326


def tile_name(lon: int, lat: int) -> str:
    """The tile whose south-west corner is the whole-degree (lon, lat)."""
    ns, ew = ("N" if lat >= 0 else "S"), ("E" if lon >= 0 else "W")
    return f"Copernicus_DSM_COG_10_{ns}{abs(lat):02d}_00_{ew}{abs(lon):03d}_00_DEM"


def tiles_over(corners: list[tuple[float, float]]) -> list[tuple[int, int]]:
    """The whole-degree (lon, lat) corners of every tile that holds any of the longitude/latitude points."""
    lons, lats = [c[0] for c in corners], [c[1] for c in corners]
    return [(lon, lat) for lat in range(math.floor(min(lats)), math.floor(max(lats)) + 1)
            for lon in range(math.floor(min(lons)), math.floor(max(lons)) + 1)]


class CopernicusDem:
    """An ElevationFetcher over the Copernicus bucket."""

    file = FILE

    def __init__(self, http: HttpClient):
        self._http = http

    def fetch(self, area: Area, raw: Path, cache: Path) -> tuple[Path, str]:
        west, south, east, north = area.bounds()
        lon, lat = area.projection.to_lonlat(np.array([west, east, west, east]), np.array([south, south, north, north]))
        urls, merged = [], None
        for tile_lon, tile_lat in tiles_over(list(zip(lon, lat))):
            name = tile_name(tile_lon, tile_lat)
            url = f"{BUCKET}{name}/{name}.tif"
            path = cache / f"{name}.tif"
            if not path.exists():
                cache.mkdir(parents=True, exist_ok=True)
                self._http.download(url, path)
            values, w, n, dx, dy = read_raster(path)
            part = resample(area, values, WGS84, w, n, dx, dy)
            merged = part if merged is None else np.where(np.isnan(merged), part, merged)
            urls.append(url)
        raw.mkdir(parents=True, exist_ok=True)
        path = raw / FILE
        write_dem(path, area, merged)
        return path, " ".join(urls)

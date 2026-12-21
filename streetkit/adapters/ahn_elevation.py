"""The Dutch AHN terrain model (DTM, bare ground, 0.5 m) from PDOK's open WCS. AHN is CC0.

The service clips to a box in the Dutch grid (RD New, EPSG:28992); the clip is resampled onto the area's grid."""

from __future__ import annotations

import urllib.parse
from pathlib import Path

import numpy as np

from ..core.area import Area
from ..ports.http import HttpClient
from .grid_resample import BORDER_CELLS, read_raster, resample, write_dem

WCS = "https://service.pdok.nl/rws/ahn/wcs/v1_0"
RD = 28992
FILE = "dem-ahn.tif"
COVERAGE = "dtm_05m"
CLIP_MARGIN_M = 4.0   # beyond the area's corners, so bilinear sampling never reaches the clip's edge


def rd_box(area: Area) -> tuple[float, float, float, float]:
    """West, south, east, north in RD New of the area and its border, which in UTM is a tilted square."""
    from pyproj import Transformer

    w, s, e, n = area.bounds()
    pad = BORDER_CELLS * area.cell + CLIP_MARGIN_M
    x, y = Transformer.from_crs(area.epsg, RD, always_xy=True).transform(
        [w - pad, e + pad, w - pad, e + pad], [s - pad, s - pad, n + pad, n + pad])
    return float(min(x)), float(min(y)), float(max(x)), float(max(y))


def coverage_url(box: tuple[float, float, float, float]) -> str:
    west, south, east, north = (int(round(v)) for v in box)
    query = [("service", "WCS"), ("version", "2.0.1"), ("request", "GetCoverage"), ("coverageid", COVERAGE),
             ("format", "image/tiff"), ("subset", f"x({west},{east})"), ("subset", f"y({south},{north})")]
    return WCS + "?" + urllib.parse.urlencode(query)


class AhnDem:
    """An ElevationFetcher over PDOK's AHN WCS."""

    file = FILE

    def __init__(self, http: HttpClient):
        self._http = http

    def fetch(self, area: Area, raw: Path, cache: Path) -> tuple[Path, str]:
        url = coverage_url(rd_box(area))
        clip = cache / f"ahn-dtm-{area.name}.tif"
        cache.mkdir(parents=True, exist_ok=True)
        if not clip.exists():
            self._http.download(url, clip)
        values, w, n, dx, dy = read_raster(clip)
        raw.mkdir(parents=True, exist_ok=True)
        path = raw / FILE
        write_dem(path, area, resample(area, values, RD, w, n, dx, dy))
        return path, url

"""Dutch AHN airborne lidar (AHN4 by default, AHN5 with "lidar_survey": "AHN5"), open data under CC0.

TU Delft's geotiles mirror serves the survey as LAZ tiles of 1 km by 1.25 km (plus 20 m of overlap), numbered 1 to 25
within each 5 km by 6.25 km map sheet. The sheets come from PDOK's index. The adapter downloads the tiles over the
area (cached, never committed) and grids their points with the same code the USGS adapter uses.

AHN classes: 1 unclassified, 2 ground, 6 building, 9 water, 14 wires, 26 civil structure, and 18 and 7 noise. Every
class except noise counts as something standing, so buildings, trees, bridges and cars all make the nDSM."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ..core.area import Area
from ..core.lidar import FILE, grid_bounds
from ..ports.http import HttpClient
from .ahn_elevation import RD
from .lidar_gridding import grid_files
from .ndsm_tiff import write

SHEET_INDEX = "https://service.pdok.nl/rws/ahn/atom/downloads/dtm_05m/kaartbladindex.json"
TILES = "https://geotiles.citg.tudelft.nl/{edition}_T/{name}.LAZ"
EDITION = "AHN4"
NOISE = (7, 18)
TILE_W, TILE_H, TILE_OVERLAP = 1000.0, 1250.0, 20.0
TILES_ACROSS = 5
SAMPLE_M = 50.0   # spacing of the points that decide which tiles an area touches


def _sheets(index: dict) -> list[tuple[str, float, float, float, float]]:
    """(sheet name, west, south, east, north) of every map sheet in PDOK's index."""
    out = []
    for feature in index["features"]:
        ring = np.array(feature["geometry"]["coordinates"][0])
        name = feature["properties"]["kaartbladNr"].removeprefix("M_")
        out.append((name, ring[:, 0].min(), ring[:, 1].min(), ring[:, 0].max(), ring[:, 1].max()))
    return out


def tile_extents(sheet: tuple, number: int) -> tuple[float, float, float, float]:
    """West, south, east, north of tile `number` (1 to 25, west to east then north to south) with its overlap."""
    _, west, south, east, north = sheet
    row, col = divmod(number - 1, TILES_ACROSS)
    x0, y1 = west + col * TILE_W, north - row * TILE_H
    return x0 - TILE_OVERLAP, y1 - TILE_H - TILE_OVERLAP, x0 + TILE_W + TILE_OVERLAP, y1 + TILE_OVERLAP


def tiles_over(sheets: list, x: np.ndarray, y: np.ndarray) -> list[str]:
    """The fewest tile names, like "37EN1_10", whose extents (overlap included) hold every RD point, chosen greedily:
    the tile holding the most uncovered points first. An area at a tile's edge does not pull in its neighbour."""
    tiles = {f"{s[0]}_{k:02d}": tile_extents(s, k) for s in sheets for k in range(1, TILES_ACROSS ** 2 + 1)}
    uncovered = set(range(len(x)))
    chosen = []
    while uncovered:
        holds = {name: {i for i in uncovered if box[0] <= x[i] <= box[2] and box[1] <= y[i] <= box[3]}
                 for name, box in tiles.items()}
        name = max(sorted(holds), key=lambda k: len(holds[k]))
        if not holds[name]:
            raise RuntimeError(f"no AHN tile holds RD point {x[min(uncovered)]:.0f}, {y[min(uncovered)]:.0f}")
        chosen.append(name)
        uncovered -= holds[name]
    return sorted(chosen)


def sample_points(area: Area) -> tuple[np.ndarray, np.ndarray]:
    """RD points spread over the area's grid and its margin, to find the tiles it needs."""
    from pyproj import Transformer

    w, s, e, n = grid_bounds(area)
    xs = np.append(np.arange(w, e, SAMPLE_M), e - 1e-6)
    ys = np.append(np.arange(s, n, SAMPLE_M), n - 1e-6)
    gx, gy = np.meshgrid(xs, ys)
    x, y = Transformer.from_crs(area.epsg, RD, always_xy=True).transform(gx.ravel(), gy.ravel())
    return np.asarray(x), np.asarray(y)


class AhnLidar:
    """A PointCloudSource over the AHN geotiles."""

    def __init__(self, http: HttpClient):
        self._http = http

    def tile_names(self, area: Area) -> list[str]:
        sheets = _sheets(json.loads(self._http.get(SHEET_INDEX)))
        return tiles_over(sheets, *sample_points(area))

    def fetch(self, area: Area, raw: Path, cache: Path, survey: str | None = None) -> tuple[Path, str]:
        """Grids the area's lidar into raw/lidar-ndsm.tif. `survey` is "AHN4" (the default) or "AHN5"."""
        edition = survey or EDITION
        urls = {name: TILES.format(edition=edition, name=name) for name in self.tile_names(area)}
        (cache / edition).mkdir(parents=True, exist_ok=True)
        files = []
        for name, url in urls.items():
            path = cache / edition / f"{name}.LAZ"
            if not path.exists():
                self._http.download(url, path)
            files.append(path)
        bounds = grid_bounds(area)
        height, leafy, _ = grid_files(files, bounds, area.epsg, RD, NOISE)
        path = raw / FILE
        write(path, bounds, height, leafy)
        return path, " ".join(urls.values())

    def fetch_city(self, area, raw, cache, workers=4):
        raise NotImplementedError("AHN is built a small area at a time; a city needs the USGS-style square loop")

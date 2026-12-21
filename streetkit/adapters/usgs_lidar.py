"""USGS 3DEP airborne lidar, from the USGS open-data bucket.

The fetch picks the newest survey covering the area (or the one area.json names as "lidar_survey"), walks its
Entwine Point Tile index, downloads every point tile over the area (cached, never committed), and grids the points to
one-metre cells in the area's CRS (see core/lidar.py for the grid). Needs the `lidar` group (laspy).
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import os
import re
from pathlib import Path

import numpy as np

from ..core.area import Area
from ..core.lidar import CELL, CHUNK, FILE, city_chunks, chunk_name, fill_gaps, fill_holes, grid_bounds
from ..core.roof_points import Returns, RoofPoints, collect, footprint_bounds
from ..ports.http import HttpClient
from .ndsm_tiff import write

BUCKETS = "https://s3-us-west-2.amazonaws.com/usgs-lidar-public/"
SURVEYS = "https://raw.githubusercontent.com/hobuinc/usgs-lidar/master/boundaries/resources.geojson"
GROUND, NOISE_LOW, NOISE_HIGH = 2, 7, 18
LIDAR_TIMEOUT = 180


def _inside(rings, x: float, y: float) -> bool:
    inside = False
    for ring in rings[:1]:
        for (x1, y1), (x2, y2) in zip(ring, ring[-1:] + ring[:-1]):
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                inside = not inside
    return inside


def _year(name: str) -> int:
    years = [int(y) for y in re.findall(r"(?<!\d)(19\d\d|20\d\d)(?!\d)", name)]
    return years[0] if years else 0


def grid_points(files: list[Path], bounds: tuple[float, float, float, float], epsg: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Returns (height above ground in metres, share of returns from split pulses, cells with any return) on a
    one-metre grid over bounds."""
    import laspy
    from pyproj import Transformer

    w, s, e, n = bounds
    nx, ny = int(round((e - w) / CELL)), int(round((n - s) / CELL))
    to_utm = Transformer.from_crs(3857, epsg, always_xy=True)
    top = np.full(nx * ny, -np.inf, np.float32)
    ground_sum, ground_count = np.zeros(nx * ny), np.zeros(nx * ny, np.int32)
    returns, split = np.zeros(nx * ny, np.int32), np.zeros(nx * ny, np.int32)
    for path in files:
        las = laspy.read(path)
        cls = np.asarray(las.classification)
        x, y = to_utm.transform(np.asarray(las.x), np.asarray(las.y))
        keep = (x >= w) & (x < e) & (y >= s) & (y < n) & (cls != NOISE_LOW) & (cls != NOISE_HIGH)
        if not keep.any():
            continue
        i = ((n - y[keep]) / CELL).astype(np.int64) * nx + ((x[keep] - w) / CELL).astype(np.int64)
        z, c = np.asarray(las.z, np.float64)[keep], cls[keep]
        np.maximum.at(top, i, z.astype(np.float32))
        np.add.at(returns, i, 1)
        np.add.at(split, i, (np.asarray(las.number_of_returns)[keep] > 1).astype(np.int32))
        g = c == GROUND
        np.add.at(ground_sum, i[g], z[g])
        np.add.at(ground_count, i[g], 1)
    ground = fill_gaps((ground_sum / np.maximum(ground_count, 1)).reshape(ny, nx), (ground_count > 0).reshape(ny, nx))
    seen = (returns > 0).reshape(ny, nx)
    surface = fill_holes(top.reshape(ny, nx), seen, rounds=3)   # a missed metre here and there, not a gap
    height = np.clip(surface - ground, 0, None)
    height[~seen & ~np.isfinite(surface)] = 0
    leafy = np.where(seen, split.reshape(ny, nx) / np.maximum(returns.reshape(ny, nx), 1), 0)
    return height, leafy, seen


def last_returns(path: Path, to_projected) -> Returns:
    """The ground and the last returns of one point tile, not noise, in the area's projection."""
    import laspy

    las = laspy.read(path)
    cls = np.asarray(las.classification)
    ground = cls == GROUND
    last = np.asarray(las.return_number) == np.asarray(las.number_of_returns)
    keep = (last | ground) & (cls != NOISE_LOW) & (cls != NOISE_HIGH)
    x, y = to_projected.transform(np.asarray(las.x)[keep], np.asarray(las.y)[keep])
    return Returns(x, y, np.asarray(las.z, np.float64)[keep], ground[keep])


def _web_box(bounds, epsg: int):
    from pyproj import Transformer

    to_web = Transformer.from_crs(epsg, 3857, always_xy=True)
    xs, ys = to_web.transform([bounds[0], bounds[2], bounds[0], bounds[2]], [bounds[1], bounds[1], bounds[3], bounds[3]])
    return min(xs), min(ys), max(xs), max(ys)


def surveys_over(boxes: list, index: list, area: Area) -> list[str]:
    """Every survey in the index covering any tile centre or corner in `boxes`, newest first."""
    pts = []
    for w, s, e, n in boxes:
        pts += [((w + e) / 2, (s + n) / 2), (w + 1, s + 1), (e - 1, s + 1), (w + 1, n - 1), (e - 1, n - 1)]
    lon, lat = area.projection.to_lonlat(np.array([p[0] for p in pts]), np.array([p[1] for p in pts]))
    box = (lon.min(), lat.min(), lon.max(), lat.max())
    found = {}
    for f in index:
        g = f["geometry"]
        polygons = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        name = f["properties"]["name"]
        outer = np.array([pt for p in polygons for pt in p[0]])
        if outer[:, 0].max() < box[0] or outer[:, 0].min() > box[2] or outer[:, 1].max() < box[1] or outer[:, 1].min() > box[3]:
            continue   # nowhere near: most of the country
        if any(_inside(p, x, y) for p in polygons for x, y in zip(lon, lat)):
            found[name] = _year(name)
    return sorted(found, key=lambda k: -found[k])


class UsgsLidar:
    """A PointCloudSource over the USGS open bucket."""

    def __init__(self, http: HttpClient):
        self._http = http
        self._hierarchies: dict = {}

    def _get(self, url: str) -> bytes:
        return self._http.get(url, timeout=LIDAR_TIMEOUT)

    def find_survey(self, lon: float, lat: float) -> str:
        """The name of the newest USGS survey on the open bucket that covers a point, from the bucket's index of
        survey boundaries. A name ends in the year it was flown, then the year it was published."""
        found = []
        for f in json.loads(self._get(SURVEYS))["features"]:
            g = f["geometry"]
            polygons = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
            if any(_inside(p, lon, lat) for p in polygons):
                found.append((_year(f["properties"]["name"]), f["properties"]["name"]))
        if not found:
            raise RuntimeError(f"no USGS lidar survey on the open bucket covers {lat:.4f}, {lon:.4f}")
        return max(found)[1]

    def _nodes(self, bucket: str, boxes: list) -> list[str]:
        """Every point tile of the survey's index that overlaps any of the Web Mercator boxes."""
        if bucket not in self._hierarchies:
            self._hierarchies[bucket] = (json.loads(self._get(bucket + "ept.json")), {})
        ept, hierarchy = self._hierarchies[bucket]
        b = ept["bounds"]

        def load(name: str) -> None:
            hierarchy.update(json.loads(self._get(f"{bucket}ept-hierarchy/{name}.json")))

        if "0-0-0-0" not in hierarchy:
            load("0-0-0-0")
        found, stack = [], [(0, 0, 0, 0)]
        while stack:
            d, x, y, z = stack.pop()
            key = f"{d}-{x}-{y}-{z}"
            side = (b[3] - b[0]) / 2 ** d
            x0, y0 = b[0] + x * side, b[1] + y * side
            if not any(x0 <= box[2] and x0 + side >= box[0] and y0 <= box[3] and y0 + side >= box[1] for box in boxes):
                continue
            count = hierarchy.get(key)
            if count is None:
                continue
            if count == -1:
                load(key)
                count = hierarchy[key]
            if count > 0:
                found.append(key)
            stack += [(d + 1, 2 * x + i, 2 * y + j, 2 * z + k) for i in (0, 1) for j in (0, 1) for k in (0, 1)]
        return found

    def _download(self, bucket: str, keys: list[str], cache: Path, workers: int = 12) -> list[Path]:
        cache.mkdir(parents=True, exist_ok=True)

        def one(key: str) -> Path:
            path = cache / f"{key}.laz"
            if not path.exists():
                part = path.with_suffix(f".part{os.getpid()}")
                for attempt in range(5):
                    try:
                        part.write_bytes(self._get(f"{bucket}ept-data/{key}.laz"))
                        break
                    except OSError:
                        if attempt == 4:
                            raise
                os.replace(part, path)
            return path

        with cf.ThreadPoolExecutor(workers) as pool:
            return list(pool.map(one, keys))

    def fetch(self, area: Area, raw: Path, cache: Path, survey: str | None = None) -> tuple[Path, str]:
        """Grids the area's lidar into raw/lidar-ndsm.tif. `survey` names one (area.json's "lidar_survey"); without
        it, the newest survey covering the area's centre is used. Returns the file and the survey's index URL."""
        survey = survey or self.find_survey(area.centre_lon, area.centre_lat)
        bucket = f"{BUCKETS}{survey}/"
        bounds = grid_bounds(area)
        keys = self._nodes(bucket, [_web_box(bounds, area.epsg)])
        height, leafy, _ = grid_points(self._download(bucket, keys, cache / survey), bounds, area.epsg)
        path = raw / FILE
        write(path, bounds, height, leafy)
        return path, bucket + "ept.json"

    def building_points(self, footprints: list, epsg: int, survey: str, cache: Path) -> tuple[RoofPoints, str]:
        """The roof points (core/roof_points.py) over building footprints in the CRS `epsg`, from the named survey.
        Returns them with the survey's index URL."""
        from pyproj import Transformer

        bucket = f"{BUCKETS}{survey}/"
        bounds = footprint_bounds(footprints)
        files = self._download(bucket, self._nodes(bucket, [_web_box(bounds, epsg)]), cache / survey)
        to_projected = Transformer.from_crs(3857, epsg, always_xy=True)
        points = collect((last_returns(path, to_projected) for path in files), footprints, bounds)
        return points, bucket + "ept.json"

    def grid_chunk(self, job) -> tuple:
        """One CHUNK square from every survey over it: the newest survey's cells where it saw anything, the older ones
        beneath. Runs in its own process."""
        (ce, cn), boxes, surveys, cache, epsg = job
        bounds = (ce * CHUNK, cn * CHUNK, (ce + 1) * CHUNK, (cn + 1) * CHUNK)
        height = leafy = have = None
        for survey in surveys:
            bucket = f"{BUCKETS}{survey}/"
            keys = self._nodes(bucket, [_web_box(b, epsg) for b in boxes])
            if not keys:
                continue
            h, lf, seen = grid_points(self._download(bucket, keys, cache / survey, workers=4), bounds, epsg)
            if height is None:
                height, leafy, have = h, lf, seen
                continue
            fill = ~have & seen
            height[fill], leafy[fill] = h[fill], lf[fill]
            have |= seen
        return (ce, cn), bounds, height, leafy

    def fetch_city(self, area: Area, raw: Path, cache: Path, workers: int = 4,
                   say=lambda text: print(text, flush=True)) -> list[tuple[Path, str]]:
        """Grids a city's lidar, one file a CHUNK square, into raw/. Returns each file with the surveys it used."""
        import multiprocessing

        index = json.loads(self._get(SURVEYS))["features"]
        chunks = city_chunks(area)
        jobs = [(key, boxes, surveys_over(boxes, index, area), cache, area.epsg) for key, boxes in sorted(chunks.items())]
        out = []
        pending = []
        for job in jobs:
            path = raw / chunk_name(*job[0])
            if path.exists():
                out.append((path, " ".join(f"{BUCKETS}{s}/ept.json" for s in job[2])))
            else:
                pending.append(job)
        say(f"{len(jobs)} squares, {len(pending)} to grid, surveys: {sorted({s for j in jobs for s in j[2]})}")
        with multiprocessing.get_context("fork").Pool(workers) as pool:
            for key, bounds, height, leafy in pool.imap_unordered(self.grid_chunk, pending):
                path = raw / chunk_name(*key)
                if height is not None:
                    part = path.with_suffix(".part")
                    write(part, bounds, height, leafy)
                    os.replace(part, path)
                    surveys = next(j[2] for j in jobs if j[0] == key)
                    out.append((path, " ".join(f"{BUCKETS}{s}/ept.json" for s in surveys)))
                say(f"gridded square {key}")
        return sorted(out)


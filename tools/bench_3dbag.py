"""Scores streetkit's buildings against 3DBAG, the Dutch national LOD2.2 building models.

    uv run python tools/bench_3dbag.py --area examples/delft/area.json --raw examples/delft/data/raw \\
        --tiles examples/delft/build/tiles

3DBAG (3dbag.nl, CC BY 4.0) models every building from the national lidar survey with a measured roof per roof
plane. Streetkit's footprints come from OpenStreetMap, which in the Netherlands is mostly the BAG register that 3DBAG
is built on, so footprints pair up almost one to one. For each pair, both roofs are sampled on a 0.5 m grid inside
the footprint, as height above the ground under that building, and compared. The streetkit roof is read back from
the tile file's mesh (the triangles that are not walls), so whatever the build draws is what is measured, including
parapets, towers and skeleton roofs.

Method and numbers: docs/BENCHMARK.md."""

from __future__ import annotations

import argparse
import json
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import mapbox_earcut
import numpy as np
from pyproj import Transformer

from streetkit.adapters.ahn_elevation import RD, rd_box
from streetkit.adapters.osm_xml_file import parse
from streetkit.adapters.urllib_http import USER_AGENT
from streetkit.adapters.utm_projection import UtmProjection
from streetkit.core.area import Area
from streetkit.core.mesh import clean_ring, points_in_ring, signed_area
from streetkit.export.tile_reader import read_tile, read_tile_set

API = "https://api.3dbag.nl/collections/pand/items"
PAGE = 100
STEP = 0.5            # metres between samples
EDGE_M = 3.0          # buildings closer than this to the area's edge are cut off by it and left out
UP = 0.2              # a triangle whose normal is at least this much vertical is roof, not wall
MIN_IOU = 0.3         # a pair of footprints that overlap less than this are not the same building
EAVE_PCT, RIDGE_PCT = 10, 98   # robust eave and ridge height of a roof sampled on the grid


# ---- 3DBAG -------------------------------------------------------------------------------------------------------

def download_3dbag(box: tuple, cache: Path) -> list[dict]:
    """Every 3DBAG building over an RD box, cached as one file. Each page of the API quantises its vertices with its
    own transform, so every feature is kept with the transform of the page it came in."""
    if not cache.exists():
        features, url = [], f"{API}?bbox={','.join(str(int(v)) for v in box)}&limit={PAGE}"
        while url:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=120) as r:
                page = json.load(r)
            features += [{**f, "transform": page["metadata"]["transform"]} for f in page["features"]]
            url = next((link["href"] for link in page["links"] if link["rel"] == "next"), None)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(features))
    return json.loads(cache.read_text())


@dataclass
class Bag:
    """One 3DBAG building: footprint and roof triangles in the area's grid, heights above its own ground."""
    id: str
    footprint: np.ndarray
    roof: np.ndarray            # (n, 3, 3) triangles: east, north, height above ground
    ground: float
    kind: str
    volume: float               # LOD2.2 volume from 3DBAG's own attributes, m^3


def triangulate(ring: np.ndarray, holes: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """Triangles of a polygon with holes, as (points, indices (n, 3)); the points are (n, 2)."""
    pts = np.ascontiguousarray(np.concatenate([ring] + holes)[:, :2], dtype=np.float64)
    ends = np.cumsum([len(ring)] + [len(h) for h in holes]).astype(np.uint32)
    return pts, mapbox_earcut.triangulate_float64(pts, ends).reshape(-1, 3).astype(int)


def roof_triangles(parts: list[dict], vertices: np.ndarray) -> np.ndarray:
    """The LOD2.2 roof surfaces of a building's parts, as (n, 3, 3) triangles of (x, y, z) in the vertices' frame."""
    out = []
    for part in parts:
        for geometry in part.get("geometry", []):
            if geometry["lod"] != "2.2":
                continue
            kinds = [s["type"] for s in geometry["semantics"]["surfaces"]]
            for shell, values in zip(geometry["boundaries"], geometry["semantics"]["values"]):
                for surface, value in zip(shell, values):
                    if value is None or kinds[value] != "RoofSurface":
                        continue
                    rings = [vertices[ring] for ring in surface]
                    pts, tris = triangulate(rings[0], rings[1:])
                    z = np.concatenate([r[:, 2] for r in rings])
                    out.append(np.dstack([pts[tris], z[tris]]))
    return np.concatenate(out) if out else np.zeros((0, 3, 3))


def read_bag(feature: dict, to_grid) -> Bag | None:
    scale, shift = np.array(feature["transform"]["scale"]), np.array(feature["transform"]["translate"])
    vertices = np.array(feature["vertices"], dtype=np.float64).reshape(-1, 3) * scale + shift
    east, north = to_grid(vertices[:, 0], vertices[:, 1])
    vertices = np.column_stack([east, north, vertices[:, 2]])
    objects = feature["CityObjects"]
    building = next(o for o in objects.values() if o["type"] == "Building")
    ground = building["attributes"].get("b3_h_maaiveld")
    footprint = next((g for g in building["geometry"] if g["lod"] == "0"), None)
    parts = [objects[c] for c in building.get("children", [])]
    roof = roof_triangles(parts, vertices)
    if ground is None or footprint is None or not len(roof):
        return None
    roof[:, :, 2] -= ground
    ring = vertices[footprint["boundaries"][0][0]][:, :2]
    return Bag(feature["id"], ring, roof, float(ground), building["attributes"].get("b3_dak_type", "?"),
               float(building["attributes"].get("b3_volume_lod22") or 0.0))


# ---- rasters -----------------------------------------------------------------------------------------------------

@dataclass
class Window:
    """A north-up grid of STEP cells, `cols` by `rows`, whose north-west corner is (west, north)."""
    west: float
    north: float
    cols: int
    rows: int

    @classmethod
    def around(cls, points: np.ndarray) -> "Window":
        west, south = np.floor(points.min(axis=0) / STEP) * STEP
        east, north = np.ceil(points.max(axis=0) / STEP) * STEP
        return cls(west, north, int(round((east - west) / STEP)), int(round((north - south) / STEP)))

    def centres(self) -> tuple[np.ndarray, np.ndarray]:
        e = self.west + (np.arange(self.cols) + 0.5) * STEP
        n = self.north - (np.arange(self.rows) + 0.5) * STEP
        return np.meshgrid(e, n)


def fill_roof(window: Window, triangles: np.ndarray, floor: float = 0.0) -> np.ndarray:
    """The highest roof triangle over each cell centre of the window; NaN where none covers it. Triangles are (n, 3, 3)
    of east, north, height, and only those that are not close to vertical count."""
    top = np.full((window.rows, window.cols), np.nan)
    for tri in triangles:
        a, b, c = tri
        normal_z = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(normal_z) < 1e-9:
            continue
        nx = (b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1])
        ny = (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2])
        if abs(normal_z) / np.sqrt(nx * nx + ny * ny + normal_z * normal_z) < UP:   # the cross product's z is the up part
            continue
        c0 = max(int((tri[:, 0].min() - window.west) / STEP), 0)
        c1 = min(int((tri[:, 0].max() - window.west) / STEP) + 1, window.cols)
        r0 = max(int((window.north - tri[:, 1].max()) / STEP), 0)
        r1 = min(int((window.north - tri[:, 1].min()) / STEP) + 1, window.rows)
        if c0 >= c1 or r0 >= r1:
            continue
        px = window.west + (np.arange(c0, c1) + 0.5) * STEP
        py = window.north - (np.arange(r0, r1) + 0.5) * STEP
        px, py = np.meshgrid(px, py)
        w1 = ((px - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (py - a[1])) / normal_z
        w2 = ((b[0] - a[0]) * (py - a[1]) - (px - a[0]) * (b[1] - a[1])) / normal_z
        w0 = 1 - w1 - w2
        inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
        z = np.where(inside, w0 * a[2] + w1 * b[2] + w2 * c[2], np.nan)
        top[r0:r1, c0:c1] = np.fmax(top[r0:r1, c0:c1], z)
    return top


def footprint_mask(window: Window, ring: np.ndarray) -> np.ndarray:
    e, n = window.centres()
    return points_in_ring(e.ravel(), n.ravel(), clean_ring(ring)).reshape(e.shape)


# ---- streetkit's tiles -------------------------------------------------------------------------------------------

class Streetkit:
    """The roof triangles and the terrain of a built tile set, in the area's grid and above the datum."""

    def __init__(self, tiles: Path):
        manifest, paths = read_tile_set(tiles)
        self.size, self.cell, self.terrain, triangles = manifest.tile_size, manifest.cell, {}, []
        for path in paths:
            tile = read_tile(path)
            self.terrain[(tile.ix, tile.iy)] = tile.heights
            origin = np.array([tile.ix * tile.size, (tile.iy + 1) * tile.size, 0.0])
            for mesh in tile.meshes:
                if mesh.kind != "buildings":
                    continue
                p = mesh.positions[mesh.indices.reshape(-1, 3)].astype(np.float64)   # (n, 3 corners, xyz)
                triangles.append(np.stack([origin[0] + p[..., 0], origin[1] - p[..., 2], p[..., 1]], axis=-1))
        self.triangles = np.concatenate(triangles)

    def ground(self, east: np.ndarray, north: np.ndarray) -> np.ndarray:
        """Terrain height at each point: the nearest sample of the tile that holds it."""
        out = np.full(east.shape, np.nan)
        ix, iy = np.floor(east / self.size).astype(int), np.floor(north / self.size).astype(int)
        for key, heights in self.terrain.items():
            here = (ix == key[0]) & (iy == key[1])
            col = np.clip(np.rint((east[here] - key[0] * self.size) / self.cell).astype(int), 0, heights.shape[1] - 3)
            row = np.clip(np.rint(((key[1] + 1) * self.size - north[here]) / self.cell).astype(int), 0, heights.shape[0] - 3)
            out[here] = heights[row + 1, col + 1]
        return out


# ---- the comparison ----------------------------------------------------------------------------------------------

@dataclass
class Pair:
    osm_id: str
    kind: str
    iou: float
    rmse: float
    eave_error: float
    ridge_error: float
    volume_error: float     # percent of 3DBAG's
    cells: int
    bag_volume: float


def compare(osm_ring: np.ndarray, osm_id: str, bag: Bag, sk_top: np.ndarray, sk_window: Window,
            ground_sk: float) -> Pair | None:
    window = Window.around(np.vstack([osm_ring, bag.footprint]))
    in_osm, in_bag = footprint_mask(window, osm_ring), footprint_mask(window, bag.footprint)
    union = (in_osm | in_bag).sum()
    if not union:
        return None
    iou = float((in_osm & in_bag).sum() / union)
    bag_top = fill_roof(window, bag.roof)
    sk = crop(sk_top, sk_window, window) - ground_sk
    both = in_osm & in_bag & np.isfinite(bag_top)
    if both.sum() < 4:
        return None
    sk_in, bag_in = np.nan_to_num(sk[both], nan=0.0), bag_top[both]
    volume = lambda top, mask: float(np.nansum(np.where(mask, top, 0.0)) * STEP * STEP)
    sk_volume, bag_volume = volume(np.nan_to_num(sk, nan=0.0), in_osm), volume(bag_top, in_bag)
    return Pair(osm_id, bag.kind, iou, float(np.sqrt(np.mean((sk_in - bag_in) ** 2))),
                float(np.percentile(sk_in, EAVE_PCT) - np.percentile(bag_in, EAVE_PCT)),
                float(np.percentile(sk_in, RIDGE_PCT) - np.percentile(bag_in, RIDGE_PCT)),
                100 * (sk_volume - bag_volume) / bag_volume, int(both.sum()), bag_volume)


def crop(raster: np.ndarray, source: Window, window: Window) -> np.ndarray:
    """The part of `raster` (laid out as `source`) that `window` covers, NaN where it reaches past."""
    out = np.full((window.rows, window.cols), np.nan)
    c0, r0 = int(round((window.west - source.west) / STEP)), int(round((source.north - window.north) / STEP))
    sc0, sr0 = max(c0, 0), max(r0, 0)
    sc1, sr1 = min(c0 + window.cols, source.cols), min(r0 + window.rows, source.rows)
    if sc0 < sc1 and sr0 < sr1:
        out[sr0 - r0:sr1 - r0, sc0 - c0:sc1 - c0] = raster[sr0:sr1, sc0:sc1]
    return out


def match(osm: list[tuple[str, np.ndarray]], bags: list[Bag]) -> list[tuple[int, int, float]]:
    """One-to-one pairs (osm index, bag index, footprint IoU), best first, of footprints that overlap enough."""
    candidates = []
    bag_lo = np.array([b.footprint.min(axis=0) for b in bags])
    bag_hi = np.array([b.footprint.max(axis=0) for b in bags])
    for i, (_, ring) in enumerate(osm):
        near = ~((bag_lo > ring.max(axis=0)).any(axis=1) | (bag_hi < ring.min(axis=0)).any(axis=1))
        for j in np.flatnonzero(near):
            bag = bags[j]
            window = Window.around(np.vstack([ring, bag.footprint]))
            a, b = footprint_mask(window, ring), footprint_mask(window, bag.footprint)
            iou = float((a & b).sum() / max((a | b).sum(), 1))
            if iou >= MIN_IOU:
                candidates.append((iou, i, j))
    taken_i, taken_j, out = set(), set(), []
    for iou, i, j in sorted(candidates, reverse=True):
        if i not in taken_i and j not in taken_j:
            taken_i.add(i), taken_j.add(j)
            out.append((i, j, iou))
    return out


def summarise(pairs: list[Pair]) -> dict:
    cells = np.array([p.cells for p in pairs], float)
    rmse = np.array([p.rmse for p in pairs])
    volume_bag = np.array([p.bag_volume for p in pairs])
    volume_error = np.array([p.volume_error for p in pairs])
    return {"buildings": len(pairs),
            "footprint IoU, mean": round(float(np.mean([p.iou for p in pairs])), 3),
            "roof RMSE m, all cells": round(float(np.sqrt(np.sum(cells * rmse ** 2) / cells.sum())), 2),
            "roof RMSE m, median building": round(float(np.median(rmse)), 2),
            "roof RMSE m, 90th percentile building": round(float(np.percentile(rmse, 90)), 2),
            "eave error m, mean (signed)": round(float(np.mean([p.eave_error for p in pairs])), 2),
            "eave error m, median absolute": round(float(np.median(np.abs([p.eave_error for p in pairs]))), 2),
            "ridge error m, mean (signed)": round(float(np.mean([p.ridge_error for p in pairs])), 2),
            "ridge error m, median absolute": round(float(np.median(np.abs([p.ridge_error for p in pairs]))), 2),
            "volume error %, total": round(float(np.sum(volume_error / 100 * volume_bag) / volume_bag.sum() * 100), 1),
            "volume error %, median absolute": round(float(np.median(np.abs(volume_error))), 1)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--area", type=Path, required=True)
    ap.add_argument("--raw", type=Path, required=True, help="the folder with osm-sample.osm")
    ap.add_argument("--tiles", type=Path, required=True, help="a built tile set")
    ap.add_argument("--cache", type=Path, default=Path("build/fetched/3dbag.json"))
    ap.add_argument("--json", type=Path, help="also write the numbers here")
    ap.add_argument("--worst", type=int, default=8, help="list this many worst buildings")
    args = ap.parse_args(argv)

    area = Area.load(args.area, UtmProjection)
    west, south, east, north = area.bounds()
    inner = (west + EDGE_M, south + EDGE_M, east - EDGE_M, north - EDGE_M)
    to_grid = Transformer.from_crs(RD, area.epsg, always_xy=True).transform
    bags = [b for f in download_3dbag(rd_box(area), args.cache) if (b := read_bag(f, to_grid))]
    bags = [b for b in bags if inside(b.footprint, inner)]
    osm = [(f.osm_id, np.asarray(f.rings[0])) for f in parse(sorted(args.raw.glob("osm-sample.osm")), area.projection).areas
           if "building" in f.tags and f.rings and inside(np.asarray(f.rings[0]), inner)]

    sk = Streetkit(args.tiles)
    window = Window(west, north, int(round((east - west) / STEP)), int(round((north - south) / STEP)))
    top = fill_roof(window, sk.triangles)
    e, n = window.centres()
    ground = sk.ground(e, n)

    pairs = []
    for i, j, _ in match(osm, bags):
        ring = osm[i][1]
        w = Window.around(ring)
        g = np.nanmedian(crop(ground, window, w)[footprint_mask(w, ring)])
        pair = compare(ring, osm[i][0], bags[j], top, window, g)
        if pair:
            pairs.append(pair)
    summary = summarise(pairs)
    summary |= {"3DBAG buildings in the area": len(bags), "OSM buildings in the area": len(osm),
                "OSM buildings with no 3DBAG match": len(osm) - len(pairs),
                "3DBAG buildings with no OSM match": len(bags) - len(pairs)}
    print_table(summary, pairs, args.worst)
    if args.json:
        args.json.write_text(json.dumps({"summary": summary, "pairs": [p.__dict__ for p in pairs]}, indent=1) + "\n")
    return 0


def inside(ring: np.ndarray, box: tuple) -> bool:
    return bool((ring.min(axis=0) >= box[:2]).all() and (ring.max(axis=0) <= box[2:]).all())


def print_table(summary: dict, pairs: list[Pair], worst: int) -> None:
    for key, value in summary.items():
        print(f"{key:42} {value}")
    by_kind: dict[str, list[Pair]] = {}
    for p in pairs:
        by_kind.setdefault(p.kind, []).append(p)
    print(f"\n{'3DBAG roof type':26}{'n':>5}{'RMSE m':>9}{'eave m':>9}{'ridge m':>9}{'volume %':>10}")
    for kind, group in sorted(by_kind.items(), key=lambda kv: -len(kv[1])):
        print(f"{kind:26}{len(group):5}{np.median([p.rmse for p in group]):9.2f}"
              f"{np.mean([p.eave_error for p in group]):9.2f}{np.mean([p.ridge_error for p in group]):9.2f}"
              f"{np.median([p.volume_error for p in group]):10.1f}")
    print(f"\n{'worst by RMSE':26}{'type':>24}{'RMSE m':>9}{'ridge m':>9}{'volume %':>10}")
    for p in sorted(pairs, key=lambda p: -p.rmse)[:worst]:
        print(f"{p.osm_id:26}{p.kind:>24}{p.rmse:9.2f}{p.ridge_error:9.2f}{p.volume_error:10.1f}")


if __name__ == "__main__":
    raise SystemExit(main())

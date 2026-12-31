"""The tile grid. Tiles are squares of the area's own UTM zone, so a tile's name never depends on the area built."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

import numpy as np

from ..ports.projection import Projection
from .rocks import SURFACES
from .eras import Era, parse_eras
from .terrain import GROUNDS, TERRAINS


def utm_epsg(lon: float, lat: float) -> int:
    """The WGS 84 / UTM zone that holds a point: 326zz north of the equator, 327zz south of it. The zones that
    Norway and Svalbard widen are not special-cased."""
    zone = min(60, max(1, int((lon + 180) // 6) + 1))
    return (32600 if lat >= 0 else 32700) + zone


ROOF_SOURCES = ("grid", "planes")
NAMES = ("", "unicode")
STYLES = ("", "cyclades", "tropical")


@dataclass(frozen=True)
class Area:
    name: str
    centre_lat: float
    centre_lon: float
    tile_size: float
    tiles_across: int
    cell: float
    overview_cell: float = 0.0            # metres per sample of the whole-area overview; 0 for none
    boundary_relation: int = 0            # an OSM boundary relation picks the tiles; 0 keeps the square
    margin: float = 0.0                   # metres kept beyond that boundary
    osm_extract: str = ""                 # a dated .osm.pbf URL for areas too large for the OSM API
    keys: tuple | None = None             # the tiles, once a boundary has picked them
    epsg: int = 0                         # the projected CRS of the grid; 0 takes the UTM zone of the centre
    roofs: str = "grid"                   # "grid" fits roofs to the height grid; "planes" also to the lidar points
    osm_block_m: float = 1000.0           # OSM is fetched in blocks this wide; a dense old town needs smaller ones
    elevation: str = "3dep"               # which ground-height source: "3dep", "copernicus" or "ahn"
    lidar: str = "usgs"                   # which point-cloud source: "usgs" or "ahn"
    roads: str = ""                       # "detailed" draws lanes, paint, kerbs, crossings, junctions and bridges
    marking_style: str = ""               # "us" or "eu" centre-line paint; empty picks by where the area is
    terrain: str = ""                     # "mountain" turns steep ground and mapped rock to stone (core/terrain.py)
    eras: tuple[Era, ...] = ()            # the same place by several lidar surveys, one tile set each (docs/ERAS.md)
    ground: str = ""                      # "dry" grows tan foothills grass instead of lawn green (core/terrain.py)
    style: str = ""                       # "cyclades": a whitewashed island village and its sea (core/cyclades.py); "tropical": a resort coast (core/tropical.py)
    rock_surface: str = ""                # "lidar" puts mapped rock back at the lidar's height (core/rocks.py, docs/MOUNTAINS.md)
    names: str = ""                       # "unicode" lets place names keep letters outside ASCII, for a viewer that can draw them
    projection: Projection | None = field(default=None, compare=False, repr=False)   # set by the composition root

    def __post_init__(self):
        if not self.epsg:
            object.__setattr__(self, "epsg", utm_epsg(self.centre_lon, self.centre_lat))

    @classmethod
    def load(cls, path: Path, projection_for: Callable[[int], Projection] | None = None) -> "Area":
        """An area from area.json. `projection_for` builds the projection of the area's CRS."""
        d = json.loads(Path(path).read_text())
        area = cls(d["name"], d["centre_lat"], d["centre_lon"], float(d["tile_size_m"]), int(d.get("tiles_across", 0)),
                   float(d["cell_m"]), float(d.get("overview_cell_m", 0)), int(d.get("boundary_relation", 0)),
                   float(d.get("margin_m", 0)), d.get("osm_extract", ""), epsg=int(d.get("epsg", 0)),
                   roofs=d.get("roofs", "grid"), osm_block_m=float(d.get("osm_block_m", 1000.0)),
                   elevation=d.get("elevation", "3dep"), lidar=d.get("lidar", "usgs"),
                   roads=d.get("roads", ""), marking_style=d.get("marking_style", ""), terrain=d.get("terrain", ""),
                   ground=d.get("ground", ""), style=d.get("style", ""), rock_surface=d.get("rock_surface", ""), names=d.get("names", ""),
                   eras=parse_eras(d["eras"]) if "eras" in d else ())
        if area.roofs not in ROOF_SOURCES:
            raise ValueError(f'"roofs" is one of {ROOF_SOURCES}, not {area.roofs!r}')
        if area.terrain not in TERRAINS:
            raise ValueError(f'"terrain" is one of {TERRAINS}, not {area.terrain!r}')
        if area.ground not in GROUNDS:
            raise ValueError(f'"ground" is one of {GROUNDS}, not {area.ground!r}')
        if area.style not in STYLES:
            raise ValueError(f'"style" is one of {STYLES}, not {area.style!r}')
        if area.rock_surface not in SURFACES:
            raise ValueError(f'"rock_surface" is one of {SURFACES}, not {area.rock_surface!r}')
        if area.names not in NAMES:
            raise ValueError(f'"names" is one of {NAMES}, not {area.names!r}')
        if area.rock_surface and area.terrain != "mountain":
            raise ValueError('"rock_surface" needs "terrain": "mountain"')
        return area.projected_by(projection_for(area.epsg)) if projection_for else area

    def projected_by(self, projection: Projection) -> "Area":
        return replace(self, projection=projection)

    def within(self, rings: list) -> "Area":
        """This area with its tiles picked by boundary rings instead of a square."""
        return replace(self, keys=tuple(select_tiles(rings, self.tile_size, self.margin)))

    def centre_utm(self) -> tuple[float, float]:
        return self.projection.to_projected(self.centre_lon, self.centre_lat)

    def tiles(self) -> list[tuple[int, int]]:
        """Every (ix, iy) in the area, west to east, south to north."""
        if self.keys is not None:
            return list(self.keys)
        e, n = self.centre_utm()
        half = self.tiles_across // 2
        ix0, iy0 = tile_of(e, n, self.tile_size)
        return [(ix, iy) for iy in range(iy0 - half, iy0 - half + self.tiles_across)
                for ix in range(ix0 - half, ix0 - half + self.tiles_across)]

    def bounds(self) -> tuple[float, float, float, float]:
        """Projected west, south, east, north of the whole area."""
        keys = self.tiles()
        return (min(k[0] for k in keys) * self.tile_size, min(k[1] for k in keys) * self.tile_size,
                (max(k[0] for k in keys) + 1) * self.tile_size, (max(k[1] for k in keys) + 1) * self.tile_size)


def select_tiles(rings: list, size: float, margin: float) -> list[tuple[int, int]]:
    """Every tile within `margin` of the rings, or inside one, south to north. The result need not be a rectangle."""
    keep = set()
    reach = int(math.ceil(margin / size))
    for ring in rings:
        closed = np.vstack([ring, ring[:1]])
        for a, b in zip(closed, closed[1:]):
            for t in np.linspace(0, 1, max(2, int(np.linalg.norm(b - a) / (size / 2)) + 2)):
                ix, iy = tile_of(*(a + (b - a) * t), size)
                for dy in range(-reach, reach + 1):
                    for dx in range(-reach, reach + 1):
                        # The tile's nearest point to this edge point, so the margin is round, not square.
                        px, py = (a + (b - a) * t)
                        wx, wy = (ix + dx) * size, (iy + dy) * size
                        nx, ny = min(max(px, wx), wx + size), min(max(py, wy), wy + size)
                        if math.hypot(px - nx, py - ny) <= margin:
                            keep.add((ix + dx, iy + dy))
    # Tiles wholly inside a ring touch no edge, so fill by testing their centres.
    if rings:
        xs = [k[0] for k in keep]
        ys = [k[1] for k in keep]
        ix, iy = np.meshgrid(np.arange(min(xs), max(xs) + 1), np.arange(min(ys), max(ys) + 1))
        for ring in rings:
            inside = np.zeros(ix.shape, dtype=bool)
            px, py = (ix + 0.5) * size, (iy + 0.5) * size
            x0, y0 = ring[-1]
            for x1, y1 in ring:
                crosses = (y1 > py) != (y0 > py)
                with np.errstate(divide="ignore", invalid="ignore"):
                    inside ^= crosses & (px < (x0 - x1) * (py - y1) / (y0 - y1) + x1)
                x0, y0 = x1, y1
            keep |= {(int(a), int(b)) for a, b in zip(ix[inside], iy[inside])}
    return sorted(keep, key=lambda k: (k[1], k[0]))


def tile_of(east: float, north: float, size: float) -> tuple[int, int]:
    return math.floor(east / size), math.floor(north / size)


def tile_north_west(ix: int, iy: int, size: float) -> tuple[float, float]:
    """UTM east, north of a tile's corner; tile-local x runs east from it and z runs south."""
    return ix * size, (iy + 1) * size

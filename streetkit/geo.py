"""Old import path of the tile grid (core/area.py), kept for projects that import streetkit.geo.

Its Area is in UTM 13N with the pyproj projection unless it is given an epsg (or a projection), as every area was before
an area owned its projection."""

from __future__ import annotations

from .adapters.utm_projection import UtmProjection
from .core.area import Area as _Area, select_tiles, tile_north_west, tile_of, utm_epsg  # noqa: F401

UTM_EPSG = 32613  # WGS 84 / UTM zone 13N, what lonlat_to_utm and utm_to_lonlat use


class Area(_Area):
    def __post_init__(self):
        if not self.epsg:
            object.__setattr__(self, "epsg", UTM_EPSG)
        super().__post_init__()
        if self.projection is None:
            object.__setattr__(self, "projection", UtmProjection(self.epsg))


def utm_to_lonlat(east, north):
    return UtmProjection(UTM_EPSG).to_lonlat(east, north)


def lonlat_to_utm(lon, lat):
    return UtmProjection(UTM_EPSG).to_projected(lon, lat)

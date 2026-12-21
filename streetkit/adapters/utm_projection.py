"""WGS 84 / UTM, by pyproj."""

from __future__ import annotations

from pyproj import Transformer


class UtmProjection:
    """A Projection between lon/lat and any projected CRS pyproj knows; UTM zones are what the grid uses."""

    def __init__(self, epsg: int):
        self.epsg = epsg
        self._forward = Transformer.from_crs(4326, epsg, always_xy=True)
        self._inverse = Transformer.from_crs(epsg, 4326, always_xy=True)

    def to_projected(self, lon, lat) -> tuple:
        return self._forward.transform(lon, lat)

    def to_lonlat(self, east, north) -> tuple:
        return self._inverse.transform(east, north)

"""Places a tile's local frame on the Earth: the transform from a tile's east-north-up axes to ECEF (EPSG:4978)."""

from __future__ import annotations

import math
import warnings

import numpy as np
import pyproj
from pyproj import Transformer

GRID_STEP = 100.0   # metres along the grid axes, used to find which way grid east and north point on the globe
NAD83_NAVD88 = "EPSG:4269+5703"   # geographic NAD83 with NAVD88 heights, the datum of USGS 3DEP elevation
WGS84_3D = "EPSG:4979"


def geoid_undulation(lon: float, lat: float) -> float | None:
    """Metres to add to a NAVD88 (orthometric) height to get the ellipsoid height, from NOAA's GEOID18 grid.

    The grid is fetched by PROJ on first use, so this needs network access once. None when the grid is unavailable
    or does not cover the point (it covers North America)."""
    was_enabled = pyproj.network.is_network_enabled()
    pyproj.network.set_network_enabled(True)
    try:
        height = Transformer.from_crs(NAD83_NAVD88, WGS84_3D, always_xy=True).transform(lon, lat, 0.0)[2]
    except pyproj.exceptions.ProjError:
        return None
    finally:
        pyproj.network.set_network_enabled(was_enabled)
    return height if math.isfinite(height) and height != 0.0 else None


class Georeference:
    """Converts positions of one projected CRS (a UTM zone) to geographic and Earth-centred coordinates."""

    def __init__(self, epsg: int, geoid_offset_m: float = 0.0):
        self.geoid_offset_m = geoid_offset_m
        self.to_lonlat = Transformer.from_crs(epsg, 4326, always_xy=True)
        self.to_ecef = Transformer.from_crs(4979, 4978, always_xy=True)

    @classmethod
    def for_area(cls, epsg: int, east: float, north: float, geoid_offset_m: float | None = None) -> "Georeference":
        """For a tile set whose heights are NAVD88 and whose centre is (east, north).

        The geoid undulation at the centre is used for the whole set (it changes by centimetres per kilometre). Pass
        `geoid_offset_m` to set it yourself, for example 0 when the heights are already ellipsoidal, or the area is
        outside North America. Without it, and without the grid, the offset is 0 and a warning says so."""
        if geoid_offset_m is None:
            geo = cls(epsg)
            geoid_offset_m = geoid_undulation(*geo.lonlat(east, north))
        if geoid_offset_m is None:
            warnings.warn("geoid grid unavailable: heights are used as ellipsoid heights, which puts tiles about 17 m too high "
                          "in Colorado. Pass geoid_offset_m to set the offset.", stacklevel=2)
            geoid_offset_m = 0.0
        return cls(epsg, geoid_offset_m)

    def ellipsoid_height(self, orthometric: float) -> float:
        return orthometric + self.geoid_offset_m

    def lonlat(self, east: float, north: float) -> tuple[float, float]:
        return self.to_lonlat.transform(east, north)

    def ecef(self, east: float, north: float, height: float) -> np.ndarray:
        lon, lat = self.lonlat(east, north)
        return np.array(self.to_ecef.transform(lon, lat, height))

    def tile_transform(self, east: float, north: float, height: float) -> list[float]:
        """Column-major 4x4: tile x is grid east, y grid north, z up, origin at (east, north, height).

        Grid north is not true north away from a UTM zone's central meridian, so the axes come from where grid
        east and north actually lead on the ellipsoid, made perpendicular to the local vertical."""
        origin = self.ecef(east, north, height)
        up = _unit(self.ecef(east, north, height + 1.0) - origin)
        grid_east = self.ecef(east + GRID_STEP, north, height) - origin
        x = _unit(grid_east - up * np.dot(grid_east, up))
        y = np.cross(up, x)
        return [*x, 0.0, *y, 0.0, *up, 0.0, *origin, 1.0]


def _unit(v: np.ndarray) -> np.ndarray:
    return v / np.linalg.norm(v)

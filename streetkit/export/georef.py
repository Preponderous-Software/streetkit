"""Places a tile's local frame on the Earth: the transform from a tile's east-north-up axes to ECEF (EPSG:4978)."""

from __future__ import annotations

import numpy as np
from pyproj import Transformer

GRID_STEP = 100.0   # metres along the grid axes, used to find which way grid east and north point on the globe


class Georeference:
    """Converts positions of one projected CRS (a UTM zone) to geographic and Earth-centred coordinates."""

    def __init__(self, epsg: int):
        self.to_lonlat = Transformer.from_crs(epsg, 4326, always_xy=True)
        self.to_ecef = Transformer.from_crs(4979, 4978, always_xy=True)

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

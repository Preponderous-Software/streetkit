"""Longitude and latitude to the projected metres a tile grid is laid out in, and back."""

from __future__ import annotations

from typing import Protocol


class Projection(Protocol):
    epsg: int

    def to_projected(self, lon, lat) -> tuple:
        """(east, north) in metres. Accepts numbers or numpy arrays."""

    def to_lonlat(self, east, north) -> tuple:
        """(lon, lat) in degrees. Accepts numbers or numpy arrays."""

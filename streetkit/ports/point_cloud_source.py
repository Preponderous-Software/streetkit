"""Airborne lidar: find the surveys over an area and grid their points into the height grid the build reads."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

import numpy as np

from ..core.area import Area
from ..core.roof_points import RoofPoints


class PointCloudSource(Protocol):
    def find_survey(self, lon: float, lat: float) -> str:
        """The name of the newest survey covering a point."""

    def fetch(self, area: Area, raw: Path, cache: Path, survey: str | None = None) -> tuple[Path, str]:
        """Grids the area's points into one file in `raw`. Returns the file and where its data came from.
        `survey` names one survey; without it the newest one over the area's centre is used."""

    def fetch_city(self, area: Area, raw: Path, cache: Path, workers: int = 4) -> list[tuple[Path, str]]:
        """Grids a city a square at a time. Returns each file with where its data came from."""

    def building_points(self, footprints: list[np.ndarray], epsg: int, survey: str, cache: Path) -> tuple[RoofPoints, str]:
        """The points over building footprints (rings in the CRS `epsg`) from one survey, with heights above the
        ground. Returns them and where they came from."""

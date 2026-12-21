"""Airborne lidar: find the surveys over an area and grid their points into the height grid the build reads."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ..core.area import Area


class PointCloudSource(Protocol):
    def fetch(self, area: Area, raw: Path, cache: Path, survey: str | None = None) -> tuple[Path, str]:
        """Grids the area's points into one file in `raw`. Returns the file and where its data came from.
        `survey` names one survey; without it the newest one over the area's centre is used."""

    def fetch_city(self, area: Area, raw: Path, cache: Path, workers: int = 4) -> list[tuple[Path, str]]:
        """Grids a city a square at a time. Returns each file with where its data came from."""

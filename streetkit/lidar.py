"""Old import path of lidar reading and fetching (core/lidar.py, adapters/ndsm_tiff.py, adapters/usgs_lidar.py)."""

from __future__ import annotations

from pathlib import Path

from .adapters.ndsm_tiff import read_lidar
from .adapters.urllib_http import UrllibHttp
from .adapters.usgs_lidar import UsgsLidar


def Lidar(*paths: Path):
    """The grids in the given files."""
    return read_lidar(*paths)


def fetch_lidar(area, raw: Path, cache: Path, survey: str | None = None) -> tuple[Path, str]:
    return UsgsLidar(UrllibHttp()).fetch(area, raw, cache, survey)

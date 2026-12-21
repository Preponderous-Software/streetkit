"""Where ground heights come from: fetches a region's elevation as one GeoTIFF in the area's grid, which
`ElevationSource` (the DEM reader) then samples."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ..core.area import Area


class ElevationFetcher(Protocol):
    file: str   # the name it writes in `raw`; the build reads this file

    def fetch(self, area: Area, raw: Path, cache: Path) -> tuple[Path, str]:
        """Writes `file` into `raw`, one pixel to a cell of the area's CRS, with a two-cell border. Returns the file
        and where its data came from. Downloads that outlast the call go in `cache`."""

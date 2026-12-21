"""Map features (buildings, roads, areas, trees) for a longitude/latitude box, in the grid's projected metres."""

from __future__ import annotations

from typing import Protocol

from ..core.osm_model import OsmData

LonLatBox = tuple[float, float, float, float]   # west, south, east, north


class MapSource(Protocol):
    def load(self, box: LonLatBox) -> OsmData:
        """Every feature touching the box. A source that holds one fixed extract may return all of it."""

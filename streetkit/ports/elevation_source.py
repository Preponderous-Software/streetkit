"""Ground height above sea level, sampled at projected metres."""

from __future__ import annotations

from typing import Protocol


class ElevationSource(Protocol):
    spacing: float   # metres between the source's own samples

    def height(self, east, north):
        """Metres at each (east, north); arrays in, array out."""

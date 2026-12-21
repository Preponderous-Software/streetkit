"""Aerial imagery over an area, used only to sample one colour a roof."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ..core.area import Area


class ImagerySource(Protocol):
    url: str   # recorded as the source of the roof colours

    def image(self, area: Area, cache: Path):
        """A north-up (rows, columns, 3) array of RGB pixels over the area's lidar bounds. Downloads are kept in `cache`."""

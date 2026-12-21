"""Where finished tiles go: one file a tile, an optional overview, and a manifest naming them all."""

from __future__ import annotations

from typing import Protocol

from ..core.area import Area
from ..core.tiles import Overview, Tile


class TileSink(Protocol):
    def write_tile(self, area: Area, tile: Tile, painted: list, dem, datum: float, resume: bool) -> tuple:
        """Writes one tile (or keeps one already written when `resume`). Returns (key, size in bytes, digest)."""

    def write_overview(self, overview: Overview) -> tuple[str, int]:
        """Returns the overview's name and size in bytes."""

    def write_manifest(self, area: Area, datum: float, sizes: dict, streets: list, overview: str) -> None:
        """`sizes` maps each tile key to (bytes, digest)."""

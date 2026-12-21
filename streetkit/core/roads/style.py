"""Painting conventions that differ by country: North American centre lines are yellow, European ones white."""

from __future__ import annotations

from dataclasses import dataclass

from .classes import PAINT_WHITE, PAINT_YELLOW


@dataclass(frozen=True)
class MarkingStyle:
    name: str
    centre_rgb: tuple
    centre_double_solid: bool      # two solid lines between opposing traffic, not one dashed line


US = MarkingStyle("us", PAINT_YELLOW, True)
EU = MarkingStyle("eu", PAINT_WHITE, False)
STYLES = {"us": US, "eu": EU}


def marking_style(name: str, lat: float, lon: float) -> MarkingStyle:
    """The named style, or North America's (Canada and Mexico paint yellow too) when the area lies there."""
    if name in STYLES:
        return STYLES[name]
    return US if 14 <= lat <= 72 and -170 <= lon <= -50 else EU

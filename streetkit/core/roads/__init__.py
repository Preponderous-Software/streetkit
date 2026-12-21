"""Detailed roads: lanes, paint, crossings, kerbs, junctions and bridges from OSM tags. See docs/ROADS.md."""

from .classes import ASPHALT, CONCRETE, ROAD_WIDTHS
from .faces import Face
from .network import draw_roads, is_detailed_way
from .style import MarkingStyle, marking_style

__all__ = ["ASPHALT", "CONCRETE", "ROAD_WIDTHS", "Face", "MarkingStyle", "draw_roads", "is_detailed_way", "marking_style"]

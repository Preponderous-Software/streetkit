"""Buses on their real timetables: a GTFS static feed, clipped to an area, as a compact transit file."""

from .build import TransitData, build_transit
from .writer import MAGIC, read_summary, write_transit

__all__ = ["MAGIC", "TransitData", "build_transit", "read_summary", "write_transit"]

"""Old import path of the OSM model (core/osm_model.py) and of parsing OSM XML (adapters/osm_xml_file.py)."""

from __future__ import annotations

from pathlib import Path

from .adapters.osm_xml_file import parse as _parse
from .adapters.utm_projection import UtmProjection
from .core.osm_model import Feature, OsmData, assemble, join_ways  # noqa: F401


def parse(paths: list[Path], projection=None) -> OsmData:
    """OSM XML files into features in UTM 13N metres, unless another projection is given."""
    return _parse(paths, projection or UtmProjection(32613))

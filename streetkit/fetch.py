"""Downloads the raw data once. OSM downloads carry contributor metadata, so they stay out of git: `streetkit
sanitize` reduces them to data/raw/osm-sample.osm, and the build reads only that, offline."""

from __future__ import annotations

import json
import time
from pathlib import Path

from . import sources
from .adapters.osm_api import block_urls, relation_url
from .adapters.osm_xml_file import boundary_rings
from .adapters.overpass_street_names import OverpassStreetNames
from .adapters.usgs_3dep_dem import chunk_urls
from .core.area import Area
from .ports.elevation_fetcher import ElevationFetcher
from .ports.http import HttpClient

POLITE_DELAY_S = 1.1   # between calls to a public service


def fetch(area: Area, raw: Path, http: HttpClient, elevation: ElevationFetcher) -> None:
    """The area's OSM blocks and its DEM, with their URLs and hashes in raw/SOURCES.json."""
    raw.mkdir(parents=True, exist_ok=True)
    pinned = {}

    def save(name: str, url: str) -> None:
        path = raw / name
        if not path.exists():
            path.write_bytes(http.get(url))
            time.sleep(POLITE_DELAY_S)
        pinned[name] = sources.entry(path, url)

    for name, url in block_urls(area):
        save(name, url)
    dem, url = elevation.fetch(area, raw, raw / "elevation")
    pinned[dem.name] = sources.entry(dem, url)
    sources.write(raw / "SOURCES.json", pinned)


def fetch_street_names(area: Area, raw: Path, overpass: OverpassStreetNames) -> Path:
    """Writes street-names.csv: the id and name of each public road on the map, and nothing else about it."""
    rows, host = overpass.rows(area)
    path = sources.write_street_names(raw, rows)
    sources.record(raw, path, host)
    return path


def fetch_city(area: Area, raw: Path, pinned_path: Path, http: HttpClient) -> None:
    """The boundary, the regional extract and the DEM chunks. Writes their URLs and SHA-256 to `pinned_path`."""
    raw.mkdir(parents=True, exist_ok=True)
    pinned = json.loads(pinned_path.read_text()) if pinned_path.exists() else {}
    record = {}

    def save(name: str, url: str) -> Path:
        path = raw / name
        if not path.exists():
            http.download(url, path)
            time.sleep(POLITE_DELAY_S)
        entry = sources.entry(path, url)
        if name in pinned and pinned[name]["sha256"] != entry["sha256"]:
            raise SystemExit(f"{name} does not match {pinned_path}")
        record[name] = entry
        return path

    boundary = save("boundary.osm", relation_url(area.boundary_relation))
    save("region.osm.pbf", area.osm_extract)
    city = area.within(boundary_rings(boundary, area.projection))
    for name, url in chunk_urls(area, city.tiles()):
        save(name, url)
    pinned_path.parent.mkdir(parents=True, exist_ok=True)
    sources.write(pinned_path, record)

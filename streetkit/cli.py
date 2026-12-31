"""streetkit fetch | names | sanitize | verify | lidar | roofs | accuracy | build | export | transit

`export` writes the built tiles as glTF or 3D Tiles (docs/EXPORT.md); `transit` clips a GTFS feed to the area and writes
a transit file beside the tiles (docs/TRANSIT.md). An area whose area.json says `"roofs": "planes"` also gets its
building points from `lidar`, and `build` fits roofs to them (docs/ROOFS.md).

Run from a project folder holding area.json and data/: the defaults are relative to the working directory.

An area with a "boundary_relation" is a city: its tiles are the ones within "margin_m" of that OSM boundary, its
OpenStreetMap comes from the regional extract named in "osm_extract" (needs the `city` extra), and its raw data is too
large to commit, so `fetch` writes it to build/<name>-raw and pins URLs and hashes in city/SOURCES.json.

This is the composition root: it builds the adapters (OSM files, elevation from USGS, Copernicus or the Dutch AHN,
lidar from USGS or AHN as area.json's "elevation" and "lidar" choose, NAIP imagery, the projection, the streetkit tile
format) and hands them to the pure core and the use cases. Another data source or
output format is a new adapter chosen here."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import sources
from .adapters.ahn_elevation import AhnDem
from .adapters.ahn_lidar import AhnLidar
from .adapters.era_files import CHANGES_FILE, ERAS_FILE, write_changes, write_eras
from .adapters.copernicus_dem import CopernicusDem
from .adapters.naip_imagery import NaipImagery
from .adapters.ndsm_tiff import read_lidar
from .adapters.osm_pbf_extract import OsmPbfExtract, read_street_names
from .adapters.roof_points_file import read as read_roof_points, write as write_roof_points
from .adapters.osm_xml_file import OsmXmlFiles, boundary_rings, parse, sanitize
from .adapters.overpass_street_names import OverpassStreetNames
from .adapters.streetkit_tiles import StreetkitTiles
from .adapters.urllib_http import UrllibHttp
from .adapters.usgs_3dep_dem import Dem, Usgs3depFetcher
from .adapters.usgs_lidar import UsgsLidar
from .adapters.utm_projection import UtmProjection
from .build import build_all
from .core import cyclades, tropical
from .core.accuracy import measure
from .core.area import Area
from .core.context import load_overrides
from .core.eras import as_built_then, changes_between, survey_standings
from .core.lidar import FILE as LIDAR_FILE
from .core.roof_points import FILE as ROOF_POINTS_FILE, building_rings
from .core.roofs import FILE as ROOFS_FILE, load as load_roofs, sample_roofs
from .core.romanise import plain_names
from .core.streets import NAMED_WAYS, ROADS, load_names, load_places, manifest_lines, place_lines
from .export.__main__ import export
from .fetch import fetch, fetch_city, fetch_street_names
from .transit.build import build_transit
from .transit.writer import write_transit

ELEVATION = {"3dep": Usgs3depFetcher, "copernicus": CopernicusDem, "ahn": AhnDem}   # area.json "elevation"
LIDAR = {"usgs": UsgsLidar, "ahn": AhnLidar}                                         # area.json "lidar"
ROOT = Path.cwd()
BOX_MARGIN_M = 100.0   # roads and buildings that start just outside a city's tiles


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="streetkit")
    ap.add_argument("command", choices=["fetch", "names", "sanitize", "verify", "lidar", "roofs", "accuracy", "build", "export", "transit"])
    ap.add_argument("--area", type=Path, default=ROOT / "area.json")
    ap.add_argument("--raw", type=Path, default=None, help="default: data/raw, or build/<area>-raw for a city")
    ap.add_argument("--places", type=Path, default=ROOT / "data" / "landmarks.csv")
    ap.add_argument("--out", type=Path, default=None, help="default: build/tiles, or build/<area> for a city")
    ap.add_argument("--fetched", type=Path, default=ROOT / "build" / "fetched", help="full downloads, never committed")
    ap.add_argument("--sources", type=Path, default=ROOT / "city" / "SOURCES.json", help="a city's pinned downloads")
    ap.add_argument("--sample", type=int, default=1, help="write every Nth tile, to measure a large area")
    ap.add_argument("--resume", action="store_true", help="keep tiles already written, after an interrupted build")
    ap.add_argument("--format", choices=["gltf", "3dtiles"], help="export: the file format")
    ap.add_argument("--viewer", action="store_true", help="export: also write index.html, a CesiumJS viewer (3dtiles only)")
    ap.add_argument("--geoid-offset-m", type=float, help="export: metres from the tiles' NAVD88 heights to ellipsoid heights "
                    "(default: GEOID18 at the centre; 0 when the heights are already ellipsoidal)")
    ap.add_argument("--export-dir", type=Path, default=None, help="export: default build/export-<format>")
    ap.add_argument("--feed", type=Path, help="transit: a GTFS feed (.zip)")
    ap.add_argument("--transit-out", type=Path, default=None, help="transit: default <out>/area.transit")
    ap.add_argument("--workers", type=int, default=4, help="processes for a city's lidar, each about 2 GB of memory")
    args = ap.parse_args(argv)
    if args.command == "export" and not args.format:
        ap.error("export needs --format gltf or --format 3dtiles")
    if args.command == "export" and args.viewer and args.format != "3dtiles":
        ap.error("--viewer needs --format 3dtiles")
    if args.command == "transit" and not args.feed:
        ap.error("transit needs --feed <gtfs.zip>")
    area = Area.load(args.area, UtmProjection)
    city = area.boundary_relation != 0
    if city and area.roofs == "planes":
        ap.error('"roofs": "planes" is for single areas, not cities')
    args.raw = args.raw or (ROOT / "build" / f"{area.name}-raw" if city else ROOT / "data" / "raw")
    args.out = args.out or (ROOT / "build" / (area.name if city else "tiles"))
    commands = {"fetch": _fetch, "names": _names, "sanitize": _sanitize, "lidar": _lidar, "roofs": _roofs,
                "accuracy": _accuracy, "verify": _verify, "build": _build, "export": _export, "transit": _transit}
    return commands[args.command](args, area, city)


def _choose(registry: dict, name: str, what: str):
    if name not in registry:
        raise SystemExit(f'area.json: unknown {what} "{name}"; choose one of {sorted(registry)}')
    return registry[name](UrllibHttp())


def _only_us_cities(area) -> None:
    if (area.elevation, area.lidar) != ("3dep", "usgs"):
        raise SystemExit("a city is built from USGS 3DEP elevation and lidar only; use a square area elsewhere")


def _fetch(args, area, city) -> int:
    if city:
        _only_us_cities(area)
        fetch_city(area, args.raw, args.sources, UrllibHttp())
    else:
        fetch(area, args.fetched, UrllibHttp(), _choose(ELEVATION, area.elevation, "elevation"))
    return 0


def _names(args, area, city) -> int:
    if city:  # from the pinned extract: a whole city is too much to ask of the public Overpass servers
        print(f"wrote {sources.write_street_names(args.raw, read_street_names(args.raw / 'region.osm.pbf'))}")
    else:
        roads = NAMED_WAYS if area.style == "cyclades" else ROADS
        print(f"wrote {fetch_street_names(area, args.raw, OverpassStreetNames(UrllibHttp(), roads=roads))}")
    return 0


def _sanitize(args, area, city) -> int:
    out = args.raw / "osm-sample.osm"
    style = {"cyclades": cyclades, "tropical": tropical}.get(area.style)
    keep_node, keep_way = (style.keep_node, style.keep_way) if style else (None, None)
    print(sanitize(sorted(args.fetched.glob("osm-*.osm")), out, keep_node, keep_way))
    sources.record(args.raw, out)
    return 0


def _lidar(args, area, city) -> int:
    lidar = _choose(LIDAR, area.lidar, "lidar")
    if city:
        _only_us_cities(area)
        # Too large to commit, like the rest of a city's raw data: pinned by hash in the city's sources.
        city_area = area.within(boundary_rings(args.raw / "boundary.osm", area.projection))
        files = lidar.fetch_city(city_area, args.raw, args.fetched / "lidar", workers=args.workers)
        pinned = json.loads(args.sources.read_text()) if args.sources.exists() else {}
        for path, source in files:
            pinned[path.name] = sources.entry(path, source)
        sources.write(args.sources, pinned)
        print(f"wrote {len(files)} lidar squares to {args.raw}")
        return 0
    if area.eras:
        return _lidar_eras(args, area, lidar)
    survey = json.loads(args.area.read_text()).get("lidar_survey")
    path, source = lidar.fetch(area, args.raw, args.fetched / "lidar", survey)
    sources.record(args.raw, path, source)
    print(f"wrote {path}")
    if area.roofs == "planes":
        _roof_points(args, area, lidar, survey or lidar.find_survey(area.centre_lon, area.centre_lat))
    return 0


def _era_raw(args, era) -> Path:
    return args.raw / "eras" / era.name


def _lidar_eras(args, area, lidar) -> int:
    """One grid per era, each from the survey the era names, under raw/eras/<name>/."""
    if area.roofs == "planes":
        raise SystemExit('"eras" and "roofs": "planes" cannot be combined: the roof points come from one survey')
    if area.lidar != "usgs":
        raise SystemExit('"eras" are read from USGS surveys: "lidar" must be "usgs"')
    for era in area.eras:
        raw = _era_raw(args, era)
        raw.mkdir(parents=True, exist_ok=True)
        if not (raw / "SOURCES.json").exists():
            sources.write(raw / "SOURCES.json", {})
        path, source = lidar.fetch(area, raw, args.fetched / "lidar", era.survey)
        sources.record(raw, path, source)
        print(f"wrote {path}")
    return 0


def _roof_points(args, area, lidar, survey) -> None:
    rings = building_rings(parse([args.raw / "osm-sample.osm"], area.projection))
    points, source = lidar.building_points(rings, area.epsg, survey, args.fetched / "lidar")
    path = args.raw / ROOF_POINTS_FILE
    write_roof_points(path, points)
    sources.record(args.raw, path, source)
    print(f"wrote {path}: {len(points)} points over {len(rings)} footprints")


def _roofs(args, area, city) -> int:
    imagery = NaipImagery(UrllibHttp())
    image = imagery.image(area, args.fetched)
    osm = parse([args.raw / "osm-sample.osm"], area.projection)
    path = sample_roofs(area, osm, image, args.raw, read_lidar(args.raw / LIDAR_FILE))
    sources.record(args.raw, path, imagery.url)
    print(f"wrote {path}")
    return 0


def _accuracy(args, area, city) -> int:
    osm = parse([args.raw / "osm-sample.osm"], area.projection)
    for k, v in measure(osm, read_lidar(args.raw / LIDAR_FILE)).items():
        print(f"{k:28} {v}")
    return 0


def _verify(args, area, city) -> int:
    bad = sources.verify_city(args.raw, args.sources) if city else sources.verify(args.raw)
    print("raw data OK" if not bad else f"mismatch: {bad}")
    return 1 if bad else 0


def _build(args, area, city) -> int:
    if city:
        area = area.within(boundary_rings(args.raw / "boundary.osm", area.projection))
        map_source = OsmPbfExtract(args.raw / "region.osm.pbf", area.projection)
        dem = Dem(*sorted(args.raw.glob("dem-*.tif")))
    else:
        map_source = OsmXmlFiles(sorted(args.raw.glob("osm-*.osm")), area.projection)
        dem = Dem(args.raw / ELEVATION[area.elevation].file)
    west, south, east, north = area.bounds()
    lon0, lat0 = area.projection.to_lonlat(west - BOX_MARGIN_M, south - BOX_MARGIN_M)
    lon1, lat1 = area.projection.to_lonlat(east + BOX_MARGIN_M, north + BOX_MARGIN_M)
    osm = map_source.load((lon0, lat0, lon1, lat1))
    names = args.raw / "street-names.csv"
    island = area.style == "cyclades"   # its names are Greek, and its lanes and steps have them as much as its roads
    streets = []
    if names.exists():
        streets = manifest_lines(area, osm, plain_names(load_names(names)), NAMED_WAYS) if island else \
            manifest_lines(area, osm, load_names(names))
    streets += place_lines(area, load_places(args.places)) if args.places.exists() else []
    if area.eras:
        return _build_eras(args, area, osm, dem, streets)
    grids = sorted(args.raw.glob("lidar-*-*.tif")) if city else [args.raw / LIDAR_FILE]
    grids = [g for g in grids if g.exists()]
    lidar = read_lidar(*grids) if grids else None
    roof_points = read_roof_points(args.raw / ROOF_POINTS_FILE) if area.roofs == "planes" else None
    summary = build_all(area, osm, dem, StreetkitTiles(args.out), streets, lidar=lidar,
                        roof_colours=load_roofs(args.raw / ROOFS_FILE),
                        overrides=load_overrides(args.places.parent / "building-overrides.csv"), roof_points=roof_points,
                        sample=args.sample, resume=args.resume, quiet=not city)
    print(f"wrote {args.out}: {summary}")
    return 0


def _build_eras(args, area, osm, dem, streets) -> int:
    """One tile set per era under <out>/eras/<name>/, each with only the buildings its survey saw, and the changes from
    each era to the next in <out>/changes.txt."""
    if args.out.exists() and (args.out / "manifest.txt").exists():
        print(f"note: {args.out} also holds a build without eras; the era sets are in {args.out / 'eras'}")
    overrides = load_overrides(args.places.parent / "building-overrides.csv")
    roof_colours = load_roofs(args.raw / ROOFS_FILE)
    standings = []
    for era in area.eras:
        lidar = read_lidar(_era_raw(args, era) / LIDAR_FILE)
        then = survey_standings(osm, lidar)
        summary = build_all(area, as_built_then(osm, then), dem, StreetkitTiles(args.out / "eras" / era.name), streets,
                            lidar=lidar, roof_colours=roof_colours, overrides=overrides, sample=args.sample,
                            resume=args.resume)
        print(f"era {era.name}: {summary}")
        standings.append((era.name, then))
    changes = [c for before, after in zip(standings, standings[1:]) for c in changes_between(osm, before, after)]
    write_eras(args.out / ERAS_FILE, [(name, f"eras/{name}") for name, _ in standings])
    write_changes(args.out / CHANGES_FILE, changes)
    print(f"wrote {args.out}: {len(area.eras)} eras, {len(changes)} changes")
    return 0


def _export(args, area, city) -> int:
    out = args.export_dir or ROOT / "build" / f"export-{args.format}"
    export(args.out, out, args.format, args.viewer, args.geoid_offset_m)
    print(f"wrote {out}")
    return 0


def _transit(args, area, city) -> int:
    path = args.transit_out or args.out / "area.transit"
    data = build_transit(args.feed, area)
    write_transit(data, path)
    print(f"{len(data.routes)} routes, {len(data.shapes)} shapes, {len(data.trips)} trips -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

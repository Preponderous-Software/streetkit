"""Builds an area's tiles: plans them (core/tiles.py) and hands them to a tile sink, in forked workers when there are many."""

from __future__ import annotations

import multiprocessing
import os
import time

from .core.area import Area
from .core.osm_model import OsmData
from .core.tiles import build_overview, build_tiles, painted_areas
from .ports.tile_sink import TileSink

_shared = {}


def _write_one(key) -> tuple:
    s = _shared
    return s["sink"].write_tile(s["area"], s["tiles"][key], s["painted"], s["dem"], s["datum"], s["resume"])


def _say(start: float, text: str) -> None:
    print(f"[{time.time() - start:6.0f} s] {text}", flush=True)


def build_all(area: Area, osm: OsmData, dem, sink: TileSink, streets: list = (), lidar=None, roof_colours=None,
              overrides=None, roof_points=None, sample: int = 1, resume: bool = False, quiet: bool = True) -> dict:
    """Every tile, or every `sample`th to measure a large area. `resume` keeps the tile files already written. An
    area with an overview cell also gets overview.bin, the whole area at low resolution."""
    start = time.time()
    say = (lambda text: None) if quiet else (lambda text: _say(start, text))
    stats = {}
    tiles, datum = build_tiles(area, osm, dem, lidar, roof_colours, stats, overrides, roof_points)
    say(f"planned {sum(len(t.footprints) for t in tiles.values())} buildings in {len(tiles)} tiles")
    painted = painted_areas(osm, area.terrain)
    _shared.update(sink=sink, area=area, tiles=tiles, painted=painted, dem=dem, datum=datum, resume=resume)
    keys = sorted(tiles)[::sample]
    # Forked workers share the parsed data; there is no fork on Windows, and a small area does not need it.
    workers = min(os.cpu_count() or 1, 16) if len(keys) > 32 and hasattr(os, "fork") else 1
    if workers > 1:
        with multiprocessing.get_context("fork").Pool(workers) as pool:
            written = []
            for result in pool.imap_unordered(_write_one, keys, chunksize=4):
                written.append(result)
                if len(written) % 50 == 0:
                    say(f"{len(written)} of {len(keys)} tiles")
    else:
        written = [_write_one(k) for k in keys]
    sizes = {k: (size, digest) for k, size, digest in written}
    name, overview_bytes = "", 0
    if area.overview_cell > 0:
        name, overview_bytes = sink.write_overview(build_overview(area, osm, painted, dem, datum))
        say("overview written")
    sink.write_manifest(area, datum, sizes, streets, name)
    return {"tiles": len(tiles), "written": len(sizes), "buildings": sum(len(t.footprints) for t in tiles.values()),
            "trees": sum(len(t.trees) for t in tiles.values()), "bytes": sum(size for size, _ in sizes.values()),
            "overview_bytes": overview_bytes, **stats}

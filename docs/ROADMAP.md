# Roadmap

streetkit's aim is to make it easy to build a walkable, streamable, accurate world from open data for any place
on Earth, and to export that world to any engine. A new world should take an `area.json` and a short `main.cpp`.

This page lists the work in the order it is planned. Each phase builds on the one before it. When a phase lands,
its line here gets a link to the pull request.

## Where streetkit stands

- **Data.** OpenStreetMap (an API bbox or a regional `.osm.pbf` extract), USGS 3DEP 1 m elevation and USGS
  airborne lidar. Builds run offline from committed or hash-pinned raw data.
- **Buildings.** Footprints are measured against a 1 m lidar height grid, with flat, gabled and hipped roofs fitted
  over rectangles. Stepped roofs and steeples are detected. `streetkit accuracy` scores the result against the same
  lidar.
- **Scale.** One city (Fort Collins: 889 tiles, about 72,000 buildings, 951 MB) in 500 m tiles over a single coarse
  overview.
- **Runtime.** C++ for Strata: tile streaming with a per-frame upload budget, a walker (walking, flying, cycling) and
  views for signs, places and night lights.
- **Used by** Old Town Walk and Ponderosa.

## P0: Consolidate

- The parts the games share move into streetkit's C++ as an app layer (`include/streetkit/app/`): script runner,
  tile reader, settings store, gamepad, UI scale, load pacing, street search. A feature written once then reaches
  every game.
- Every game built on streetkit uses current streetkit, with no copies of its pipeline.

## P1: Ports and adapters

- A pure core (geometry, buildings, roofs, trees, streets, the tile grid) with every outside dependency behind a
  port. That covers map, elevation, point cloud, imagery, projection, HTTP and the tile sink: one file per port and
  one per adapter. Fakes let every algorithm be tested offline.
- The guard: Old Town Walk's tiles must come out byte for byte the same before and after.
- The area owns its projection. Its UTM zone comes from its centre unless `epsg` is given, so streetkit is no
  longer limited to UTM zone 13N.

## P2: Anywhere on Earth

Done so far: Copernicus GLO-30 and Dutch AHN adapters, the Delft reference world (`examples/delft`) and the 3DBAG
benchmark ([BENCHMARK.md](BENCHMARK.md)). Overture buildings, WorldCover and the other national lidar remain.

- Global fallbacks:
  - Copernicus GLO-30 elevation
  - Overture Maps buildings, for heights where OSM has no tags
  - ESA WorldCover land cover, for ground colour
- National lidar adapters wherever the data is open: Dutch AHN, French LiDAR HD, the UK Environment Agency and
  Denmark's DHM.
- Three reference worlds built in CI: a Colorado town, a Dutch town and one more.
- **A benchmark with ground truth.** The Dutch 3DBAG provides LOD2 models of every building in the Netherlands.
  Comparing streetkit's buildings with 3DBAG, rather than with the lidar they were fitted to, measures how true
  the shapes are.

## P3: Scale (city → county → state)

- Tile format v2 ([TILES-v2.md](TILES-v2.md)); the client side, with levels of detail, has **landed**
  ([#14](https://github.com/Preponderous-Software/streetkit/pull/14)):
  - a quadtree of levels of detail, so coarser tiles cover far land and the single overview is no longer needed;
  - content-addressed tile files, so an update ships only the tiles that changed;
  - a manifest split by quadrant, so a client reads only what it needs.
- Streaming over HTTP with immutable caching, so a browser can walk a whole city without downloading it first. Done as
  `HttpTileSource` and `StreamV2` (`stream_v2.h`), with whole-file zstd; frustum culling and the night meshes are in
  too; next, a game that uses them (a city in the browser).
- A county build, then the three-county region, then Colorado. The spike measured 8.25 MB/km² at full detail, so
  only towns and cities can be kept at full detail; open land lives in the coarse levels.

## P4: Fidelity

- Roofs fitted to the lidar points themselves, not the 1 m grid. Planes are found with RANSAC and joined into
  roof graphs, which covers mansards, dormers, domes and roofs with several parts. This is classical geometry,
  not a trained model. **Landed:** the reconstruction ([#13](https://github.com/Preponderous-Software/streetkit/pull/13)),
  and in the build behind `"roofs": "planes"` ([#17](https://github.com/Preponderous-Software/streetkit/pull/17)).
- Roads with real lanes, sidewalks, crosswalks, markings and kerbs from OSM tags. Bridges and tunnels come from
  `layer` and `bridge`/`tunnel`. Done, opt-in with `"roads": "detailed"` in `area.json` (see ROADS.md); lane
  arrows, bike lanes, medians and traffic lights are still to do.
- Facades from a small rule grammar keyed by building type, age (`start_date`) and material.
- Street furniture from OSM (lamps, hydrants, benches, signals). Vegetation from the lidar's classes.

## P5: Exporters

- glTF 2.0 and OGC 3D Tiles 1.1, so a streetkit world opens in CesiumJS, Unreal, Unity, Godot or Blender.
  **Landed:** [#10](https://github.com/Preponderous-Software/streetkit/pull/10), and `streetkit export`
  ([#17](https://github.com/Preponderous-Software/streetkit/pull/17)).
- Voxels for block games (Sponge schematics and numpy).
  **Landed:** [#19](https://github.com/Preponderous-Software/streetkit/pull/19), `streetkit export --format voxels`.

## P6: A living world

- **Eras.** Each lidar survey and each OSM history date is a snapshot. A time slider moves between them, and new
  buildings can be found by comparing surveys.
- **Transit.** Real buses and trains from GTFS timetables, moving on the OSM network. **Landed (buses):**
  [#9](https://github.com/Preponderous-Software/streetkit/pull/9), and `streetkit transit`
  ([#17](https://github.com/Preponderous-Software/streetkit/pull/17)).
- **Sun, sky and lights.** These follow the real date and time at the area's position.
- **Privacy policies.** An area can declare places to omit, simplify or leave unmarked. The rule is then enforced
  by the build instead of by care.

## Principles

- Open data only, with its terms in each game's NOTICE. Aerial imagery may be sampled for colour, but is never
  draped or kept.
- Reproducible builds: raw data is pinned by hash, and the same inputs give byte-identical tiles.
- Behaviour-preserving refactors are proven by golden outputs, not by inspection.

# streetkit

Walkable 3D towns from open data. streetkit turns OpenStreetMap, USGS elevation and USGS airborne lidar into
streamed tiles, and gives a game the C++ to load them, walk, ride and fly through them, and draw them with
[Strata](https://github.com/Preponderous-Software/strata).

It was taken out of [Old Town Walk](https://github.com/dmccoystephenson/old-town-walk), which is built on it, and
the city features came from [Ponderosa](https://github.com/Preponderous-Software/ponderosa), which maps all of Fort
Collins.

| | |
|---|---|
| ![Old Town Square at night in the holiday season: a decorated tree, wrapped street trees and lit eaves](docs/images/hero-holiday-lights.jpg) | ![A Transfort bus on its real timetable on Mountain Avenue](docs/images/hero-bus.jpg) |
| ![The Flatirons above Boulder: sandstone slabs from lidar, conifers and trails](docs/images/hero-flatirons.jpg) | ![Garden of the Gods: red sandstone fins on dry foothills grassland](docs/images/hero-garden-of-the-gods.jpg) |

_Old Town Fort Collins at Christmas, a bus on its timetable, the Flatirons and Garden of the Gods: all built from
OpenStreetMap, USGS elevation and USGS lidar._

## What it does

- **Data, offline.** `streetkit fetch` downloads OpenStreetMap and the USGS 3DEP elevation for an area, and
  `streetkit sanitize` keeps only geometry and the tags the build reads, so the committed sample carries no contributor
  names or business details. `streetkit build` then works from committed files alone, checked by hash with
  `streetkit verify`.
- **Buildings measured from lidar.** `streetkit lidar` finds the newest USGS lidar survey over the area, reads its
  point tiles and grids them to one metre. Each footprint's eave and roof are read from that grid: flat, gabled and
  hipped roofs are fitted over the rectangles that cover the footprint, stepped flat roofs and steeples are found, and
  footprints the survey did not see fall back on their OSM tags. `streetkit accuracy` reports how close the drawn roofs
  are to the survey.
- **Walls and colours.** Windows by storey, shop fronts on commercial streets, parapets and cornices. Roof colours can
  be sampled from aerial imagery (`streetkit roofs`), one colour a building, with the imagery itself never kept.
- **Trees** from the lidar, at their measured height and crown width. A tree is a ball of leaves, or a cone when OSM's
  `leaf_type` says needles or the area is a mountain (docs/MOUNTAINS.md).
- **Whole cities.** An area can name an OpenStreetMap boundary instead of a square: its tiles are the ones within a
  margin of it, its map comes from a dated regional `.osm.pbf` extract (the `city` extra), its elevation is fetched
  in 5 km pieces and joined, and its raw data is pinned by URL and hash in `city/SOURCES.json` instead of committed.
  Builds use every core, can write one tile in N to measure, and resume after an interruption. A city's lidar is
  gridded in 5 km squares (`streetkit lidar` on a city area) from every USGS survey over each square, the newest
  wherever it saw anything, and pinned by hash with the rest of its raw data.
- **An overview.** With `overview_cell_m`, the whole area is also written at low resolution, and the C++ draws it as
  Strata's terrain under the tiles, so flight sees land all the way to the horizon.
- **Mountains.** With `"terrain": "mountain"`, ground steeper than about 30 degrees turns to sandstone (varied a little
  by noise and height, the same in every tile), and OSM `natural=bare_rock`, `scree` and `cliff` are painted as rock
  (docs/MOUNTAINS.md). Trails become dirt lines by kind and `sac_scale`, and trees default to conifers. Without it,
  nothing changes.
- **A Cycladic island.** With `"style": "cyclades"`, buildings are whitewashed blocks with flat or barrel-vaulted roofs
  and small blue doors and windows, houses on a slope step down it on whitewashed ledges, churches carry blue domes and
  bell gables, windmills get their sails, lanes are paved, ground at sea level is sea, and a steep face is banded
  volcanic rock. It needs no lidar: use `"elevation": "copernicus"`, `"terrain": "mountain"` and
  `"ground": "dry"`. Without it, nothing changes (docs/CYCLADES.md).
- **A tropical coast.** With `"style": "tropical"`, the sea goes from turquoise shallows to deep blue over a sandy beach, coconut
  palms and broad green trees stand in watered lawns and golf courses, the slopes behind are dry gold, and hotels are pale with a
  balcony on every storey. The shallows are painted by distance, not surveyed. Without it, nothing changes (docs/TROPICAL.md).
- **Eras.** With `"eras"` (a name and a lidar survey each), the area is built once per survey, with the buildings and
  heights that survey saw, and a list of what was built, torn down or changed between them; the C++ switches eras and
  can mark the changes (docs/ERAS.md). Without it, nothing changes.
- **Detailed roads.** With `"roads": "detailed"`, roads get lanes, centre and edge lines, zebra crossings, stop lines,
  pavements with kerbs, junction polygons and bridges, from their OSM tags (docs/ROADS.md).
- **Tiles.** A grid of squares in the area's own UTM zone (taken from its centre, or "epsg" in `area.json`), each tile
  self-contained, with a manifest listing every tile by size and hash. The format is documented at the top of
  `streetkit/adapters/streetkit_tiles.py` and read by `src/tile.cpp`.
- **C++.** `include/streetkit/`: the tile and manifest reader, which tiles to stream, a walker that walks, jumps, flies
  and rides a bike, and views for street signs, named places, night lights, the bike's handlebars and the weather.
- **Seasons and weather.** `weather.h`, `atmosphere.h`, `weather_view.h`: from the date (or a chosen season) the trees turn
  and drop their leaves and the grass dries; a weather (clear, overcast, rain, snow, fog, by the date's odds or chosen)
  whitens ground and roofs, dims the sun, brings the haze in, and drops rain or snow around the viewer. No weather
  service is asked; the same date has the same sky. `Stream::setConditions` paints, `WeatherView` draws.

  | Autumn | Winter | Snow at night |
  |---|---|---|
  | ![Autumn street trees](docs/images/weather-autumn.jpg) | ![Bare winter trees](docs/images/weather-winter-bare.jpg) | ![Snow falling under the street lamps](docs/images/weather-snow-night.jpg) |

- **Christmas lights.** `holiday_lights.h`: from late November to early January, at dusk and night, warm-white bulb
  strings along the eaves near a town centre, wraps up the street trees and a decorated tree with a star, all batched
  into one mesh a tile.

  ![A street in the holiday season: wrapped trees and lit eaves on a snowy night](docs/images/holiday-street.jpg)

- **An app layer.** `include/streetkit/app/` (`namespace streetkit::app`): what a game's app shell shares with the next
  one. Scripted input for tests (`script.h`), the controller (`gamepad.h`, `gamepad_sdl.h`), text size and wrapping
  (`ui_metrics.h`), the saved view settings every game has (`view_settings.h`), the tile reader thread
  (`tile_reader.h`) and the load pacer (`load_pacer.h`). A game adds its screens and a short `main()`.

## Using it

A game keeps its area and data and calls streetkit for the rest.

```
my-game/
  area.json        # {"name", "centre_lat", "centre_lon", "tile_size_m", "tiles_across", "cell_m"}, and optionally
                   # "overview_cell_m", "lidar_survey", "roofs" ("grid", the default, or "planes"), "roads",
                   # "marking_style", "terrain", "ground", "style", "names", or for a city "boundary_relation", "margin_m", "osm_extract"
  data/raw/        # what `streetkit fetch | sanitize | lidar | roofs` write, committed with SOURCES.json
  data/landmarks.csv, data/building-overrides.csv   # optional
```

Python, from the game's folder (needs [uv](https://docs.astral.sh/uv/) and Python 3.12):

```sh
uv add "streetkit @ git+https://github.com/Preponderous-Software/streetkit@<commit>"
uv run streetkit verify
uv run streetkit build          # -> build/tiles
```

For a city, add the `city` extra: `uv run --extra city streetkit fetch --area city.json`, then `verify` and `build`
(to `build/<name>`, with `--resume` after an interruption and `--sample N` to try one tile in N). A city build forks
one worker per CPU, up to 16, and needs about 10 GB at its peak with 5 workers; on a shared or smaller machine set
`STREETKIT_WORKERS=4` (or fewer) to cap them. `taskset` limits them too.

C++, with CMake 3.24 or newer:

```cmake
FetchContent_Declare(streetkit GIT_REPOSITORY https://github.com/Preponderous-Software/streetkit.git GIT_TAG <commit>)
FetchContent_MakeAvailable(streetkit)
target_link_libraries(my-game PRIVATE streetkit::streetkit strata::static)
```

`tile_stream.h` and the `*_view.h` headers draw with Strata, so the game provides `strata::static`; the rest needs no
GPU (`tile_reader.h` needs Strata's headers and a thread library; `gamepad_sdl.h` needs SDL3's). Everything is in
`namespace streetkit`, and the app layer in `streetkit::app`.

More commands, all from the game's folder:

```sh
uv run streetkit export --format 3dtiles --viewer     # build/tiles -> build/export-3dtiles, glTF 2.0 or OGC 3D Tiles 1.1
uv run streetkit transit --feed transfort_gtfs.zip    # buses on their GTFS timetables -> build/tiles/area.transit
uv run --group lidar streetkit lidar                  # with "roofs": "planes", also keeps the building points
```

- `export` takes `--format gltf|3dtiles`, `--viewer` (a CesiumJS page, 3D Tiles only), `--geoid-offset-m` and
  `--export-dir`; see [docs/EXPORT.md](docs/EXPORT.md). `python -m streetkit.export` still works.
- `transit` clips a GTFS feed to the area; see [docs/TRANSIT.md](docs/TRANSIT.md). `python -m streetkit.transit` still works.
- `"roofs": "planes"` in area.json makes `lidar` keep the lidar points over building footprints
  (`data/raw/lidar-roofs.bin`, pinned in SOURCES.json) and `build` fit each roof to them where that beats the grid
  roof; see [docs/ROOFS.md](docs/ROOFS.md). Without it, a build is the same as before.

## How the code is laid out

`streetkit/core/` is pure logic (geometry, building and roof planning, trees, streets, the tile grid and tile planning),
`streetkit/ports/` says what it needs from the outside, `streetkit/adapters/` holds one implementation per file (OSM
files and API, USGS elevation and lidar, NAIP, pyproj, urllib, the tile format), and `streetkit/cli.py` wires them
together. See `docs/ARCHITECTURE.md`. The older module paths (`streetkit.osm`, `streetkit.geo`, ...) still import.

## Building and testing it

```sh
uv run pytest -q
uv run python tests/make_fixture.py build/fixture     # a tiny tile set for the C++ tests
cmake -S . -B build && cmake --build build -j4 && ctest --test-dir build
```

## Where it is going

[docs/ROADMAP.md](docs/ROADMAP.md) lists the planned work: ports and adapters, any place on Earth, levels of detail for
whole regions ([docs/TILES-v2.md](docs/TILES-v2.md)), finer roofs and roads, exporters, and a living world.

## Limits

- Data sources are the OSM API or a regional extract, USGS 3DEP elevation, USGS lidar and NAIP imagery, so builds
  are limited to what those cover (the United States for elevation, lidar and roof colours). Other sources are new
  adapters; see `docs/ARCHITECTURE.md`.
- Zones are not widened where Norway and Svalbard bend them, and an area is one projected CRS, so it should not
  straddle a zone edge by much.
- Lidar must be on the USGS open bucket, and a survey older than a building cannot see it.
- Roofs are flat, gabled or hipped over rectangles; mansards, domes and curved roofs are not modelled.

## License

MIT (see `LICENSE`). The data a game builds with has its own terms: OpenStreetMap is under the ODbL, and USGS and
USDA NAIP data are in the public domain with attribution requested.

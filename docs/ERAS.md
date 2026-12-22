# Eras: one place, several surveys

`"eras"` in `area.json` builds the same place once for each lidar survey, so a game can let the player switch years and see
what was built or torn down. Without `eras` nothing here runs and the output is byte for byte what it was.

| 2013 survey | 2020 survey |
|---|---|
| ![Boulder Junction as the 2013 lidar saw it](images/eras-2013.jpg) | ![The same spot as the 2020 lidar saw it](images/eras-2020.jpg) |

![A building that changed between the surveys, highlighted](images/eras-changes.jpg)

```json
{"name": "boulder-junction", "centre_lat": 40.02, "centre_lon": -105.2545, "tile_size_m": 250, "tiles_across": 4, "cell_m": 2,
 "eras": [{"name": "2013", "lidar_survey": "USGS_LPC_CO_SoPlatteRiver_Lot5_2013_LAS_2015"},
          {"name": "2020", "lidar_survey": "CO_DRCOG_1_2020"}]}
```

An era's name is letters, digits, `-` and `_` (it is a folder and a file name); the list is oldest first and needs at least
two. `"eras"` cannot be combined with `"roofs": "planes"` (the roof points come from one survey) or with a city.

## What is built

| step | with eras |
|---|---|
| `streetkit lidar` | one grid per era, `data/raw/eras/<name>/lidar-ndsm.tif`, from the survey the era names (used as given; no fallback) |
| `streetkit build` | one v1 tile set per era, `build/tiles/eras/<name>/`, plus `build/tiles/eras.txt` and `build/tiles/changes.txt` |
| `python -m streetkit.tiles_v2 build/tiles OUT` | one content store for all eras: a root manifest per era (`manifest2-<name>.txt`), `eras.txt`, `changes.txt`, and `manifest2.txt` as the newest era's, for a client that knows nothing of eras |

Elevation, roads, paths, ground paint and street names are the same in every era (the terrain is the one DEM; OSM is
current). What differs per era is what the survey saw: the **buildings**, their **heights and roofs**, and the **trees**
found in the lidar.

## The method, and what it cannot do

OpenStreetMap has today's map only, so an era's buildings are today's footprints, each read against that era's survey:

- The survey's cells inside the footprint are taken, those under a tree (split returns) left out. If fewer than 4 cells
  remain, or the clear ones are under 30% of the footprint, the survey cannot judge it and the footprint is kept as in a
  build without eras.
- If the 90th percentile of the clear cells' heights is under 2 m, the survey saw bare ground (a lawn, a car park, low
  clutter): the building is **left out of that era's tiles**, along with any `building:part` drawn inside it. Otherwise it
  is drawn as usual, with its walls and roof fitted to that survey's heights.

Limits, plainly:

- A building **demolished before today** is in no era unless it is still in OSM. Lidar structures with no OSM footprint
  are not drawn (that would need footprints from the point cloud).
- A footprint mapped today but **bare in the later survey** reads as "gone": either OSM is stale, or the building went in
  between. The method cannot tell which.
- A building that was **under construction** at a survey is drawn at the height the survey saw, which may be a few
  storeys short of the finished one; it appears as "taller" in the change list.
- A tree-covered roof, a flight that missed the ground there, or a footprint under 4 cells is "unknown" and is never listed
  as a change.
- The two surveys differ in point density (2013: a few points per m2; 2020: about 30), in season and in ground
  classification, so heights agree to about a metre on a roof and a tree's top much less. A change of under 2.5 m is not
  reported.
- Trees come from the lidar, so they differ between eras everywhere; a tile with trees is never shared between eras.
  Terrain-only tiles are (see below).

## The change list

`changes.txt` has one line per footprint that changed from an era to the next one:

```
streetkit-changes 1
change <kind> <osm id> <from era> <to era> <roof before> <roof after> <points> <east north>*
```

`kind` is `new` (bare, then built), `gone` (built, then bare), `taller` or `lower` (a roof 2.5 m or more higher or lower).
Roofs are metres above the ground, `-` where the footprint was bare. The ring is in projected metres, like the `start`
line of the manifest, so a game places it the way it places the start.

## Client

- v1: each era is its own folder with its own manifest; a game opens the era's folder with `Stream` (a new `Stream`, or
  `restart` after changing the source).
- v2: `include/streetkit/eras.h` reads `eras.txt`, `changes.txt` and an era's root manifest (`Blob::Eras`, `Blob::Changes`,
  `Blob::Era` of `tile_source.h`, which every source already serves, over a directory or HTTP). `StreamV2::switchEra(root)`
  drops what the stream holds and plans again from the top tile of the other era.
- Tiles are named by the hash of their bytes (docs/TILES-v2.md), so a tile that is the same in two eras is one file in the
  store and one cache entry in the browser. `switchEra` does not keep resident tiles; what it saves is the download, not the
  upload. A flat or wild area with few trees shares most tiles; a town with lidar trees shares few (Boulder Junction, 1 km
  square: none at level 0).
- `include/streetkit/app/change_highlight.h` turns the changes of one step into Strata render items: a column over each
  changed footprint, as wide as it, green for new, red for gone, amber for taller, blue for lower.

## Verification

`tests/make_eras_fixture.py` builds the fixture map twice, with a block bare in one survey and a roof in the other. The
Python tests (`tests/python/test_eras.py`) check the footprint reading, the change kinds, the files and the shared tiles;
`tests/cpp/test_eras.cpp` reads the v2 store as a client would, and `test_stream_v2` switches eras on a real stream.

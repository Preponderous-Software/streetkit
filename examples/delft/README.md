# Delft old town

A 1 km by 1 km streetkit world (2 by 2 tiles of 500 m) over the old town of Delft, built entirely from
open data outside the United States: OpenStreetMap, the Dutch AHN4 lidar and terrain model, in UTM zone 31N.

```sh
./build.sh          # fetch, sanitise, grid the lidar, build: build/tiles
uv run python ../../tools/bench_3dbag.py --area area.json --raw data/raw --tiles build/tiles
```

Nothing but the recipe is committed. `SOURCES.json` pins every download by SHA-256, and `streetkit verify --raw
data/raw` checks it. OpenStreetMap changes daily, so a fresh fetch's `osm-sample.osm` will not match the pinned hash;
the lidar and terrain grids come from frozen surveys and do match. See [../../docs/BENCHMARK.md](../../docs/BENCHMARK.md)
for how close the buildings come to 3DBAG, and [NOTICE](NOTICE) for the data terms.

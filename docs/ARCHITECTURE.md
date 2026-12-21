# Architecture

streetkit is a pure core with ports and adapters around it. The core never touches the network, a file format or a
projection library; it gets what it needs through ports, and `cli.py` chooses the adapters.

```
                        cli.py  (composition root: builds adapters, passes them in)
                           |
        fetch.py, build.py, sources.py        use cases: download once, plan and write tiles, pin hashes
                           |
   +-----------------------+------------------------+
   |                  core/  (pure)                 |
   |  area (grid, CRS)  osm_model  mesh  buildings  |
   |  context  trees  streets  lidar (grid)  roofs  |
   |  tiles (planning, overview)  lod  tile_tree    |
   |  accuracy                                      |
   +-----------------------+------------------------+
                           |  depends only on
                    ports/ (typing.Protocol, one per file)
   map_source  elevation_source  point_cloud_source  imagery_source
   projection  http  tile_sink
                           ^  implemented by
                    adapters/ (one per file)
   osm_api  osm_xml_file  osm_pbf_extract  overpass_street_names
   usgs_3dep_dem  usgs_lidar  ndsm_tiff  naip_imagery
   utm_projection  urllib_http  streetkit_tiles  streetkit_tiles_v2
```

## The ports

| Port | What the core asks | Adapters today |
| --- | --- | --- |
| `MapSource` | `load(box)`: OSM features for a lon/lat box | `OsmXmlFiles`, `OsmPbfExtract` (`osm_api` plans the OSM API calls) |
| `ElevationSource` | `height(east, north)` and `spacing` | `usgs_3dep_dem.Dem` (GeoTIFFs) |
| `PointCloudSource` | `find_survey`, `fetch` / `fetch_city`: grid a survey's points; `building_points`: the points over footprints | `UsgsLidar`; the grid file is `ndsm_tiff`, the points file is `roof_points_file` |
| `ImagerySource` | `image(area, cache)`: RGB pixels for roof colours | `NaipImagery` |
| `Projection` | `to_projected`, `to_lonlat`, `epsg` | `UtmProjection` (pyproj) |
| `HttpClient` | `get`, `download` with retries and a User-Agent | `UrllibHttp` |
| `TileSink` | `write_tile`, `write_overview`, `write_manifest` | `StreetkitTiles`, `StreetkitTilesV2` (the pyramid of [TILES-v2.md](TILES-v2.md), by way of `python -m streetkit.tiles_v2`) |

The area owns its projection: `Area.epsg` is `area.json`'s `"epsg"` or the UTM zone of the centre, and `Area.projection`
is built from it by the composition root (`Area.load(path, UtmProjection)`). Nothing in the core names a zone.

## Adding an adapter

1. Pick the port and read its Protocol in `streetkit/ports/`.
2. Add one file in `streetkit/adapters/` with a class that implements it. Take anything it needs from outside (an
   `HttpClient`, a path) in `__init__`; do not import another adapter if a port will do.
3. Choose it in `cli.py`, the only place adapters are built.
4. Test it against the port with in-memory fakes, as `tests/python/test_ports.py` does for a whole build: a fake
   `MapSource`, a fake `ElevationSource` and a `TileSink` that keeps tiles in a dict need no network and no files.

Examples: a Copernicus DEM is a second `ElevationSource`; Dutch AHN lidar is a second `PointCloudSource` that writes the
same nDSM grid; Overture buildings are a `MapSource` that returns `OsmData`; a different tile format is a `TileSink`.

## Old import paths

`streetkit.osm`, `.geo`, `.streets`, `.tiles`, `.lidar`, `.buildings`, `.context`, `.mesh`, `.trees` and `.sanitize`
forward to the new places for projects that already import them. `streetkit.geo.Area` keeps the old behaviour of
UTM 13N unless given an epsg.

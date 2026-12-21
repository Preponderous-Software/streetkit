# Exporting tiles to glTF and 3D Tiles

streetkit's own tile files feed Strata. The exporter turns a built tile set into files other tools read:

- **glTF 2.0 binary** (`.glb`), one per tile, for Blender, three.js, Unity, Unreal, Godot and the like.
- **OGC 3D Tiles 1.1**, a `tileset.json` over those `.glb` files, placed on the Earth for CesiumJS and other 3D Tiles viewers.

```sh
uv run python -m streetkit.export build/tiles out/ --format gltf        # out/<ix>_<iy>.glb
uv run python -m streetkit.export build/tiles out/ --format 3dtiles --viewer
cd out && python -m http.server 8000    # then open http://localhost:8000/
```

`--viewer` writes `index.html`, a page that loads `tileset.json` in CesiumJS from a CDN. It needs no Cesium Ion token:
the globe is a bare ellipsoid with no imagery or terrain, so only the tiles are drawn. A server is needed because the
page fetches `tileset.json`. Both tile layouts (`OTWTILE1` and Ponderosa's `PDRTILE1`) are read.

## What is in a `.glb`

One node per mesh, each with `extras.kind`:

| node | content |
| --- | --- |
| `terrain` | the height grid as two triangles per cell, per-vertex colours from the ground paint, normals from the grid (the border row keeps neighbouring tiles seamless) |
| `buildings`, `roads`, `paths` | the tile's meshes as built, with their normals and vertex colours |
| `trees` | every tree merged into one mesh: a four-sided trunk and a six-sided crown, scaled by the tree's height and crown radius |

Colours are `COLOR_0` (normalised u16, linear). Sources are sRGB bytes, decoded with the same power 2.2 the C++ viewer
uses. One plain material (no metal, fully rough) multiplies them. Meshes with 65536 or more vertices get 32-bit indices.
The files pass the Khronos glTF validator with no errors or warnings.

## Frame

A tile's local frame already is a right-handed, Y-up, metre frame, so no axes are swapped or mirrored:

| axis | direction |
| --- | --- |
| +x | grid east |
| +y | up, metres above the manifest's `datum` |
| +z | grid south |

The origin is the tile's north-west corner at the datum. A tile one index east is `tile_size` further along +x; one
index north is `tile_size` further along -z.

## 3D Tiles placement

3D Tiles turns glTF Y-up into Z-up as `(x, y, z) -> (x, -z, y)`, which is east, north, up. Each tile therefore gets a
`transform` that is the east-north-up frame at its north-west corner in Earth-centred coordinates (EPSG:4978), found
with pyproj from the manifest's EPSG. The axes follow where UTM grid east and north actually point on the ellipsoid,
so grid convergence away from a zone's central meridian is handled. Each tile's `boundingVolume` is a `box` in that
frame. The root is a `region` (radians, metres) with `refine: ADD` and no content; every tile is a leaf with
`geometricError` 0, so a tile loads when it is in view.

Voxels for block games are documented separately in [VOXELS.md](VOXELS.md).

## Limits

- Heights: USGS 3DEP elevation is NAVD88, an orthometric (sea level) height, and 3D Tiles wants heights above the
  ellipsoid. The export adds the geoid undulation at the centre of the tile set (about -17 m in Colorado, so the
  tiles sit 17 m lower than the raw numbers) from NOAA's GEOID18 grid, which PROJ downloads on first use. If the grid
  cannot be fetched, or the area is outside North America, a warning says so and the offset is 0; pass
  `--geoid-offset-m <metres>` (`geoid_offset_m` in Python) to set it, or 0 when the heights are already ellipsoidal.
  A single offset is used for the whole set, since the undulation changes by centimetres per kilometre.
- UTM's 0.9996 scale factor is not applied, an error under 0.04 %.
- Terrain is the full grid at the build's cell size, so a 2 m build is heavy: Old Town Walk's 4 km^2 export is about
  27 MB per km^2. There is one level of detail.
- Not exported: building footprints (plan outlines of meshes already present), street names, signs, places and the
  overview.

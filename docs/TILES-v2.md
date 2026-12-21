# Tile format v2 (draft)

Status: **draft**, for P3 in [ROADMAP.md](ROADMAP.md). Version 1 (`OTWTILE1`, documented at the top of
`streetkit/tiles.py`) stays readable throughout.

## Why change it

Version 1 has one level of 500 m tiles plus one overview raster for the whole area. That worked for a city, but it
does not scale further:

- **The overview.** It is capped at 1025 samples a side, so it gets coarser as the area grows. A county would get
  about 60 m samples and a state about 700 m.
- **The manifest.** It lists every tile, about 1.5 MB for one city, and the client has to read all of it first.
- **File names.** Tiles are named by grid position, so a rebuild replaces every file and an HTTP cache cannot tell
  which ones changed.
- **Far land.** Beyond the load radius there is only the overview, so distant buildings disappear all at once.

## Levels

Tiles form a quadtree on the area's projected grid. Level 0 is the current 500 m tile (`tile_size_m`). Level `L`
covers `tile_size_m · 2^L` metres and has four children at level `L - 1`. Tile `(L, ix, iy)` covers east
`[ix·s, (ix+1)·s)` and north `[iy·s, (iy+1)·s)` with `s = tile_size_m · 2^L`. That uses the same global grid as
v1, so the level-0 keys are unchanged.

Each level keeps roughly the same bytes per tile:

| Level | Tile size | Terrain cell | Buildings | Trees |
|---|---|---|---|---|
| 0 | 500 m | `cell_m` | full detail (roof fits, windows, shop fronts) | every tree |
| 1 | 1 km | 2 × | roofs and walls, no facade detail | trees ≥ 6 m |
| 2 | 2 km | 4 × | boxes at eave height with flat or ridge roofs; footprints under 40 m² dropped | crowns as clusters |
| 3+ | 4 km+ | 8 ×+ | building blocks merged per city block, with height from the lidar mean | land cover colour only |

The top level is the smallest one that covers the whole area in a single tile, and it replaces the v1 overview.

**Geometric error:** each tile records the largest error (in metres) of its simplified geometry against level 0.
The client refines a tile when its projected error exceeds a pixel threshold. That is the same rule as 3D Tiles,
so exporting to 3D Tiles stays a direct mapping.

## Content addressing

A tile file is named by the first 32 hex digits of the SHA-256 of its bytes: `t/<2 hex>/<32 hex>.tile`. The same
content always has the same name, so:

- a rebuild uploads only the files whose hash changed;
- HTTP serves every tile with `Cache-Control: immutable`;
- two areas that share tiles store them once.

## Manifest

The root manifest is small and names its subtree manifests by hash:

```
streetkit-manifest 2
name <area>
epsg <code>
tile_size <metres>
levels <count>
datum <metres>
root <L> <ix> <iy> <hash>
subtree <L> <ix> <iy> <hash>     # one line per subtree root, every `subtree_levels` levels
subtree_levels 4
```

A subtree manifest lists, for every tile in its 4 levels, its key, hash, byte size and geometric error, plus
whether its children exist. A client walking down from the root reads only the subtrees it can see. For a city
that is a few KB to start with, instead of 1.5 MB.

## Tile file

```
tile     := header heights colors mesh* footprint* tree* [extension*]
header   := "SKTILE02" u32 version  i32 level ix iy  f32 size cell geometric_error  i32 samples meshes footprints trees extensions
```

The body is laid out as in v1. Two changes:
- `extension := u32 tag u32 bytes <bytes>` blocks let later features add data without a format bump (eras, transit
  stops, road markings, a game's own overlay meshes). A reader skips any tag it does not know.
- Tiles are compressed as whole files (zstd), not per field, and the manifest records the compressed size.

## Client selection

`planStreaming` becomes a traversal from the root:
1. Refine a tile when its screen-space error exceeds the threshold and its children are available.
2. Keep a parent drawn until all four children are ready, so nothing pops out.
3. Load in order of screen-space error, highest first.
4. Respect the mesh budget (`mesh_budget.h`): a coarse tile is one terrain and one merged mesh, so a view of a
   whole state stays inside Strata's 256 meshes.

The walker's ground height always comes from the finest tile loaded under it.

## Open questions

- **Terrain cracks.** Where levels meet, the terrain is not continuous. Skirts (a short wall down from each tile
  edge) are the usual fix, and are simplest to try first.
- **Merged blocks at levels 3 and up.** They need a footprint union per city block. Shapely is the likely
  dependency; it would be an optional extra.
- **zstd in the browser build.** It needs a wasm decoder, about 100 KB.

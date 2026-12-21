# Tile format v2

Status: the manifests and the client selection (`manifest_v2.h`, `lod.h`) and the Python writer
(`python -m streetkit.tiles_v2`) are implemented; the C++ tile reader for the v2 header is not. For P3 in
[ROADMAP.md](ROADMAP.md). Version 1 (`OTWTILE1`, documented at the top of `streetkit/adapters/streetkit_tiles.py`) stays
readable throughout.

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
| 1 | 1 km | 2 × | roofs and walls, no windows or trim; roads and paths painted into the ground colour | trees ≥ 6 m |
| 2 | 2 km | 4 × | one flat-roofed box a footprint, at the mean roof height; footprints under 40 m² dropped | one tree per 8 m square |
| 3+ | 4 km+ | 8 ×+ | the same boxes, and only those of at least 40 m² × 4^(L-2) (160 m² at level 3) | none; the ground colour carries the woods |

The top level is the smallest one that covers the whole area in a single tile, and it replaces the v1 overview.
Where a quadrant of a tile has no children below it, the coarse tile still has ground there (the nearest samples,
extended), since its terrain is one grid; the children mask tells the client there is nothing finer.

How the writer (`streetkit/core/lod.py`) makes a level from the one below it:

- **Terrain.** Every other sample, so the parent has the same sample count over twice the size. The one extra sample
  all round that normals need comes from the neighbouring tiles of the level below. Colours are the mean of each
  2 × 2 block.
- **Roads and paths.** At level 1 their quads are painted into the ground colours (a road is two or three samples
  wide there) and the meshes go. Levels above carry them only as colour.
- **Buildings.** Level 1 drops the window faces (the glass colour) and wall faces under 0.5 m (cornices and trim).
  From level 2 each footprint of at least the minimum area becomes a box: walls from 0.5 m below the lowest wall
  point to the area-weighted mean roof height, and a flat roof. A tile keeps the biggest footprints that fit 30,000 box vertices, so a level weighs about what
  the one below it does. Ridge and hip roofs are not kept; the deviation they
  cause is counted in the error. A footprint with no roof in the mesh is dropped.
- **Trees.** As the table says. A cluster stands as tall as its tallest tree and is as wide as its crowns together,
  up to 6 m.
- **Skirts.** Every tile, level 0 too, gets one more mesh (kind 3) that hangs from the four edges of its ground,
  `max(cell, geometric error)` deep, in the ground colour at the edge. Where tiles of different levels meet, whichever
  side is lower shows the other's skirt instead of sky.

**Geometric error:** each tile records the largest error (in metres) of its simplified geometry against level 0.
The client refines a tile when its projected error exceeds a pixel threshold. That is the same rule as 3D Tiles,
so exporting to 3D Tiles stays a direct mapping. Level 0 has none. The writer bounds it from the level below:
`max(cell / 2, max(terrain, buildings) + largest error of the children)`, where `terrain` is how far the new ground
lies from the old by linear interpolation of the samples, and `buildings` is how far the roof lies from its box over
95% of the roof area of the tile (spires and towers make up the rest, and are not drawn at that level). The half-cell
floor stands for the small things dropped (trees, trim) and keeps the error rising with the level.

## Content addressing

A tile file is named by the first 32 hex digits of the SHA-256 of its bytes: `t/<2 hex>/<32 hex>.tile`. The same
content always has the same name, so:

- a rebuild uploads only the files whose hash changed;
- HTTP serves every tile with `Cache-Control: immutable`;
- two areas that share tiles store them once.

## Manifest

Both manifest kinds are UTF-8 text, one record per line, fields separated by single spaces, no comments. A reader
rejects a file with an unknown line, a repeated line, a missing line or a malformed field. `<hash>` is 32 lowercase
hex digits. A tile key is `<L> <ix> <iy>` as in [Levels](#levels). Heights are metres above `datum`.

The root manifest is small and names only the top subtree. The writer puts it in `manifest2.txt` beside `t/` and
`m/`, so a folder can hold a v1 set too:

```
streetkit-manifest 2
name <area, the rest of the line>
epsg <code>
tile_size <metres>
levels <count>
datum <metres>
subtree_levels <count>
compression <none | zstd>      (optional, none when absent)
root <L> <ix> <iy> <hash>
subtree <L> <ix> <iy> <hash>
```

`root` is the top tile (level `levels - 1`) and its content hash. `subtree` is the manifest of the subtree rooted at
that same tile. A subtree covers `subtree_levels` levels (4 by default), so a client walking down from the root
reads only the subtrees it can see: a few KB for a city instead of 1.5 MB. Subtree manifests are stored as
`m/<2 hex>/<32 hex>.manifest` under the same hash rule as tiles (hash of the manifest bytes).

A subtree manifest:

```
streetkit-subtree 2
root <L> <ix> <iy>
tile <L> <ix> <iy> <hash> <bytes> <geometric_error> <min_height> <max_height> <children>
subtree <L> <ix> <iy> <hash>
```

- One `tile` line per tile in the subtree's levels, in any order. `bytes` is the (compressed) file size.
  `geometric_error` is in metres. `min_height` and `max_height` bound everything the tile draws (terrain, buildings,
  trees), so a client can build the 3D bounding box `[ix·s, (ix+1)·s) x [iy·s, (iy+1)·s) x [min, max]` and measure
  distance to it. `min_height <= max_height`.
- `children` is a decimal 0 to 15: bit `q` is set when the child in quadrant `q` exists. Quadrant bit 0 is the east
  half (child `ix = 2·ix + 1`) and bit 1 the north half (child `iy = 2·iy + 1`), so 0 is south-west, 1 south-east,
  2 north-west and 3 north-east. A quadrant with no data has no tile and its bit is clear. Level 0 has no children.
- A child whose bit is set is either a `tile` line of the same subtree or, for tiles on the subtree's bottom level,
  the root of a deeper subtree named by a `subtree` line. Nothing else is allowed, and every `tile` other than
  the subtree root must be the existing child of another `tile` line.

A client that has a `subtree` line but has not fetched that manifest cannot see the children's errors, so it keeps
the parent drawn and fetches the manifest (see [Client selection](#client-selection)).

## Tile file

```
tile     := header heights colors mesh* footprint* tree* [extension*]
header   := "SKTILE02" u32 version  i32 level ix iy  f32 size cell geometric_error  i32 samples meshes footprints trees extensions
```

The body is laid out as in v1. Two changes:
- `extension := u32 tag u32 bytes <bytes>` blocks let later features add data without a format bump (eras, transit
  stops, road markings, a game's own overlay meshes). A reader skips any tag it does not know.
- Tiles may be compressed as whole files (zstd), not per field, and the manifest records the stored size. The
  writer does not compress yet, because the C++ side has no decoder: the root manifest says `compression none`, and a
  zstd step arrives together with the decoder. A tile written with zstd starts with the zstd frame magic, not
  `SKTILE02`.
- The skirt is a fourth mesh (kind 3) after the buildings (0), roads (1) and paths (2). The mesh budget's "three
  meshes a tile" becomes four.
- Everything else of a v1 set that is not a tile (street names, places, the start position) is not in the v2 files
  yet; they will be a content-addressed file of their own, named from the root manifest.

## Client selection

`planStreaming` becomes a traversal from the root (`include/streetkit/lod.h`, `planLod`):
1. Refine a tile when its screen-space error exceeds the threshold and all of its existing children are known. The
   error is `geometric_error · viewport_height / (2 · distance · tan(fov / 2))`, with `distance` from the camera to the
   tile's bounding box (zero inside it, which counts as infinite error).
2. Keep a parent drawn until all four children are ready, so nothing pops out.
3. Load in order of screen-space error, highest first. A tile is ranked by the error of the parent that asked for it
   (its own error is 0 at level 0), or its own when it has no parent.
4. Respect the mesh budget (`mesh_budget.h`): a coarse tile is one terrain and one merged mesh, so a view of a
   whole state stays inside Strata's 256 meshes. The tile count that fits is
   `(mesh_limit - reserved - night meshes) / (terrain bands + 3)`. When the wanted cut is larger, the farthest tile is
   merged into its parent (with its siblings) until it fits.
5. A subtree whose manifest is not loaded is fetched, nearest first, and its parent stays drawn meanwhile.

The walker's ground height always comes from the finest tile loaded under it.

## Open questions

- **Merged blocks at levels 3 and up.** The writer drops the small footprints and keeps boxes. A footprint union per
  city block would keep dense districts as solid masses; Shapely is the likely dependency, as an optional extra.
- **Ridge roofs on boxes** at levels 2 and up.
- **zstd in the browser build.** It needs a wasm decoder, about 100 KB.
- **Memory.** The converter holds one level and the next in memory, which is fine for a city and not for a state; the
  level 0 tiles would have to be read from disk as each parent needs them.

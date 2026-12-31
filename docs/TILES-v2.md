# Tile format v2

Status: implemented end to end. The Python writer (`python -m streetkit.tiles_v2`), the C++ reader (`parseTile`, with
zstd), the manifests and client selection (`manifest_v2.h`, `lod.h`), the sources (directory and HTTP) and the stream
that draws it (`stream_v2.h`). For P3 in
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

Each level keeps roughly the same bytes per tile. Level 0 has `cell_m` of 2 m and 251 samples a side; every level above has
126 (half the cells of a side), so the cell of level `L` is `cell_m · 2^(L+1)`:

| Level | Tile size | Terrain cell | Buildings | Trees |
|---|---|---|---|---|
| 0 | 500 m | `cell_m` | full detail (roof fits, windows, shop fronts) | every tree |
| 1 | 1 km | 4 × | roofs and walls, no windows or trim; roads and paths painted into the ground colour | trees ≥ 6 m |
| 2 | 2 km | 8 × | one flat-roofed box a footprint, at the mean roof height; footprints under 40 m² dropped | one tree per 8 m square |
| 3+ | 4 km+ | 16 ×+ | the same boxes, and only those of at least 40 m² × 4^(L-2) (160 m² at level 3) | none; the ground colour carries the woods |

The top level is the smallest one that covers the whole area in a single tile, and it replaces the v1 overview.
Where a quadrant of a tile has no children below it, the coarse tile still has ground there (the nearest samples,
extended), since its terrain is one grid; the children mask tells the client there is nothing finer.

How the writer (`streetkit/core/lod.py`) makes a level from the one below it:

- **Terrain.** Level 1 takes every fourth sample of the four level 0 tiles under it: a quarter of the samples (half a
  side) over twice the size, which is what a city's first views are made of (the ground was about half of a coarse
  tile's bytes). Levels above take every other sample, so they keep that count over twice the size.
  `COARSE_TERRAIN_LEVEL` in `core/lod.py` names the level that decimates. The one extra sample all round that normals
  need comes from the neighbouring tiles of the level below, one coarse sample out. Colours are the mean of each block
  of the same size (4 × 4 at level 1, then 2 × 2).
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
`max(floor, max(terrain, buildings) + largest error of the children)`, where `terrain` is how far the new ground
lies from the old by linear interpolation of the samples, and `buildings` is how far the roof lies from its box over
95% of the roof area of the tile (spires and towers make up the rest, and are not drawn at that level). The floor is half
the cell a tile would have with the full 251 samples (`size / 250 / 2`), not its real cell: it stands for the small things
dropped (trees, trim) and keeps the error rising with the level, while the ground that fewer samples lose is counted in
`terrain`, so thinning the ground raises the error only where it costs something.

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
world <hash>                    (optional: the world file, below)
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
  One is known: `TSHP`, a byte a tree in the trees' order (0 as the crown's sign says, 1 a palm, 2 a broadleaf that is green all
  year), padded to 4 bytes. It is only written for a tile with such trees. A v1 tile has the same block after its last tree.
- With `compression zstd` each tile is stored as one zstd frame of the whole file, not per field, with the content size in the
  frame header. A stored tile starts with the zstd frame magic (`28 B5 2F FD`) instead of `SKTILE02`. Names and the manifests'
  `bytes` are of the stored bytes, so what a client downloads is what the manifest says. The Python writer uses level 12
  (`pip install 'streetkit[zstd]'`, `--compression zstd`); the C++ reader (`parseTile`) decompresses a frame it is given
  whatever the manifest says, and zstd is fetched by CMake (`STREETKIT_WITH_ZSTD`, on by default, pinned to v1.5.6; it is
  plain C and built from source under Emscripten too, about 100 KB of wasm).
- The skirt is a fourth mesh (kind 3) after the buildings (0), roads (1) and paths (2). The mesh budget's "three
  meshes a tile" becomes four.

## World file

Street names, signs, places and the start position of a v1 set live in its manifest; a v2 set keeps them in one file named
from the root manifest, `w/<2 hex>/<hash>.world`, with the same hash rule as tiles. It is small (a city's is a few hundred
KB), is stored with the same compression as the tiles, and is read once, before streaming starts, so it is not part of the
subtree walk. A side file, not the root manifest, because the root manifest is the one file that is fetched again on every
visit and has to stay a few hundred bytes.

```
streetkit-world 1
latitude <degrees>
start <east> <north>
street <id> <name>
road <street id> <east> <north> <east> <north> ...
sign <east> <north> <street a> <street b>
place <east> <north> <name>|<sentence>
```

These are the lines of the v1 manifest of the same names, in grid metres, in any order; a reader rejects any other line. A set
built from a v1 folder gets them copied from it. `fetchWorld` (`set_loading.h`) reads it; a root manifest with no `world`
line has none.

## Serving

A set is static files and needs no server logic. Give each kind of file its own lifetime:

| Path | Cache-Control | Why |
|---|---|---|
| `t/`, `m/`, `w/` | `public, max-age=31536000, immutable` | the name is the hash of the bytes, so a file never changes |
| `manifest2.txt` | `public, max-age=60` | the one file a rebuild changes; a stale copy still works while the files it names are kept |

Do not add gzip or brotli to tiles: zstd has done it. Send `Access-Control-Allow-Origin` if the page is on another origin than
the tiles. A rebuild uploads only the files whose names are new, then `manifest2.txt` last; old files may be deleted once no
page can still hold the old root manifest (a day is plenty).

`HttpTileSource` (`http_tile_source.h`) builds the URLs and `EmscriptenFetchTransport` carries them with the page's own
`fetch`, so the browser's HTTP cache does the keeping. A game links `streetkit` under Emscripten, which adds `-sFETCH`.
Native games use `DirectoryTileSource`.

## Client selection

`planStreaming` becomes a traversal from the root (`include/streetkit/lod.h`, `planLod`):
1. Refine a tile when its screen-space error exceeds the threshold and all of its existing children are known. The
   error is `geometric_error · viewport_height / (2 · distance · tan(fov / 2))`, with `distance` from the camera to the
   tile's bounding box (zero inside it, which counts as infinite error).
   A tile whose bounding box lies wholly outside the view frustum (the four side planes of the camera: `LodView::look`, a
   forward and an up vector, with the vertical field of view and the aspect) is not refined, whatever its error. It stays
   in the cut at the level where the walk first found it out of sight, so the land behind the camera is drawn from a few
   coarse tiles instead of none: turning round never shows a hole, only coarse tiles that refine as they swing into view,
   and the finer tiles already in memory stay drawn until the coarse one is ready (item 6). The camera's own tile is
   never culled, and a view with no `look` culls nothing. `planLod` stays a pure function of the tree, the view and the
   ready set; the near and far planes are not tested, since distance is already what the error measures.
2. Keep a parent drawn until all four children are ready, so nothing pops out.
3. Load in order of screen-space error, highest first. A tile is ranked by the error of the parent that asked for it
   (its own error is 0 at level 0), or its own when it has no parent.
4. Respect the mesh budget (`mesh_budget.h`): a coarse tile is one terrain and one merged mesh, so a view of a
   whole state stays inside Strata's 256 meshes. The tile count that fits is
   `(mesh_limit - reserved - night meshes) / (terrain bands + 3)`. When the wanted cut is larger, the farthest tile is
   merged into its parent (with its siblings) until it fits.
5. A subtree whose manifest is not loaded is fetched, nearest first, and its parent stays drawn meanwhile.
6. When the camera moves away and the cut becomes coarser, the finer tiles stay drawn until the coarse tile is ready, so a
   climb has no holes either way.

The walker's ground height always comes from the finest tile loaded under it.

`StreamV2` (`stream_v2.h`) is the client that does this against Strata: each `update` plans, fetches the subtree manifests and
tiles the plan asks for (a few at a time, through any `TileSource`), uploads one tile at a time inside the frame's time budget,
shows the tiles the plan draws and hides those it wants but cannot yet draw (they are complete tiles waiting for their
siblings), and drops what the cut no longer needs. A tile takes a mesh for each band of its ground, one each for buildings,
roads and paths, and one for its skirt (`mesh_budget.h`: four besides the ground). Room for eight tiles is kept free in
Strata's 256 meshes so that a tile can be replaced by its four children without a gap. `setLook` gives it the camera's
direction for the frustum culling above (without it nothing is culled).

The night meshes are Stream's (`tile_stream.h`): once `setWorld` has given it the world file's streets, each of the nearest
`kBudgetNightTiles` level 0 tiles gets a mesh of lit windows and a mesh of lamp pools, `kBudgetNightMeshes` in all, which
`drawCapacity` already keeps out of the ground's share of the 256 meshes. A tile's lamps are placed when it gets its night
meshes, along the streets inside the tile, at most `kMostLampsPerTile` (400), so every tile near the player has its own
however big the city (v1 Stream still places one capped set for its map). When the slots are taken a level 0 tile that
arrives nearer than the farthest one takes that one's night meshes; the farthest tile may get them again later. They are
faded in by the alpha of two small textures as `setNightLevel` rises, and moved out of sight by day. Coarser tiles have no windows or lamps, so a tile gets its night meshes when it is a level 0 tile, from the buildings it
holds at that moment. The textures and the glow mesh call are shared with Stream (`night_textures.h`).

## Measured

Old Town Walk's sample (16 level 0 tiles, 5 levels, built with the default 16 px threshold, `lod_view`, a camera at its
start; every tile of the cut counted, all round the camera, so before frustum culling). Format v2 as first written, then
with the ground thinned from level 1 (`COARSE_TERRAIN_LEVEL`):

| | `none`, was | `none` | `zstd`, was | `zstd` |
|---|---|---|---|---|
| whole set | 60.8 MB | 55.0 MB | 18.2 MB | 17.3 MB |
| top tile alone (first picture, from 1 km) | 822 KB | 464 KB | 127 KB | 104 KB |
| cut from 300 m up | 8.1 MB | 6.0 MB | 2.2 MB | 1.7 MB |
| cut from street level | 23.0 MB | 21.5 MB | 6.9 MB | 6.7 MB |
| world file | 60.5 KB | 60.5 KB | 16.7 KB | 16.7 KB |

A scripted flight from 1 km to street level (`test_stream_v2`, with the frustum culling on) fetches
8.2 MB of zstd tiles in all, against 8.8 MB before: the cut at the bottom, and the coarser tiles that were drawn on the way.

Fort Collins (889 level 0 tiles, 10 levels, zstd), the camera at the start, `lod_view` at 16 px unless said:

| Cut | was | thinned ground | thinned, looking north 30 degrees down (culled) |
|---|---|---|---|
| from 3 km | 5.6 MB | 3.4 MB | 1.7 MB |
| from 1 km | 6.4 MB | 3.9 MB | 2.2 MB |
| from 300 m | 7.7 MB | 6.1 MB | 4.4 MB |
| from 3 km, 32 px | 2.9 MB | 0.8 MB | |
| from 300 m, 32 px | 4.2 MB | 3.5 MB | |
| from street level (30 m) | 14.2 MB | 11.1 MB | |
| whole set, all levels | 456 MB | 420 MB | |

Culled, the 300 m cut was 4.9 MB before the ground was thinned. What is left at 300 m is the near field: four level 1
tiles of about 420 KB each lie under the camera, where the buildings and the ground need the detail, and the drawn tiles
behind the camera (kept coarse, not dropped) are the rest. The flight on the whole city from 3 km (18.7 MB before) was not
re-run.

## Open questions

- **Merged blocks at levels 3 and up.** The writer drops the small footprints and keeps boxes. A footprint union per
  city block would keep dense districts as solid masses; Shapely is the likely dependency, as an optional extra.
- **Ridge roofs on boxes** at levels 2 and up.
- **zstd in the browser build.** The CMake build compiles zstd's C sources, which Emscripten handles; this repository's CI has
  no Emscripten job yet, so the web build is not tested here.
- **Memory.** The converter holds one level and the next in memory, which is fine for a city and not for a state; the
  level 0 tiles would have to be read from disk as each parent needs them.

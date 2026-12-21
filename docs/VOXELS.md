# Exporting tiles as voxels for block games

The exporter turns built tiles into blocks at one block per metre, so a streetkit world can be imported into a
Minecraft-style game.

```sh
uv run python -m streetkit.export build/tiles out/ --format voxels                       # out/<ix>_<iy>.schem
uv run python -m streetkit.export build/tiles out/ --format voxels --only 986,8984 986,8985 987,8984 987,8985
uv run python -m streetkit.export build/tiles out/ --format voxels --voxel-format npz --merge   # out/region.npz
```

| option | meaning |
| --- | --- |
| `--voxel-format schem` (default) | Sponge Schematic v3, gzip NBT, read by WorldEdit, FAWE and many converters |
| `--voxel-format npz` | a numpy archive for other engines (layout below) |
| `--only IX,IY ...` | export just these tiles |
| `--merge` | one `region` file instead of one per tile (a schematic side is limited to 32767 blocks) |
| `--base-y` | world height of the area's lowest ground block (default 64) |
| `--fill-depth` | ground layers kept under each surface block (default 8) |

A tile is 500 m by 500 m by default, so a tile is 500 x 500 blocks and a few tens of layers tall. Voxelising takes about
4 s a tile.

## What becomes what

- **Terrain.** Each block column is filled up to the ground height at its centre (bilinear between the height grid's
  samples). The top block comes from the ground paint (grass, andesite for paved ground, dirt path, sand, water),
  then three layers of dirt (sand under water and sand), then stone, down to `--fill-depth` layers in all.
- **Roads and paths.** Their up-facing triangles repaint the surface block: gray concrete for roads, smooth stone
  for paths. They follow the terrain; a bridge deck is not raised.
- **Buildings.** The mesh is made solid. Every triangle is sampled every half metre and its blocks marked: roof
  where the face tilts up (normal y of 0.35 or more), wall elsewhere, picked as the nearest palette colour to the
  mesh colour. Window faces (the generator's exact glass colour) become stained glass and are painted last. The inside
  is then filled by casting a ray down each column: a closed mesh is filled between crossings in pairs, and a column
  crossed an odd number of times (no floor in the mesh) is closed by the ground. The filler is plain stone.
- **Trees.** An oak log from the ground to 70 % of the tree's height, and an ellipsoid of leaves over the crown
  (from 25 % of the height to the top). The leaf type is the nearest to the tree's colour. Leaves are
  `persistent=true`, so they do not decay, and they only fill air, so they never cut into a wall.

## Height range

Layers are placed so the area's lowest ground block is at `--base-y` (64) and all layers must fall in -64..319, a
vanilla overworld. The command prints the layers used, for example `layers 57..122`. An area too tall to fit is an
error that says how many layers it needs. Every tile of one export has the same height range, and tiles are placed
by the tile index: x grows east from the set's west edge and z south from its north edge, so
pasting each tile with its own offset rebuilds the whole area.

## Palette

All block names are in one table, `BlockPalette` in `streetkit/export/block_palette.py`. `VANILLA` uses names from
the Java Edition 1.21 block list. Another game's palette is one more `BlockPalette` value passed to
`export_voxels(..., palette=...)`; nothing else knows a block name.

## Files

**Schematic.** `Offset` holds the grid's world corner (x, y, z). In WorldEdit, stand at 0, 0 (any height of 0 in a
void or flat world) and `//schem load` then `//paste` each tile, and the blocks land at the exported coordinates.
`Metadata.Attribution` holds the data terms.

**numpy archive.** `blocks` is a uint8 array indexed `[y, z, x]` (y up, z south, x east); `palette` is the array of block
names that the values in `blocks` index (0 is air); `origin` is the (x, y, z) world block of `blocks[0, 0, 0]`;
`attribution` is the data notice.

## Limits

- Solid buildings: nothing is hollow, there are no doors, interiors or stairs, and a window is one block of glass.
- One metre is one block, so sloping roofs are stair-stepped and thin features (fences, narrow walls) can drop out.
- Buildings drawn as overlapping parts can leave a hole where the parts disagree about a column; the ground-closing
  rule only helps meshes without a floor.
- Water is only where the ground paint says so, one block at the ground height; there is no sea level.
- Tiles are held in memory together: a 4 km^2 export needs a few hundred MB.

## Data terms

Maps are built from OpenStreetMap, which is licensed under the Open Database License (ODbL). A world made from it must
credit "(c) OpenStreetMap contributors" and carry the licence terms, and a shared database derived from it stays
under the ODbL. Every file the exporter writes carries that notice (`Metadata.Attribution` in a schematic,
`attribution` in an archive); keep it with the world, in a credits screen or a README, when you publish one. The
terrain comes from the area's elevation survey, whose terms apply as well (USGS 3DEP is public domain).

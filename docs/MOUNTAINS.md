# Mountain areas

`"terrain": "mountain"` in `area.json` turns on what a hillside needs and a town does not. Without it nothing here
runs, so a town's tiles are unchanged byte for byte.

| Before (a town's ground and trees) | With `"terrain": "mountain"` |
|---|---|
| ![The Flatirons as a green hill with round trees](images/mountains-flatirons-before.jpg) | ![The Flatirons with sandstone slabs, bedding, conifers and trails](images/mountains-flatirons-after.jpg) |

## Rock

- **By slope** (`streetkit/core/terrain.py`). The slope of each terrain sample comes from the heights around it. Below
  28 degrees the ground keeps its colour, above 42 it is sandstone, and between the two it blends. Water stays water.
  The sandstone varies a little by two octaves of noise hashed from world coordinates and by the
  sandstone beds it lies across: beds dip east at 25 degrees, so broad (7 m) and fine (2.6 m) bands and thin dark joints
  run down a slab's face as its real layers do. All of it is hashed or computed from world coordinates, so the result is the same in every tile and every run.
- **From OSM.** `natural=bare_rock` and `natural=scree` polygons are painted as rock, and a `natural=cliff` line as a
  strip of rock 6 m wide along it. They are painted after the slope, so a park polygon does not hide them.

The fetch of a mountain's lidar takes the newest survey that has points there. Where a newer survey's outline covers
ground it never flew, `streetkit lidar` says so, tries the next, and names the one it used.

## Trees

A tree is a ball of leaves (broadleaf) or a cone (conifer). Which, in order:

1. the tree's own `leaf_type` (`needleleaved`, `broadleaved`, `mixed`) or the older `wood=coniferous|deciduous|mixed`;
2. the smallest `natural=wood` or `landuse=forest` around it that says so;
3. the area's default: conifer when `"terrain": "mountain"`, broadleaf otherwise.

A mixed wood is half and half, decided by where each tree stands, so a rebuild changes nothing. A conifer is darker
green and its crown is at most 0.15 of its height (radius).

In the tile a conifer's crown radius is stored negative (`Tree::conifer()` in `include/streetkit/tile.h`). The record
keeps its eight floats and its version, a tile written before shapes existed is all broadleaf, and a reader that
predates the sign draws a tree of that width. `include/streetkit/tree_items.h` draws a conifer as a trunk (bare below the
lowest branches, which start at 28 % of the height and never lower than 2.45 m) and seven squashed spheres that narrow
to the top, each a little lighter than the one below and each tree a little different from the next. Strata cannot taper
a primitive, and stacked cylinders read as a wedding cake; the scalloped outline of boughs reads as a spruce. Level 2 of format v2 merges far trees into clusters, and a cluster is a cone when most of its trees are.

## Trails

On a mountain, `highway=path|footway|track|steps|bridleway` become dirt lines (`streetkit/core/trails.py`): a path 1.0 m
wide, a footway 1.4 m, a track 3 m with a lighter surface. `sac_scale` narrows them (down to half) and shows more of
the rock in their colour as they get harder, and a `surface` tag (paved, gravel, rock, grass...) picks the colour.
An explicit `width` always wins.

## Fine ground

`"cell_m": 1` gives 501 samples a side to a 500 m tile where the elevation source has them (3DEP's 1 m DEM does over most
of the United States; a coarser source is only interpolated). On a mountain the heights are also cleaned of a DEM fault:
a sample more than six cells off the median of its four neighbours is set to it, which a real face never is.
Format v2 tiles hang a skirt from every tile's edges, so the edge of the area and the cracks between levels do not show
sky; format v1 has none.

## Dry ground and junipers

`"ground": "dry"` in area.json replaces the lawn green under everything with the tan grass of the Front Range
foothills, mottled with patches of darker scrub (hashed from world coordinates, so tiles agree at their edges). It
is independent of `"terrain"`; Garden of the Gods uses both. The default ground is unchanged byte for byte.

A conifer lower than 6 m (`kJuniperHeight` in `tree_items.h`) draws as a juniper: four grey-green clumps from the
ground up, about as wide as it is tall, with no trunk. Taller conifers keep the spruce/ponderosa stack of boughs.

| Lawn (default) | `"ground": "dry"` |
|---|---|
| ![Garden of the Gods on lawn-green ground](images/mountains-gotg-lawn.jpg) | ![Garden of the Gods on tan foothills grass](images/mountains-gotg-dry.jpg) |

![Juniper mounds and a few ponderosa below North Gateway Rock](images/mountains-junipers.jpg)

## Rock surfaces from lidar

A bare-earth elevation model takes away what its ground filter believes is standing on the ground, and a thin
sandstone fin is exactly that: what is left of it is a low rounded ridge. The lidar's highest returns still have it.
`"rock_surface": "lidar"` (mountain terrain only, off by default) puts it back (`streetkit/core/rocks.py`).

| Off | `"rock_surface": "lidar"` |
|---|---|
| ![North Gateway Rock as a low ridge with conifers on it](images/mountains-rocks-before.jpg) | ![North Gateway Rock as a tall red fin](images/mountains-rocks-after.jpg) |

What is raised:

- Ground inside OSM's mapped rock (`natural=bare_rock|rock|stone|cliff` areas), by the lidar's height above ground.
  Rock is also taken up to 4 m outside an outline where it is taller than 6 m and not leafy.
- Walking ways and 2.5 m either side stay as ground, and no lidar tree is planted on raised rock.

A single highest return per cell is noisy, which left needle teeth along the crests. So the raise is cleaned:
pinholes and slots are closed, anything narrower than about 5 m along every direction (a tooth, a bird, a wire) is cut
down, each cell takes the middle height along the face it lies on, and a small blur that never mixes in the ground
evens what is left. Tiles sample it between cell centres, so an edge running across the grid is not a staircase.

It is still a height field: there are no overhangs or windows (the Kissing Camels' opening is not there), faces show
fine vertical ribs, pillars only a few metres wide come out as rounded stumps, unmapped rock stays smeared, and the
overview and `trails.txt` still use the bare ground.

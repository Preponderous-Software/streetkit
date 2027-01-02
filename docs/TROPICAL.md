# The tropical style

`"style": "tropical"` in `area.json` draws a resort coast, such as Kāʻanapali on Maui. It is opt-in; areas without it build
the same bytes as before.

- **Sea.** Ground less than 0.7 m above the elevation model's zero is water: pale turquoise at the shore, deeper blue
  outward, one flat colour from about 900 m. Dark patches of reef lie offshore and round rocky shores.
- **Beach.** The map's `natural=beach` and `sand`, and the low strip beside the water where the map has none, are sand: dark
  where the waves wet it, golden above. Where many steep cells stand together near the sea the shore is dark lava rock.
- **Ground.** Lawn round the buildings and in golf courses, parks and resorts; dry golden grass elsewhere, a little
  greener in the gulches. Fairways are mown in stripes, with greens, bunkers and water hazards. `landuse=orchard` is rows of
  shrubs on red-brown soil, and unpaved tracks are that soil too.
- **Pools** (`leisure=swimming_pool`) are bright level sheets in a pale deck.
- **Buildings** are white, cream and sand. A wall at least 8.5 m tall and 7 m long has a balcony (lanai) on every storey
  over the ground floor. Pitched roofs are brown, green or grey-blue. Colours the map gives win. Heights and roof shapes
  come from the lidar where there is some.
- **Trees** are palms or broad evergreens. Neither changes with the seasons.

| Without the style | With it |
| --- | --- |
| ![A resort beach without the style: a green sea and brick hotels](images/tropical-before.jpg) | ![The same beach with sand, turquoise water and pale hotels](images/tropical-beach.jpg) |

![Coconut palms and broad trees between pale buildings](images/tropical-palms.jpg)

![A dark lava headland with reef round it](images/tropical-headland.jpg)

These were built from map data and elevation, without lidar. The bright blue at the horizon is the game's own sheet, not yet
in the colour given below.

```json
{ "style": "tropical" }
```

Run `streetkit sanitize` again after switching it on: for this style it also keeps the tags `golf`, `genus`, `species`,
`taxon` and `trees`.

## Palms

The first of these that says anything decides (`streetkit/core/tropical_trees.py`):

1. the tree's `genus`, `species` or `taxon`;
2. its `leaf_type`: `needleleaved` is a conifer, `broadleaved` a broad tree;
3. in the lidar, a whole crown that is no wider than a palm's (the circle with as many cells has a radius up to 4 m) and
   narrow for its height (up to 0.33 of it, or 0.36 within 150 m of the sea), on a tree of 4.5 m or more that stands on
   watered ground or near the sea;
4. without lidar, the place: three in four within 150 m of the sea, half in the gardens, none on the slopes.

Without lidar only mapped trees and `natural=tree_row` lines are drawn.

A palm is drawn as an instanced mesh (`include/streetkit/palms.h`), which needs Strata ABI 1.22; on an older one it is a trunk
and a flat ball. `Stream::treesNear` and `StreamV2::update` place the palms, so an app has nothing to add. All palms together take
three of Strata's meshes.

Near the viewer a frond, and a twig of a broad tree, is a picture on a card with the gaps between its leaves cut out
(`include/streetkit/leaf_pictures.h`). The pictures are calculated, 256 by 128 and 128 by 128 texels; no photograph is in them. A tree
further off, and the pads of a spreading one, have a few larger cards with a whole clump of leaves on each.

| | Triangles |
| --- | --- |
| A palm within 75 m | 468 |
| A palm further off | 84 |
| A round broadleaf tree, for comparison | 864 |

## Crowns in the lidar

The top of a broad crown is dense: most pulses come back from it once, as from a roof. A rule that goes cell by cell by the share of
split returns sees holes in such a crown, several tops, and narrow crowns round them, which look like palms. So
(`streetkit/core/tropical_crowns.py`):

1. A cell of 4 m or more outside a footprint is canopy if it has split returns itself, or if a tenth of those in the 9 by 9 cells round it
   are split and it is rough (0.12 m off its neighbours' mean); a roof is smooth. Small holes are filled.
2. Each cell belongs to the top a climb from it ends on. Two tops are one tree when the dip between them is less than 1 m or a
   tenth of the lower one's height, and neither is under 0.72 of the other's.
3. A crown more than 1.7 times as long as it is wide, or wider than 30 m, is cut across until its parts are not.
4. A scrap at the rim of a higher, wider crown is part of it.

The tree is drawn as wide as its cells are many. A mapped tree takes the crown over it. Where the middle of a wide crown is in a road, the trunk
stands at the nearest place under it that is not; a narrow crown there is left out.

## Hedges

Where the lidar has a strip 0.8 to 3.5 m high, up to 6 m across and at least 9 m long in the gardens, a clipped hedge is drawn
(`streetkit/core/tropical_hedges.py`), a metre narrower than the cells it touches. It must have some split returns (a wall has none), an
even height (0.45 m of spread a piece) and pieces that run on in one direction (scrub does not), and keep off roads and footprints.
Parts in one line with trees over the gap between them, up to 12 m, are one hedge.
About 7 triangles a metre.

## Broad trees

The others are drawn the same way (`include/streetkit/broad_trees.h`): a trunk that forks, and a lumpy crown with leaves standing
out of it. One in three of those under 8 m is in flower, in the colours of plumeria, bougainvillea, pink shower, poinciana or golden
shower. Which ones, and in which colour, goes by their place: it is not surveyed. They take five meshes.

A crown with a radius of 9 m or more and at least 0.6 of the height is a spreading tree, as a monkeypod (*Samanea saman*) is: a short
trunk, long limbs and flat pads of leaves with sky between them (`include/streetkit/spreading_trees.h`). The size of each is the
survey's; that it is a monkeypod is a guess. Staples and Elevitch describe the species' wide umbrella of a crown in *Samanea saman (rain
tree)*, Species Profiles for Pacific Island Agroforestry (2006).

| | Triangles |
| --- | --- |
| A broad tree within 45 m | 1,020 |
| One further off | 122 |
| The blossoms, within 150 m | 168 |
| A spreading tree within 110 m | 886 |
| One further off | 104 |
| The balls an older Strata draws | 1,536 and a trunk |

In the tile, a block after the trees says which are palms ([TILES-v2.md](TILES-v2.md)). An older reader passes over it and
draws round trees.

Strata draws every copy of an instanced mesh whether it is in view or not, and again for each layer of shadow. `Stream::lookTowards`
tells the stream which way the viewer looks, and the far palms and trees out of view are then left out.

## Grain

With `StreamConfig::surfaceGrain` the ground, the roads and the paths near the viewer are multiplied by a small grey picture
(`include/streetkit/surface_grain.h`): clumps of blades, grains of sand, the stones in asphalt. It is made by arithmetic when the first
tile loads, takes about 1.8 MB with its mipmaps, and adds two numbers to each vertex but no mesh. Its mean is taken back out of the
colours under it, so from further off a surface looks as it does without. It is off unless an app asks for it, and only `Stream` knows it.

## The sea past the map

`include/streetkit/tropical.h` has the colour the tiles' sea ends in. An app that lays a flat sheet of it to the horizon should put
it `kTropicalSeaDepth` under sea level: the overview lies at least a metre under the tiles, and a higher sheet would hide
its shallows. Near the edge of the area the shallows narrow to nothing, so that they do not stop at a line.

## Weather

Between the tropics `seasonalDay` is always midsummer, so lawns stay green. The weather is still the app's to choose:
without a `Climate` of its own it gets Fort Collins', which has snow.

## Limits

- **The shallows are painted by distance from the shore, not surveyed.** No depths are fetched. The reef patches are noise:
  they do not show where real reef is, and nothing here is fit for swimming or boating by.
- Lava is a guess from the slope. A steep bank or sea wall can be taken for rock, and flat rock for sand.
- Which trees are palms is a guess wherever the map does not say. A slender tree of another kind becomes a palm, and palms in a
  clump that the lidar sees as one wide crown become a broad tree.
- The lidar grid has only the highest return of each cell, so a hedge that is under trees at its end stops short, and one that shows
  only in short pieces is not found.
- What is watered is guessed from the map: near buildings and in mapped greens, up to 90 m above the sea.
- Orchard rows are 6 m apart so that a 2 m grid can show them, run along the longest side of the plot, and are paint,
  not shrubs.
- The balconies are the style's, not the real buildings'; so are colours the map does not give.
- The exporters (`streetkit export`) draw palms as round trees.

## Credits

- Map data © OpenStreetMap contributors, under the [Open Database License](https://www.openstreetmap.org/copyright).
- Elevation and lidar for the example: USGS 3D Elevation Program.

## Bungalows, round lanais and a pool terrace

OpenStreetMap often has a resort's tower and not the garden around it. An area can add its own map file, `data/raw/osm-<name>.osm`, which the
build reads beside the sample (a way with the same id takes the place of the mapped one). In it the tropical style draws:

| Tags | What it draws |
|---|---|
| `building=bungalow`, `roof:shape=hipped`, `height`, `roof:height`, `direction` | a house under an overhanging hipped roof, with a railed upper lanai on posts at the end that faces `direction`, a stair behind a screen of slats there, and a row of wide windows over a terrace at the other end |
| `building=bungalow`, `roof:shape=skillion`, `roof:direction` | a low wing leaning on a house; with `direction`, its door is at the end that faces that way and sliding doors at the other |
| `building=bungalow`, `roof:shape=flat`, `roof:direction` | a covered lanai on posts; with `lanai=walled`, a dining terrace behind a low timber wall |
| `building=*`, `lanai=round` | a tower whose rooms each have a balcony with a round front, a thin dark railing and a glass door narrower than the room; in pairs along the long walls, side by side across the ends (`streetkit/core/tropical_tower.py`) |
| `lanai:ends=<bearing>` | on such a tower: only the end that looks that way has balconies |
| `shaft:direction`, `shaft:offset`, `shaft:width`, `shaft:depth`, `shaft:height` | on such a tower: a lift shaft at the long wall that looks that way, a plain box above the roof and below it a flat strip with one small window a storey; `shaft:offset` is how far its middle is from the wall's, to the right as seen from outside, and `shaft:height` its top above the ground |
| `building=hedge`, `parasol`, `lamp`, `lounger`, `cabana`, `table`, `planter` | what stands about a pool |
| `building=bush`, `clipped`, `cycad` | what grows close together at the foot of a wall: a full ti or croton, a bush clipped round, a small feathery palm |
| `building=rope`, `torches` | a rope between two posts, along the long side of its outline; two torches leaning across each other |
| `building=bed`, `shrub`, `paving`, `pathlight` | a garden: a bed of dark mulch with an edging, a bush or a ti plant, a paved terrace, a low light beside a path |

Hotels are drawn from these (`streetkit/core/tropical_hotels.py`):

| Tags | What it draws |
|---|---|
| `lanai=open` | a lanai a storey along the long walls, 1.5 m deep inside the outline, with a railing, and walls between the rooms out to its edge |
| `lanai=band` | the same behind solid pale parapets that run unbroken |
| `lanai=glass` | the same behind dark glass |
| `lanai:ends=yes` | lanais on the short walls too, which are plain otherwise, with one window a storey |
| `lanai:ends=plain` | short walls without lanais or windows |
| `lanai:railing` | the colour of the railings |
| `lanai:corners` | so many metres of plain wall at each end of a wall with lanais |
| `roof:edge:out`, `roof:edge:height`, `roof:edge:colour` | the roof reaches so many metres past the lanais, flaring out under an upright edge of that height and colour |
| `building=rooftop`, `min_height`, `height` | a plain box on a roof, such as the housing of a lift |
| `building:levels` | the storeys, where that makes each 2.5 to 3.4 m high; otherwise they are counted from the height |
| `height`, `roof:height`, `roof:shape=hipped` | as they say; without `height` the lidar's, with its higher blocks |

The outline is that of the roof, as a survey sees it. A curved front made of short walls is one wall. A light well is the inner ring of a
multipolygon; give such a hotel its `height`, for the lidar's cells in the well would lower it. A treetop in the lidar within 3 m of such a hotel's wall and nearly as high as it is taken for its
railings, not planted.

At night a stream with `litGlass` in its config lights these buildings' own panes a room at a time, and the globes of `lamp` and
`pathlight` and the lanterns beside the bungalows' doors, each with a pool of light (`include/streetkit/night_glass.h`).

The outline of a bungalow is its roof's. `lanai`, `lanai:*`, `roof:edge:*`, `building=rooftop`, `shaft:*` and the last row are not OpenStreetMap tags: keep them out of OpenStreetMap.

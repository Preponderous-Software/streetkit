# Roofs from the lidar points

`streetkit.core.reconstruct` builds a roof from the survey's own points instead of the one-metre height raster. The raster
roof (`buildings.py`) fits a flat, gabled or hipped roof over rectangles; this package finds the roof planes that are
actually in the points, cuts the footprint along them, and puts a vertical step wherever neighbouring faces differ
in height. It is the classical geometry behind the Dutch 3DBAG / roofer pipeline, simplified. There are no trained
models. Nothing in the build calls it yet: it is a library, a benchmark and tests.

```python
from streetkit.core.reconstruct import reconstruct_roof

roof = reconstruct_roof(ring, east, north, height, baseline=current.height_at)   # metres, height above the ground
if roof is not None:
    roof.add_to(mesh, ground_y, roof_rgb, wall_rgb)      # faces and steps, in the mesh's (east, up, south) axes
```

`ring` is the footprint and `east, north, height` are lidar points (any class except ground and noise; heights above
the ground). `baseline` is the roof the caller already has, a function from east, north to a height. The result is
`None` (keep the current roof) when:

* fewer than 2 points per square metre of footprint stand at least 1.8 m above the ground (the survey did not see a roof);
* fewer than half of the points lie on any detected plane;
* the faces cover under 70% of the points inside the footprint;
* the new roof's capped RMSE is not at least 0.02 m better than `baseline`'s.

## Method

1. **Points.** Everything inside the footprint, plus a 0.5 m margin for overhanging eaves, at least 1.8 m up.
2. **Normals.** Points are binned in 0.5 m cells. For each cell the eigenvectors of the covariance of the points in its
   3 x 3 neighbourhood give a normal (the smallest one) and a flatness; neighbourhoods that are not flat (rms scatter
   over 0.10 m) get no normal, which is where ridges, step edges and clutter are.
3. **Planes** (`detect.py`). Sequential RANSAC. Each round tries 60 seeds from cells that have a normal; a seed's plane
   is its neighbourhood's plane. Inliers are points within 0.15 m in height whose own normal is within 25 degrees of the
   plane's. The best candidate is refitted twice, cut down to its largest connected patch, and its points removed.
   Planes steeper than 70 degrees (walls) and planes with fewer than 20 points are dropped. Planes at most 8 degrees
   apart and within 0.25 m of each other are merged, and planes under 3 degrees become exactly level.
4. **Assignment.** Every point goes to the closest plane in height (within 0.3 m) among planes that have points near it.
   Planes are refitted on their assigned points, then points are assigned again.
5. **Faces** (`labels.py`, `outline.py`). A 0.25 m raster of the footprint takes each cell's majority plane; empty cells
   take their nearest labelled neighbour's. Patches under 2 m2 or no more than a metre wide join the plane they touch
   most. The boundaries between planes are traced once, straightened (Douglas-Peucker, 0.3 m), and shared by the faces
   on both sides, so faces meet exactly; boundaries against the outside are pulled onto the footprint when within 0.6 m.
6. **Mesh** (`model.py`). Faces are triangulated with earcut (holes allowed) and lifted to their planes. Where a seam
   joins faces more than 5 cm apart, a vertical quad closes the gap and faces the lower roof.

## Benchmark

`tools/roof_bench.py` compares, for every OSM building the lidar sees, the roof streetkit builds today (`plan_building`
on the committed 1 m grid) with the plane roof, against the raw last-return points inside the footprint (points under
trees are skipped, as in the current build). Heights above ground are taken in the committed grid's frame, so both
roofs are judged on one scale. "rmse" caps each miss at 1.5 m so one tree or chimney cannot decide it; "plain" is the
uncapped RMSE; "in.3" is the share of points within 0.3 m of the roof. "guarded" is what the build would use with
`baseline` set: the plane roof where it wins by 0.02 m, else the current one. Data: USGS 3DEP survey
`CO_SoPlatteRiver_Lot2a_2013`, about 10 points per m2 downtown and 2 to 5 in the residential patch.

Old Town Square, 300 m square (59 buildings, 291k points; mostly flat commercial roofs with several levels):

| group | buildings | now rmse | now plain | now in.3 | planes rmse | planes plain | planes in.3 | guarded rmse | faces now / planes |
|---|---|---|---|---|---|---|---|---|---|
| all | 59 | 0.693 | 1.69 | 0.47 | 0.405 | 0.93 | 0.83 | 0.406 | 1.1 / 7.5 |
| complex (3+ planes or steps) | 48 | 0.707 | 1.73 | 0.46 | 0.409 | 0.95 | 0.83 | 0.410 | 1.1 / 8.8 |
| simple | 11 | 0.524 | 1.03 | 0.56 | 0.354 | 0.71 | 0.84 | 0.356 | 1.0 / 1.6 |

Residential patch south-east of downtown, 300 m square (84 buildings, 41k points; gables and hips):

| group | buildings | now rmse | now plain | now in.3 | planes rmse | planes plain | planes in.3 | guarded rmse | faces now / planes |
|---|---|---|---|---|---|---|---|---|---|
| all | 84 | 0.609 | 1.55 | 0.53 | 0.391 | 1.45 | 0.90 | 0.375 | 5.0 / 3.6 |
| complex | 49 | 0.645 | 1.63 | 0.50 | 0.381 | 1.48 | 0.90 | 0.378 | 6.6 / 4.8 |
| simple | 35 | 0.501 | 1.32 | 0.63 | 0.417 | 1.38 | 0.89 | 0.368 | 2.8 / 1.8 |
| current roof is gable or hip | 57 | 0.572 | 1.45 | 0.55 | 0.368 | 1.35 | 0.91 | 0.348 | 7.0 / 3.9 |

Plain RMSE barely moves on the residential patch because a few trees and neighbours' chimneys inside footprints
(10 to 18 m high over a 3 m roof) cost both roofs the same; the capped RMSE and the within-0.3 m share show the roofs.
The reconstruction declined 6 of 65 downtown buildings and 51 of 135 in the residential patch (sheds and garages
the survey saw with a handful of points); those keep their current roof.

Face counts are higher than the raster roof's on flat commercial roofs: real roofs there have parapets, equipment
platforms and several levels, and each becomes a face. The RANSAC seed is fixed, so runs repeat.

## Limits

* Edges between faces are placed within one raster cell (0.25 m), so a step is a quarter metre off at worst.
* Plane boundaries are not exact plane intersections; ridges are straight lines through the cell boundary, accurate to
  about a cell.
* A footprint that does not match the lidar (a mapped outline offset from the building) loses part of its roof to the
  coverage check or fits only the part the footprint covers.
* Walls, dormer cheeks and anything under a tree are outliers, not faces. Chimneys and rooftop units under 2 m2 are
  absorbed into the roof around them.
* Sparse points (under 2 per m2) cannot support more than a plane or two; the function declines.
* The faces cover the footprint only. Walls from the ground to the eave, windows and the ceiling are the caller's.

## Reproducing

```
uv run --python 3.12 --extra city --group lidar --with matplotlib python tools/roof_bench.py \
    --area <area>/area.json --ndsm <area>/data/raw/lidar-ndsm.tif --osm <area>/data/raw/osm-sample.osm --cache build/lidar-cache \
    --render build/roofs [--lon L --lat L] [--only w171467898,...]
```

The first run downloads about 20 MB of point tiles per patch from the USGS open bucket. `--render` writes, per
building, a top-down picture of the lidar heights and of each roof's error.

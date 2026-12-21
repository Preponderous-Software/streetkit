# Benchmark: streetkit's buildings against 3DBAG

The accuracy command (`streetkit accuracy`) compares a drawn roof with the lidar it was fitted to, so it cannot say how
true the shape is. This benchmark compares it with an independent model instead: **3DBAG**, the Dutch national
LOD2.2 building models (3dbag.nl, CC BY 4.0), in which every roof plane is fitted separately to the AHN point cloud.

Future roof work (the RANSAC roofs of [ROADMAP.md](ROADMAP.md) P4) is judged by these numbers. Run it with:

```sh
cd examples/delft && ./build.sh
cd ../.. && uv run python tools/bench_3dbag.py --area examples/delft/area.json \
    --raw examples/delft/data/raw --tiles examples/delft/build/tiles --cache examples/delft/build/fetched/3dbag.json
```

## Method

1. **3DBAG** is fetched from `api.3dbag.nl/collections/pand/items` for the area's box in RD New (paged, cached as one
   file). Each building's LOD2.2 `RoofSurface` polygons are triangulated (with holes) and moved to the area's UTM
   grid. Heights are metres above that building's own ground, `b3_h_maaiveld`.
2. **Streetkit** is read back from the built tiles, not from the planner: the building meshes' triangles that are not
   walls. So whatever the build draws (parapets, stepped roofs, towers, skeleton roofs) is measured. Heights are
   above the tile's terrain, the median under the footprint.
3. **Pairing.** OSM building footprints (in the Netherlands mostly the BAG register 3DBAG is built on) are paired
   one to one with 3DBAG footprints by overlap (IoU of footprints rasterised at 0.5 m, at least 0.3, best first).
   Buildings within 3 m of the area's edge are left out, since the edge cuts them.
4. **Sampling.** Both roofs are sampled on a 0.5 m grid at cell centres, taking the highest surface over each cell.
   Per building, over the cells inside both footprints:
   - *roof RMSE*: root mean square of the height difference;
   - *eave error*: streetkit's 10th percentile of roof height minus 3DBAG's (the low edge of the roof);
   - *ridge error*: the same at the 98th percentile (the high edge, robust to a single spike);
   - *volume error*: the volume under each roof over its own footprint, as a percentage of 3DBAG's;
   - *footprint IoU*.
   Overall figures pool the cells (RMSE) or the volumes, and give the median over buildings beside them, since a few
   towers dominate the pooled numbers.

## Results

Delft old town, 1 km by 1 km, OSM of 2026-12-20, AHN4 points and terrain, 3DBAG v2023.10.08, 2 m build cell.

| | |
| --- | --- |
| Buildings paired | 3978 of 4159 OSM and 3988 3DBAG (181 OSM and 10 3DBAG footprints found no partner; the unpaired OSM ones were not inspected) |
| Footprint IoU, mean | 0.977 |
| Roof RMSE, all cells | 3.71 m |
| Roof RMSE, median building | **1.43 m** |
| Roof RMSE, 90th percentile building | 3.22 m |
| Eave error, mean (signed) / median absolute | +2.18 m / 1.72 m |
| Ridge error, mean (signed) / median absolute | -0.77 m / **0.37 m** |
| Volume error, total / median absolute | +2.5 % / **9.4 %** |

By 3DBAG roof type:

| Roof type | n | median RMSE m | eave m | ridge m | median volume % |
| --- | ---: | ---: | ---: | ---: | ---: |
| slanted | 3391 | 1.63 | +2.48 | -0.90 | +7.8 |
| horizontal | 484 | 0.12 | +0.05 | 0.00 | -1.2 |
| multiple horizontal | 101 | 1.29 | +2.48 | -0.39 | +6.2 |

## Reading the numbers

- **Flat roofs are solved**: 0.12 m RMSE, no bias.
- **Pitched roofs carry the error.** Ridges land within 0.4 m (median), but eaves are 2.5 m too high on average:
  the planner reads the eave 1.6 m in from the wall (`EDGE` in `core/buildings.py`) and draws the gable or hip from
  there, so the roof's low edge sits higher than 3DBAG's. This is the likely cause, not yet isolated. A roof fitted
  to the points themselves should close most of it.
- **Towers are the worst cases.** The largest errors (19.8 m RMSE, ridges 37 m too low) are tall, narrow structures
  (probably church towers, not inspected one by one) that the planner draws far lower than they are. The pooled RMSE (3.71 m) is dominated by them.
- The reference is not independent of the lidar: 3DBAG is fitted to the same AHN family (per building it takes
  AHN3, 4 or 5), so it measures how well streetkit's *shape model* recovers a good fit, not the survey's own error.
  3DBAG reports its own fit error per building (`b3_rmse_lod22`).

## Terms

3DBAG: "3D BAG, TU Delft 3D geoinformation group and 3DGI", CC BY 4.0. Nothing from it is committed; the tool
downloads and caches it. AHN is CC0 and OpenStreetMap is ODbL; see [examples/delft/NOTICE](../examples/delft/NOTICE).

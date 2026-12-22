# Transit: buses on their real timetables

`streetkit.transit` turns a GTFS static feed into a compact transit file that sits beside the tiles, and
`include/streetkit/transit.h` says where every vehicle is at a given local date and time. A game draws the vehicles
however it likes; the header has no GPU in it.

| The transit centre | Night |
|---|---|
| ![Buses at the downtown transit centre with their route names](images/transit-stop.jpg) | ![Lit buses at a stop at night](images/transit-night.jpg) |

## Build a transit file

    python -m streetkit.transit transfort_gtfs.zip area.json old-town.transit

The feed is read with the standard library, the area comes from the same `area.json` as the tiles, and every position
is in the tile grid's UTM zone (zone 13N), relative to the area's south-west corner, so a vehicle and a tile share one
frame. Heights are left to the client, which has the ground.

What it does with a feed:

- A trip is kept when its shape comes within 200 m of the area. Shapes are kept whole, so a bus is already on its way
  when it arrives.
- Stop times become metres along the shape (each stop is projected onto the shape, never going backwards, so a loop
  route reads in order). Blank times are interpolated by distance.
- A trip with no shape follows straight lines from stop to stop.
- Times past 24:00:00 are kept as they are; the reader also looks at yesterday's service day.
- `frequencies.txt` rows are expanded into one trip per headway.
- `calendar.txt` and `calendar_dates.txt` become a weekday mask, a date range and added and removed dates per service.

The binary layout is documented at the top of `streetkit/transit/writer.py`.

## Read it

    auto transit = streetkit::Transit::load("old-town.transit");
    for (const streetkit::Vehicle& v : transit.vehiclesAt(20261209, 8 * 3600 + 7 * 60))
        draw(transit.routes()[v.route], v.east, v.north, v.heading);

A vehicle between two stops is interpolated along the shape by time; at a stop (between arrival and departure) it
waits. `heading` is radians clockwise from north.

The first call for a date builds an index of the trips that run on that day and the one before it, ordered by when they
start; each call after that looks only at the trips that could be on the road at that time, so it is cheap enough to
make every frame. The index is kept until another date is asked for, so one `Transit` belongs to one thread.

`app/mountain_time.h` turns a Unix time into the local Colorado date (daylight saving included) for that call:
`mountainDate(std::time(nullptr))`.

Transit files of version 2 carry stop names (after the trips, so a version 1 reader that stops at the trips still reads
them): `Vehicle::stop` is the stop a vehicle is at or heading to, `Transit::stopName(v.stop)` its name and `Vehicle::toStop`
the metres to it. A version 1 file has no names (`stop` is -1).

## Draw it

`include/streetkit/app/transit_view.h` draws the vehicles as buses for any game on streetkit: a box body in the route's
colour, a white roof, a row of window panes, lamps and wheels, standing on the ground, turned the way it drives and tilted to the slope.

    streetkit::app::TransitView buses;
    buses.update(transit, date, seconds, stream, walker.x, walker.z);   // each frame
    buses.upload(engine, transit);                                       // before the frame's submits
    if (const auto* bus = buses.nearest(60)) hud(transit.routes()[bus->route].name, bus->distance);

A bus is a Strata mesh (primitives cannot turn), so the view holds a fixed pool of `kBusMeshes` (12): the nearest buses
within `kBusReach` (450 m) on tiles that have arrived. A host adds `kBusMeshes` to `StreamConfig::reservedMeshes`, so the
ground never takes the pool's meshes. Buses dwelling at the same stop, which a transit centre has several of at once,
stand a bay (3.4 m) apart, to the right of the road first. At night (`update(..., night)` with night.h's level) each bus
has lit windows and lamps, as `glow()` points to hand to `strata_submit_points`; no extra meshes.

## Real data: Transfort, Fort Collins

- Feed: https://ridetransfort.com/wp-content/uploads/transfort_gtfs.zip (listed in the Mobility Database as mdb-3521
  and in Transitland as f-9xj-transfortcityoffortcollins). The feed checked here is version S1000234, valid
  2026-08-17 to 2027-01-16.
- The feed is not committed to this repository. Download it and build the transit file yourself.
- Terms: the City of Fort Collins / Transfort "General Transit Feed Specification License Agreement and Terms of
  Use" (https://ridetransfort.com/wp-content/uploads/2023/12/Transfort_GTFS_License_Agreement.pdf). In short: a
  non-exclusive, limited, revocable right to use, reproduce and redistribute the data; Transfort keeps title and
  ownership; Transfort trademarks and copyrighted material may not be used in association with the data; the data is
  provided as is, with no warranty, and may be changed or withdrawn at any time; a link or product must not imply
  that Transfort sponsors or endorses it, and Transfort may require a notice that the product is unofficial; the user
  indemnifies Transfort; Colorado law governs.
- The terms ask for no attribution line as such, so what follows is a courtesy and a statement of the facts. A game
  that ships a transit file built from this feed puts this in its NOTICE:

  > Bus timetables: schedule data (GTFS) published by the City of Fort Collins / Transfort, used under the
  > Transfort GTFS License Agreement and Terms of Use. This game is unofficial and is not endorsed by, sponsored by
  > or affiliated with Transfort. Timetable data may be inaccurate; buses shown here are not live.

  Do not use the Transfort name or logo as a brand of the game.

## Why five buses stand at the transit centre at noon

Transfort runs a pulse timetable: its routes meet at the downtown transit centre and leave together on the hour. On a
Monday 38 trips of the feed have their first departure at exactly 12:00:00 (4 at 12:10, none at 03:00; on a Sunday one at
12:00), so at 12:00 sharp five buses of the area wait at the same stop, and ten minutes later two. That is the data, not
a clamp or a leaking service day: the same query at 03:00 returns no vehicles and at other minutes it returns the buses
on the road. (The cluster seemed to be there at every time only because the times first tried were all on the hour.)

## Sanity check on the Old Town area

Built from the feed above with Old Town Walk's `area.json` (14 routes, 26 shapes, 8907 trips across all service
days; 792 trips run on Wednesday 2026-12-09):

| time (Wed 2026-12-09) | vehicles active |
| --- | --- |
| 08:00 | 17 |
| 08:07 | 19 |
| 13:00 | 21 |
| 13:20 | 25 |

These count every bus on a route that touches the area, wherever it is on that route. Positions converted back to
lon/lat at 08:07 land on the roads those routes use: the MAX line at 40.58154, -105.07888 heading north and at
40.56979, -105.07884 heading south (the Mason corridor), and a HORN bus at 40.57640, -105.08845 heading east.
Buses at 08:00 sharp are mostly dwelling at the downtown transit centre (40.58992, -105.07850), where the routes
meet.

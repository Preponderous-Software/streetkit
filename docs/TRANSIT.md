# Transit: buses on their real timetables

`streetkit.transit` turns a GTFS static feed into a compact transit file that sits beside the tiles, and
`include/streetkit/transit.h` says where every vehicle is at a given local date and time. A game draws the vehicles
however it likes; the header has no GPU in it.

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

# Detailed roads

By default a road is one flat ribbon of its class's width. Setting `"roads": "detailed"` in `area.json` draws it as
the street it is mapped to be. Without the key the output is byte for byte what it was.

```json
{ "name": "...", "roads": "detailed", "marking_style": "us" }
```

`marking_style` is `"us"` or `"eu"`. Left out, it follows the area's centre: North America (latitude 14 to 72, longitude
-170 to -50) paints yellow centre lines, anywhere else paints white ones.

The code is `streetkit/core/roads/`, one module per concern. `core/tiles.py` calls `draw_roads`, gets back convex
polygons in projected metres (`Face`), and puts each in the tile that holds its centre.

## What is drawn

| Thing | Tags | Drawing |
| --- | --- | --- |
| Carriageway | `width`, `lanes`, class | asphalt, 12 cm above the ground, in pieces 2 m long and 2.5 m wide at most |
| Lanes | `lanes`, `lanes:forward`, `lanes:backward`, `oneway` | width is `width`, else `lanes` times the class's lane width, else the class default |
| Centre line | two-way roads | US: two solid yellow lines. EU: one dashed white line. A spare lane (3 lanes, no direction split) becomes a turn lane with a solid and a dashed line on each side |
| Lane lines | lanes in the same direction | dashed white, 3 m on and 6 m off |
| Edge lines | motorway to tertiary and their links | solid white, 30 cm in from the edge |
| Turn lanes | `turn:lanes`, `turn:lanes:forward`, `turn:lanes:backward` | the lane line between lanes meant for different movements turns solid for the last 25 m before the junction |
| Pavements | `sidewalk` (`both`, `left`, `right`, `yes`), `sidewalk:left/right/both` | 1.8 m strip of concrete 27 cm above the ground, with a 15 cm kerb face along the carriageway. `separate` and `no` add nothing, because a separate footway is drawn as a path |
| Crossings | `highway=crossing` nodes, `footway=crossing` ways | zebra bars 3 m long and 50 cm wide, parallel to the traffic, across the whole carriageway. `crossing=unmarked`, `crossing=no` and `crossing:markings=no` are left bare. A node and a way within 4 m are one crossing |
| Stop lines | `highway=traffic_signals` at a junction, `highway=stop` on a way | a line across the lanes that approach, just outside the junction. A stop sign without a `direction` is assumed to face the traffic that approaches the nearer end of its way |
| Junctions | any node where three or more ways leave | each carriageway stops short of the node and a polygon takes its place. Corners are cut by 1.5 m, which stands in for a kerb radius; pavements follow the corners |
| Bridges | `bridge=*`, `layer` | a deck level with the ground at both ends and never less than 30 cm above it, with a fascia, a railing on each edge, an underside and piers where the ground is 1.4 m or more below. Each layer above the first lifts the middle by 4.5 m |
| Tunnels | `tunnel=yes`, `culvert` | not drawn, as before |

Heights above the ground: asphalt 0.12 m, paint 0.15 m, crossings 0.16 m, pavement 0.27 m. Paint is 3 cm above the
asphalt, which is enough for a 24-bit depth buffer at street level and starts to flicker beyond about 150 m.

## Limits

- Junction corners are chords, not arcs, and a junction is one flat fan: it follows the terrain only at its corners.
- Roundabouts are a ring of ways, so each entry becomes a small junction polygon on the ring. They look right, but
  the ring has no central island and no lane lines through the entries.
- Lane arrows, parking bays, bike lanes (`cycleway`), medians (`crossing:island`), kerb ramps and traffic lights
  are not drawn. Left-hand traffic is not handled: stop lines and turn lanes assume right-hand traffic.
- The sanitizer keeps only `KEPT_TAGS` (`core/osm_model.py`), so a committed sample made before the tags above
  were added has none of them and draws as plain carriageways. Fetch the sample again to get lanes and pavements.
- Bridges follow the way's centre line with one height per station. A bridge that meets a junction has no junction
  polygon at that end.

## Cost

Detailed roads cost more triangles than ribbons. The Old Town sample's measured counts are in the pull request.

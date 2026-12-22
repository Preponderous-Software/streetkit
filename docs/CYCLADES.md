# The cyclades style

`"style": "cyclades"` in `area.json` draws a whitewashed island village. It is opt-in; areas without it build as before.

- **Houses** have flat or barrel-vaulted roofs, arched blue doors, pastel walls here and there, and on some roofs a
  set-back upper room or a chimney.
- **On a slope** each house sits on its own level ledge: the ground is cut under it, and a whitewashed retaining wall
  carries a paved terrace out in front, with a second door where the wall is tall enough. A village on a hillside
  steps down it.
- **Churches** that OpenStreetMap maps get blue domes and bell gables.
- **Windmills** (`man_made=windmill`) are white towers with thatched cones and spoked sails. `sanitize` keeps the tag.
- **Lanes** are pale stone with darker kerbs; steps and steep footways are drawn as stairs.
- **Names** in Greek are written in Latin letters (close to ELOT 743), and footways and steps are named as well as roads.
- **Ground:** sea where the elevation model is at sea level, banded volcanic rock on steep ground, mottled paving in
  the village.

It needs no lidar:

```json
{ "style": "cyclades", "elevation": "copernicus", "terrain": "mountain" }
```

The pictures show Oia, Santorini, from the same camera without and with the style.

| Without | With |
| --- | --- |
| ![A church in Oia without the style](images/cyclades-before.jpg) | ![The same church with blue domes and white walls](images/cyclades-church.jpg) |

![The caldera cliff below Oia](images/cyclades-caldera.jpg)

![Fira from over the caldera: houses on ledges stepping down from the rim](images/cyclades-terraces.jpg)

## Limits

- The 30 m elevation model smooths the cliff. The ledges put steps back under the mapped houses, but the face between
  them stays smoother and less steep than the real one, and no house is added that is not on the map.
- A lane beside a ledge can stand a little proud of the cut ground.
- The volcanic beds are painted by height; they are not surveyed geology.
- Only churches that OpenStreetMap maps get domes.

## Credits

- Elevation: produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH
  2014-2018, provided under COPERNICUS by the European Union and ESA; all rights reserved. The organisations in charge
  of the Copernicus programme by law or by delegation do not incur any liability for any use of the data.
- Map data © OpenStreetMap contributors, under the
  [Open Database License](https://www.openstreetmap.org/copyright).

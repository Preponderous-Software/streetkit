# The cyclades style

`"style": "cyclades"` in `area.json` draws a whitewashed island village: flat or barrel-vaulted roofs, blue doors
and windows, blue domes and bell gables on the churches OpenStreetMap maps, sea where the elevation model is at sea
level, banded volcanic rock on steep ground and pale paving. It is opt-in; areas without it build as before. It needs
no lidar:

```json
{ "style": "cyclades", "elevation": "copernicus", "terrain": "mountain" }
```

The pictures show Oia, Santorini, from the same camera without and with the style.

| Without | With |
| --- | --- |
| ![A church in Oia without the style](images/cyclades-before.jpg) | ![The same church with blue domes and white walls](images/cyclades-church.jpg) |

![The caldera cliff below Oia](images/cyclades-caldera.jpg)

## Limits

- The 30 m elevation model smooths the cliff and the terraces, so houses do not cascade down the face.
- The volcanic beds are painted by height; they are not surveyed geology.
- Only churches that OpenStreetMap maps get domes.

## Credits

- Elevation: produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH
  2014-2018, provided under COPERNICUS by the European Union and ESA; all rights reserved. The organisations in charge
  of the Copernicus programme by law or by delegation do not incur any liability for any use of the data.
- Map data © OpenStreetMap contributors, under the
  [Open Database License](https://www.openstreetmap.org/copyright).

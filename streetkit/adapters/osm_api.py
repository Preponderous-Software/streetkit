"""The OpenStreetMap API 0.6: the map call for a box, and a relation with its members."""

from __future__ import annotations

from ..core.area import Area

OSM_API = "https://api.openstreetmap.org/api/0.6"
BLOCK_M = 1000.0   # OSM is fetched in blocks this wide, which keeps each call under the API's node limit
MARGIN_M = 60.0    # roads and buildings that start just outside the area


def relation_url(relation: int) -> str:
    """A relation with its ways and nodes, as XML."""
    return f"{OSM_API}/relation/{relation}/full"


def block_urls(area: Area) -> list[tuple[str, str]]:
    """(file name, map call) for each block of the area, south to north, west to east."""
    w, s, e, n = area.bounds()
    cols = int((e - w) // BLOCK_M + (1 if (e - w) % BLOCK_M else 0))
    rows = int((n - s) // BLOCK_M + (1 if (n - s) % BLOCK_M else 0))
    out = []
    for r in range(rows):
        for c in range(cols):
            lon0, lat0 = area.projection.to_lonlat(w + c * BLOCK_M - MARGIN_M, s + r * BLOCK_M - MARGIN_M)
            lon1, lat1 = area.projection.to_lonlat(w + (c + 1) * BLOCK_M + MARGIN_M, s + (r + 1) * BLOCK_M + MARGIN_M)
            box = ",".join(f"{v:.6f}" for v in (lon0, lat0, lon1, lat1))
            out.append((f"osm-{r}-{c}.osm", f"{OSM_API}/map?bbox={box}"))
    return out

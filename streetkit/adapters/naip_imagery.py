"""USGS NAIP aerial imagery, from the National Map's image service."""

from __future__ import annotations

import urllib.error
import urllib.parse
from pathlib import Path

import numpy as np

from ..core.area import Area
from ..core.lidar import grid_bounds
from ..ports.http import HttpClient

NAIP = "https://imagery.nationalmap.gov/arcgis/rest/services/USGSNAIPImagery/ImageServer/exportImage"
PIXEL = 0.6


class NaipImagery:
    """An ImagerySource over the NAIP image service."""

    url = NAIP + " (sampled; the image is not kept)"

    def __init__(self, http: HttpClient):
        self._http = http

    def image(self, area: Area, fetched: Path) -> np.ndarray:
        """The aerial image over the area, rows from the north, RGB. Cached under `fetched`."""
        import tifffile

        path = self._cached_file(area, fetched)
        image = tifffile.imread(path)
        return np.moveaxis(image, 0, -1) if image.shape[0] == 3 else image

    def _cached_file(self, area: Area, fetched: Path, pieces: int = 3) -> Path:
        """The image as a file, fetched in pieces (the service times out on one large request)."""
        import tifffile

        w, s, e, n = grid_bounds(area)
        path = fetched / "naip.tif"
        if path.exists():
            return path
        fetched.mkdir(parents=True, exist_ok=True)
        side = int(round((e - w) / PIXEL / pieces))
        span = (e - w) / pieces
        rows = []
        for j in range(pieces):
            row = []
            for i in range(pieces):
                box = (w + i * span, n - (j + 1) * span, w + (i + 1) * span, n - j * span)
                query = {"bbox": ",".join(f"{v:.2f}" for v in box), "bboxSR": area.epsg, "imageSR": area.epsg,
                         "size": f"{side},{side}", "format": "tiff", "pixelType": "U8", "bandIds": "0,1,2",
                         "interpolation": "RSP_BilinearInterpolation", "f": "image"}
                piece = fetched / f"naip-{j}-{i}.tif"
                if not piece.exists():
                    url = NAIP + "?" + urllib.parse.urlencode(query)
                    for attempt in range(4):   # the service is slow and often times out
                        try:
                            piece.write_bytes(self._http.get(url, timeout=300))
                            break
                        except urllib.error.HTTPError:
                            if attempt == 3:
                                raise
                image = tifffile.imread(piece)
                row.append(np.moveaxis(image, 0, -1) if image.shape[0] == 3 else image)
            rows.append(np.concatenate(row, axis=1))
        tifffile.imwrite(path, np.concatenate(rows, axis=0))
        return path

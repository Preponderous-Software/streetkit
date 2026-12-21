"""A static page that shows a tileset in CesiumJS. It needs no Cesium Ion token: the globe is a plain ellipsoid."""

from __future__ import annotations

import datetime

CESIUM = "https://cdn.jsdelivr.net/npm/cesium@1.123.1/Build/Cesium"

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<link rel="stylesheet" href="{cesium}/Widgets/widgets.css">
<script src="{cesium}/Cesium.js"></script>
<style>html, body, #view {{ margin: 0; width: 100%; height: 100%; background: #101418; }}</style>
</head><body><div id="view"></div><script>
const viewer = new Cesium.Viewer("view", {{
  baseLayer: false, baseLayerPicker: false, geocoder: false, homeButton: false, sceneModePicker: false,
  navigationHelpButton: false, animation: false, timeline: false, fullscreenButton: false, infoBox: false,
  selectionIndicator: false,
}});
viewer.scene.globe.baseColor = Cesium.Color.fromCssColorString("#2a3138");
viewer.clock.currentTime = Cesium.JulianDate.fromIso8601("{noon}");
viewer.clock.shouldAnimate = false;
Cesium.Cesium3DTileset.fromUrl("tileset.json").then((tileset) => {{
  viewer.scene.primitives.add(tileset);
  const sphere = tileset.boundingSphere;
  viewer.camera.lookAt(sphere.center, new Cesium.HeadingPitchRange(0, Cesium.Math.toRadians(-50), sphere.radius * 1.5));
  viewer.camera.lookAtTransform(Cesium.Matrix4.IDENTITY);
  tileset.allTilesLoaded.addEventListener(() => {{ window.streetkitLoaded = true; }});
}});
</script></body></html>
"""


def viewer_page(title: str, centre_lon: float) -> str:
    """Page text; the clock is set to local solar noon on the summer solstice so the sun lights the tiles."""
    utc_hour = (12 - centre_lon / 15) % 24
    noon = datetime.datetime(2026, 6, 21, tzinfo=datetime.timezone.utc) + datetime.timedelta(hours=utc_hour)
    return PAGE.format(title=title, cesium=CESIUM, noon=noon.strftime("%Y-%m-%dT%H:%M:%SZ"))

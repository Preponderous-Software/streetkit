// The open sea of a tropical area ("style": "tropical", docs/TROPICAL.md), for an app that continues it past the map's edge.
#pragma once

namespace streetkit {

constexpr unsigned char kTropicalSeaSrgb[3] = {18, 86, 138};   // SEA_FAR in streetkit/core/tropical_shore.py: what the tiles' sea ends in
constexpr float kTropicalSeaLevel = 0.7f;                      // metres above the elevation's zero: ground below this is painted as water
// How far below sea level a flat sheet of that colour lies under the overview, which itself lies at least a metre under the tiles.
constexpr float kTropicalSeaDepth = 1.5f;

}  // namespace streetkit

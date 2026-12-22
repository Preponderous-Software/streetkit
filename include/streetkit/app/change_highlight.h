// What a game draws to show a building's change between eras: a column over each changed footprint, coloured by what
// happened (new green, gone red, taller amber, lower blue) and as wide as the footprint. A pure function of the change list
// and the world's origin, so a game adds the items to the ones its stream already draws and no GPU is needed to test it.
#pragma once

#include <algorithm>
#include <functional>
#include <string>
#include <vector>

#include "eras.h"
#include "strata/strata.h"

namespace streetkit::app {

constexpr float kColumnHeight = 60.0f;   // metres: tall enough to find from the air
constexpr float kMinColumn = 2.0f;       // metres across, so a shed's column can be seen

inline void changeColour(const std::string& kind, float rgba[4]) {
    const float colours[4][4] = {{0.15f, 0.85f, 0.25f, 1}, {0.9f, 0.15f, 0.15f, 1}, {1.0f, 0.65f, 0.1f, 1}, {0.2f, 0.45f, 1.0f, 1}};
    const char* const kinds[4] = {"new", "gone", "taller", "lower"};
    int at = 0;
    for (int i = 0; i < 4; ++i)
        if (kind == kinds[i]) at = i;
    std::copy(colours[at], colours[at] + 4, rgba);
}

// The columns for the changes of one step between eras (`before` to `after`), in world x, z around the stream's origin.
// `originEast`, `originNorth` are what Stream::east(0) and north(0) say; `groundAt(x, z)` gives the ground's height there.
inline std::vector<StrataRenderItem> highlightChanges(const std::vector<v2::Change>& changes, const std::string& before, const std::string& after,
                                                      double originEast, double originNorth, const std::function<float(float, float)>& groundAt) {
    std::vector<StrataRenderItem> items;
    for (const v2::Change& c : changes) {
        if (c.before != before || c.after != after) continue;
        double west = 1e18, east = -1e18, south = 1e18, north = -1e18;
        for (size_t i = 0; i + 1 < c.ring.size(); i += 2) {
            west = std::min(west, c.ring[i]), east = std::max(east, c.ring[i]);
            south = std::min(south, c.ring[i + 1]), north = std::max(north, c.ring[i + 1]);
        }
        const float x = static_cast<float>((west + east) / 2 - originEast), z = static_cast<float>(originNorth - (south + north) / 2);
        const float width = std::max(kMinColumn, static_cast<float>(east - west)), depth = std::max(kMinColumn, static_cast<float>(north - south));
        StrataRenderItem item{STRATA_PRIMITIVE_CUBE, {x, groundAt(x, z) + kColumnHeight / 2, z}, {width, kColumnHeight, depth}, {}};
        changeColour(c.kind, item.color);
        items.push_back(item);
    }
    return items;
}

}  // namespace streetkit::app

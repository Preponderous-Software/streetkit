// A tree as the Strata items it draws: a trunk, and a crown that is a ball for a broadleaf tree and a stack of flattened
// balls for a conifer. Strata draws cubes, capsules, cylinders and spheres and cannot taper one, so a conifer is built from
// squashed spheres that narrow to the top: each is a drooping bough, and the scalloped outline reads as a spruce or a
// ponderosa where stacked cylinders read as a wedding cake. A short conifer is a juniper: a few lumps, no trunk. Shared by the tile streams of format v1 and v2, which add the
// items of every tile they hold.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

#include "strata/strata.h"
#include "tile.h"
#include "walker.h"

namespace streetkit {

constexpr int kConiferBoughs = 7;
constexpr float kConiferBranchShare = 0.28f;                 // the lowest branches start this share of the height up
constexpr float kConiferBranchFloor = kEyeHeight + 0.8f;     // and never lower than this, so a walker's head clears them
constexpr float kJuniperHeight = 6.0f;   // a conifer lower than this is a juniper: a lumpy bush, not a spire
constexpr int kJuniperLumps = 4;
constexpr float kJuniperSage[3] = {0.34f, 0.40f, 0.30f};   // the dusty grey-green of juniper foliage

constexpr float kPalmTrunkWidth = 0.32f;
constexpr float kBigEvergreen = 9.0f;   // metres: a lower one is a single ball, which costs half as much

// Marks the items of a tree that is green whatever the season (weather.h): a conifer, a palm, a tropical tree. Strata's primitives are opaque and
// carry the alpha without using it, and it clamps to 1 on the way out.
constexpr float kEvergreenAlpha = 1.001f;
inline bool isEvergreen(const StrataRenderItem& item) { return item.color[3] == kEvergreenAlpha; }

// A steady 0..1 number for a place, so a forest's trees differ from one another and a tile reloads the same.
inline float treeHash(float x, float z) {
    uint32_t h = static_cast<uint32_t>(std::lround(x * 8.0f)) * 73856093u ^ static_cast<uint32_t>(std::lround(z * 8.0f)) * 19349663u;
    h ^= h >> 13;
    h *= 1274126177u;
    return static_cast<float>((h ^ (h >> 16)) & 0xFFFFu) / 65536.0f;
}

inline void appendTreeItems(const Tree& t, float offsetX, float offsetZ, std::vector<StrataRenderItem>& out) {
    const float x = t.x + offsetX, z = t.z + offsetZ;
    if (t.palm()) {   // where palms.h cannot draw it: a bare trunk with a flat tuft on top
        const float r = t.crownRadius(), tuft = r * 0.7f, trunk = t.height - tuft * 0.5f;
        out.push_back({STRATA_PRIMITIVE_CYLINDER, {x, t.y + trunk * 0.5f, z}, {kPalmTrunkWidth, trunk * 0.5f, kPalmTrunkWidth}, {0.21f, 0.165f, 0.12f, 1}});
        out.push_back({STRATA_PRIMITIVE_SPHERE, {x, t.y + t.height - tuft * 0.5f, z}, {r * 1.7f, tuft, r * 1.7f}, {t.r, t.g, t.b, kEvergreenAlpha}});
        return;
    }
    if (t.shape == TreeShape::Evergreen) {   // a broad, flat umbrella on a trunk that shows; a big tree has a second layer to it
        const float crown = std::min(t.height * 0.62f, t.crownRadius() * 1.3f), wide = t.crownRadius() * 2, tone = 0.88f + 0.24f * treeHash(t.x, t.z);
        const float trunk = t.height - crown * 0.6f, thick = std::max(kTrunkRadius, t.height * 0.05f);
        out.push_back({STRATA_PRIMITIVE_CYLINDER, {x, t.y + trunk * 0.5f, z}, {thick, trunk * 0.5f, thick}, {0.12f, 0.085f, 0.055f, 1}});
        if (t.height < kBigEvergreen) {
            out.push_back({STRATA_PRIMITIVE_SPHERE, {x, t.y + t.height - crown * 0.5f, z}, {wide, crown, wide}, {t.r * tone, t.g * tone, t.b * tone, kEvergreenAlpha}});
            return;
        }
        out.push_back({STRATA_PRIMITIVE_SPHERE, {x, t.y + t.height - crown * 0.62f, z}, {wide, crown * 0.76f, wide}, {t.r * tone * 0.85f, t.g * tone * 0.85f, t.b * tone * 0.85f, kEvergreenAlpha}});
        out.push_back({STRATA_PRIMITIVE_SPHERE, {x, t.y + t.height - crown * 0.36f, z}, {wide * 0.74f, crown * 0.72f, wide * 0.74f}, {t.r * tone, t.g * tone, t.b * tone, kEvergreenAlpha}});
        return;
    }
    if (!t.conifer()) {
        const float trunk = t.height * 0.45f, crown = t.height * 0.7f;
        out.push_back({STRATA_PRIMITIVE_CYLINDER, {x, t.y + trunk * 0.5f, z}, {kTrunkRadius, trunk * 0.5f, kTrunkRadius}, {0.105f, 0.065f, 0.034f, 1}});
        out.push_back({STRATA_PRIMITIVE_SPHERE, {x, t.y + t.height - crown * 0.5f, z}, {t.crown * 2, crown, t.crown * 2}, {t.r, t.g, t.b, 1}});   // a sphere is 1 across
        return;
    }
    if (t.height < kJuniperHeight) {   // one-seed and Rocky Mountain juniper: a mound of rounded clumps, crown to the ground
        const float tone = 0.85f + 0.25f * treeHash(t.x, t.z);
        const float width = std::clamp(t.crownRadius() * 2, t.height * 0.8f, t.height * 1.2f);
        const float turn = 6.2832f * treeHash(t.z, t.x);
        for (int i = 0; i < kJuniperLumps; ++i) {   // one low central clump, then smaller ones around and above it
            const float k = static_cast<float>(i) / (kJuniperLumps - 1);   // 0 for the first, 1 for the last
            const float a = turn + 2.4f * static_cast<float>(i);           // golden-angle steps, so clumps never line up
            const float off = i == 0 ? 0.0f : width * 0.24f;
            const float lumpW = width * (0.7f - 0.22f * k), lumpH = t.height * (0.62f - 0.12f * k);
            const float centre = std::min(lumpH * 0.5f + t.height * 0.3f * k, t.height - lumpH * 0.5f);
            const float light = tone * (0.84f + 0.16f * k);                  // shaded low, lit on top
            out.push_back({STRATA_PRIMITIVE_SPHERE, {x + off * std::cos(a), t.y + centre, z + off * std::sin(a)}, {lumpW, lumpH, lumpW},
                           {std::min((0.5f * t.r + 0.5f * kJuniperSage[0]) * light, 1.0f), std::min((0.5f * t.g + 0.5f * kJuniperSage[1]) * light, 1.0f),
                            std::min((0.5f * t.b + 0.5f * kJuniperSage[2]) * light, 1.0f), kEvergreenAlpha}});   // half sage: grey-green
        }
        return;
    }
    const float base = std::max(t.height * kConiferBranchShare, kConiferBranchFloor), span = std::max(t.height - base, 0.5f);
    const float trunk = base + span * 0.35f;
    out.push_back({STRATA_PRIMITIVE_CYLINDER, {x, t.y + trunk * 0.5f, z}, {kTrunkRadius, trunk * 0.5f, kTrunkRadius}, {0.105f, 0.065f, 0.034f, 1}});
    const float tone = 0.9f + 0.2f * treeHash(t.x, t.z);   // each tree a little lighter or darker than the next
    const float bough = span / kConiferBoughs;
    for (int i = 0; i < kConiferBoughs; ++i) {
        const float up = (static_cast<float>(i) + 0.5f) / kConiferBoughs;   // 0 at the lowest bough, 1 at the top
        const float width = t.crownRadius() * 2 * std::max(1.0f - up * 0.92f, 0.12f);
        const float light = tone * (0.82f + 0.3f * up);                       // shaded below, lit above
        out.push_back({STRATA_PRIMITIVE_SPHERE, {x, t.y + base + span * up, z}, {width, bough * 2.1f, width},
                       {std::min(t.r * light, 1.0f), std::min(t.g * light, 1.0f), std::min(t.b * light, 1.0f), kEvergreenAlpha}});
    }
}

}  // namespace streetkit

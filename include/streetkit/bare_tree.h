// A broadleaf tree without leaves, as wide lines: a leader up the middle and limbs that leave the trunk and spread up and
// out, and, for trees near the viewer, fine twigs on the limbs that make a faint crown. Strata's primitives cannot be
// tilted, so the branches are lines (a camera-facing quad each, in a browser too). Every number comes from the tree's own
// number, so a tree has the same branches every time. Pure apart from Strata's vertex type.
#pragma once

#include <cmath>
#include <cstdint>
#include <vector>

#include <strata/strata.h>

#include "night.h"
#include "weather.h"

namespace streetkit {

constexpr int kLimbs = 6, kTwigsPerLimb = 3;
constexpr float kTwigReach = 90;   // metres from the viewer within which a bare tree has its fine twigs
constexpr float kLeaderWidth = 0.20f, kLimbWidth = 0.11f, kTwigWidth = 0.035f;   // metres

// Appends the branches of a crown whose ellipsoid is centred at `centre` with the given radius and height. They start on the
// trunk's axis, a tenth of the way up the crown, which is inside the trunk. `twigs` adds the fine ones.
inline void bareTreeLines(const float centre[3], float radius, float tall, uint32_t tree, bool twigs, const float wood[3],
                          std::vector<StrataWideLineVertex>& out) {
    auto number = [&](uint32_t k) { return static_cast<float>(mixHash(tree, k) & 0xffff) / 65536.0f; };   // [0, 1)
    auto segment = [&](const float a[3], const float b[3], float width, float alpha, float pixels) {
        for (const float* p : {a, b}) {
            StrataWideLineVertex v{};
            for (int c = 0; c < 3; ++c) {
                v.position[c] = p[c];
                v.color[c] = wood[c];
            }
            v.color[3] = alpha;
            v.width_pixels = pixels;
            v.world_width = width;
            out.push_back(v);
        }
    };
    const float base[3] = {centre[0], centre[1] - tall * 0.4f, centre[2]};
    const float top[3] = {centre[0] + (number(1) - 0.5f) * radius * 0.3f, centre[1] + tall * 0.5f, centre[2] + (number(2) - 0.5f) * radius * 0.3f};
    segment(base, top, kLeaderWidth, 1, 1.5f);
    const float turn = number(3) * 6.2831853f;
    for (int k = 0; k < kLimbs; ++k) {
        const uint32_t salt = 10 + static_cast<uint32_t>(k) * 8;
        const float along = 0.04f + 0.38f * (static_cast<float>(k) + number(salt)) / kLimbs;   // up the leader, as a share of the crown
        const float angle = turn + (static_cast<float>(k) + 0.3f * number(salt + 1)) * 6.2831853f / kLimbs;
        const float reach = radius * (0.55f + 0.4f * number(salt + 2)), rise = tall * (0.30f + 0.2f * number(salt + 3));
        const float from[3] = {base[0] + (top[0] - base[0]) * along / 0.9f, base[1] + tall * along, base[2] + (top[2] - base[2]) * along / 0.9f};
        const float to[3] = {from[0] + std::cos(angle) * reach, std::min(from[1] + rise, centre[1] + tall * 0.5f), from[2] + std::sin(angle) * reach};
        segment(from, to, kLimbWidth, 1, 1.0f);
        if (!twigs) continue;
        for (int t = 0; t < kTwigsPerLimb; ++t) {
            const uint32_t s2 = salt + 4 + static_cast<uint32_t>(t);
            const float at = 0.45f + 0.18f * static_cast<float>(t);   // along the limb
            const float start[3] = {from[0] + (to[0] - from[0]) * at, from[1] + (to[1] - from[1]) * at, from[2] + (to[2] - from[2]) * at};
            const float fan = angle + (static_cast<float>(t) - 1.0f) * 0.9f + (number(s2) - 0.5f) * 0.5f, length = reach * (0.25f + 0.2f * number(s2 + 40));
            const float end[3] = {start[0] + std::cos(fan) * length, start[1] + length * (0.5f + 0.6f * number(s2 + 80)), start[2] + std::sin(fan) * length};
            segment(start, end, kTwigWidth, 0.8f, 1.0f);
        }
    }
}

}  // namespace streetkit

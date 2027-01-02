// The night of a place whose buildings are drawn with their real panes (the tropical style, docs/TROPICAL.md): the glass itself
// lights, a room at a time, and so do the globes of garden lamps, each with a pool of light on the ground. night.h, in contrast,
// puts windows of its own on plain walls. Both are told from the rest of a building mesh by their colour. Pure: tested without a GPU.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <iterator>
#include <vector>

#include "night.h"
#include "tile.h"

namespace streetkit {

constexpr uint8_t kGlassSrgb[3][3] = {{78, 92, 106}, {74, 82, 88}, {142, 147, 145}};   // GLASS in streetkit/core/buildings.py, RECESS in tropical_buildings.py, DOOR in tropical_hotels.py
constexpr uint8_t kGlobeSrgb[3] = {240, 240, 232};                    // GLOBE in streetkit/core/tropical_garden.py
constexpr uint32_t kLitRooms = 46;         // in a hundred
constexpr float kRoomWidth = 4.2f;         // metres of a long pane to a room: BAY_M in tropical_hotels.py
constexpr float kRoomSide = 4.0f, kRoomHeight = 2.7f;   // panes in the same box of this size belong to one room
constexpr float kGlassLift = 0.06f, kGlobeLift = 0.008f;   // metres in front of the pane, and round a globe, which has corners
constexpr float kGlobePoolLift = 0.23f;    // just over a path
constexpr float kGlobeApart = 3.5f;        // globes nearer than this share a pool
constexpr float kGlobeHighest = 3.2f;      // metres above the ground: a higher one lights no ground

inline bool faceIs(const TileMesh& m, uint32_t first, const uint8_t rgb[3]) {
    const size_t at = static_cast<size_t>(first) * 4;
    return at + 2 < m.colors.size() && m.colors[at] == rgb[0] && m.colors[at + 1] == rgb[1] && m.colors[at + 2] == rgb[2];
}

// Calls visit(first vertex, outward east, outward south) for every upright face of four corners in the mesh: bottom, bottom, top, top.
template <typename Visit>
void eachUprightFace(const TileMesh& m, const Visit& visit) {
    for (size_t t = 0; t + 5 < m.indices.size();) {
        const uint32_t first = m.indices[t];
        size_t count = 1;
        for (t += 3; t + 2 < m.indices.size() && m.indices[t] == first; t += 3) ++count;
        if (count != 2 || (static_cast<size_t>(first) + 4) * 3 > m.positions.size() || (static_cast<size_t>(first) + 1) * 4 > m.normals.size()) continue;
        const int8_t* n = &m.normals[static_cast<size_t>(first) * 4];
        if (std::abs(static_cast<int>(n[1])) <= 12) visit(first, static_cast<float>(n[0]) / 127.0f, static_cast<float>(n[2]) / 127.0f);
    }
}

// When a room lights, as a stage of windowStageLevel, for one of sixteen equal chances. At sunset a hotel's rooms are still dark but for one here
// and there, and most come on in the quarter of an hour after it.
inline int roomStage(uint32_t chance) { return chance == 0 ? 2 : chance < 5 ? kWindowStages - 2 : kWindowStages - 1; }

// The glow of a tile's panes and globes, world positions being tile positions plus (ox, oz). A room is lit or dark for good, and its
// place decides which. Drawn with the windows' texture, as litWindows is.
inline GlowMesh litGlass(const TileMesh& buildings, float ox, float oz) {
    GlowMesh out;
    const auto& p = buildings.positions;
    eachUprightFace(buildings, [&](uint32_t first, float nx, float nz) {
        const bool globe = faceIs(buildings, first, kGlobeSrgb);
        if (!globe && std::none_of(std::begin(kGlassSrgb), std::end(kGlassSrgb), [&](const auto& rgb) { return faceIs(buildings, first, rgb); })) return;
        const float* a = &p[static_cast<size_t>(first) * 3];   // a and b along the foot, c and d above them
        const float *b = a + 3, *c = a + 6, *d = a + 9;
        const float length = std::hypot(b[0] - a[0], b[2] - a[2]);
        const int rooms = globe ? 1 : std::max(1, static_cast<int>(std::lround(length / kRoomWidth)));
        const float normal[3] = {nx, 0, nz}, lift = globe ? kGlobeLift : kGlassLift;
        for (int k = 0; k < rooms; ++k) {
            if (out.indices.size() / 6 >= kMostWindows) return;
            const float from = (static_cast<float>(k) + (rooms > 1 ? 0.04f : 0.0f)) / static_cast<float>(rooms), to = (static_cast<float>(k + 1) - (rooms > 1 ? 0.04f : 0.0f)) / static_cast<float>(rooms);
            float color[3] = {1.0f, 0.80f, 0.48f}, u = 0.5f / kWindowStages;
            if (!globe) {
                const float mid = (from + to) * 0.5f, x = a[0] + (b[0] - a[0]) * mid + ox, z = a[2] + (b[2] - a[2]) * mid + oz;
                const auto box = [](float at, float side) { return static_cast<uint32_t>(static_cast<int32_t>(std::floor(at / side))); };
                const uint32_t room = mixHash(mixHash(mixHash(2166136261u, box(x - nx, kRoomSide)), box(z - nz, kRoomSide)), box(a[1] + 0.4f, kRoomHeight));
                if (room % 100 >= kLitRooms) continue;
                const float warmth = static_cast<float>(room >> 8 & 63) / 63.0f, bright = 0.62f + 0.38f * static_cast<float>(room >> 20 & 31) / 31.0f;
                color[0] = bright, color[1] = (0.62f + 0.16f * warmth) * bright, color[2] = (0.28f + 0.26f * warmth) * bright;
                u = (static_cast<float>(roomStage(room >> 16 & 15)) + 0.5f) / kWindowStages;
            }
            const uint32_t v = static_cast<uint32_t>(out.vertices());
            const auto corner = [&](const float* l, const float* r, float share) {
                out.vertex(l[0] + (r[0] - l[0]) * share + nx * lift + ox, l[1] + (r[1] - l[1]) * share, l[2] + (r[2] - l[2]) * share + nz * lift + oz, normal, color, u, 0.5f);
            };
            corner(a, b, from);
            corner(a, b, to);
            corner(d, c, to);
            corner(d, c, from);
            out.indices.insert(out.indices.end(), {v, v + 1, v + 2, v, v + 2, v + 3});
        }
    });
    return out;
}

// Adds the pools of light under a tile's globes. height(x, z) is the ground.
template <typename Height>
void addGlobePools(GlowMesh& out, const TileMesh& buildings, float ox, float oz, Height&& height) {
    struct Spot {
        float x, z;
    };
    std::vector<Spot> lit;
    eachUprightFace(buildings, [&](uint32_t first, float, float) {
        if (!faceIs(buildings, first, kGlobeSrgb)) return;
        const float* a = &buildings.positions[static_cast<size_t>(first) * 3];
        const float x = a[0] + ox, z = a[2] + oz, high = a[1] - height(x, z);
        if (high > kGlobeHighest || lit.size() >= kMostLampsPerTile) return;
        if (std::any_of(lit.begin(), lit.end(), [&](const Spot& s) { return std::hypot(s.x - x, s.z - z) < kGlobeApart; })) return;
        lit.push_back({x, z});
        addPool(out, x, z, height, std::clamp(2.4f + 2.2f * high, 3.2f, 8.0f), kGlobePoolLift);
    });
}

}  // namespace streetkit

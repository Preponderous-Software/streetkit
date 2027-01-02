// The meshes of a spreading tree: a broad tree much wider than it is high for its crown, as a monkeypod (Samanea saman) is. A short
// trunk parts into long limbs that carry flat pads of fine leaves, with the sky between them. Drawn by BroadField (broad_trees.h).
#pragma once

#include <array>
#include <cmath>
#include <cstdint>

#include "plant_mesh.h"

namespace streetkit {

constexpr float kSpreadShare = 0.6f;        // a crown with at least this share of the tree's height for its radius is a spreading one
constexpr float kSpreadRadius = 9.0f;       // metres: and none narrower than this
constexpr float kSpreadDetail = 140.0f;     // metres: nearer ones have limbs and pads, which show from far
constexpr int kSpreadPads = 12, kSpreadLeaves = 24;   // pads of leaves, and the sprays that stand out of each

// A flat pad of the crown: where its middle is, and how wide and how thick it is. The tree is one crown radius wide and one metre tall.
struct SpreadPad {
    float x, y, z, wide, thick;
};
inline SpreadPad spreadPad(int i) {
    if (i == 0) return {0.05f, 0.86f, 0.0f, 0.36f, 0.14f};
    const bool inner = i <= 4;
    const float a = inner ? 1.5708f * static_cast<float>(i) + 0.4f : 0.8976f * static_cast<float>(i - 5), wobble = 0.05f * std::sin(5.1f * static_cast<float>(i));
    const float out = (inner ? 0.40f : 0.72f) + wobble;
    return {out * std::cos(a), (inner ? 0.80f : 0.68f) + 1.1f * wobble, out * std::sin(a), (inner ? 0.33f : 0.28f) + 0.5f * wobble, inner ? 0.13f : 0.12f};
}

// Bark, divided by an ordinary crown's colour, which the copy's tint multiplies back.
constexpr std::array<float, 3> kSpreadBark = {0.92f, 0.46f, 0.88f};

// A limb from one point to another, round enough at a distance and open at its ends.
inline void addSpreadLimb(PlantMesh& m, int sides, const std::array<float, 3>& from, const std::array<float, 3>& to, float thick, float thin) {
    const uint32_t first = static_cast<uint32_t>(m.positions.size() / 3), up = static_cast<uint32_t>(sides);
    for (int end = 0; end < 2; ++end)
        for (int k = 0; k < sides; ++k) {
            const float a = 6.2831853f * static_cast<float>(k) / static_cast<float>(sides), r = end ? thin : thick;
            const std::array<float, 3>& p = end ? to : from;
            m.vertex({p[0] + r * std::cos(a), p[1] + (end ? 0.6f * r * std::sin(a) : 0.0f), p[2] + r * std::sin(a)}, {std::cos(a), 0.2f, std::sin(a)}, kSpreadBark);
        }
    for (uint32_t k = 0; k < up; ++k) {
        const uint32_t a = first + k, b = first + (k + 1) % up;
        m.quad(a, a + up, b + up, b);
    }
}

// The lumpy lens of one pad: lit above, dark below.
inline void addSpreadPad(PlantMesh& m, const SpreadPad& p, int around, int part) {
    const uint32_t top = m.vertex({p.x, p.y + p.thick, p.z}, {0, 1, 0}, {1.15f, 1.02f, 1.1f}), under = m.vertex({p.x, p.y - 0.45f * p.thick, p.z}, {0, -1, 0}, {0.85f, 0.85f, 0.85f});
    const uint32_t ring = under + 1, n = static_cast<uint32_t>(around);
    for (int row = 0; row < 2; ++row)
        for (int k = 0; k < around; ++k) {
            const float a = 6.2831853f * static_cast<float>(k) / static_cast<float>(around), lump = (k % 2 ? 0.72f : 0.98f) + 0.26f * std::fabs(std::sin(7.3f * static_cast<float>(part) + 2.7f * static_cast<float>(k)));
            const float r = p.wide * lump * (row ? 1.0f : 0.62f), y = row ? p.y + 0.25f * p.thick * (lump - 1.0f) : p.y + 0.78f * p.thick * lump, light = (row ? 0.9f : 1.1f) * (0.72f + 0.3f * lump);
            m.vertex({p.x + r * std::cos(a), y, p.z + r * std::sin(a)}, {std::cos(a), row ? 0.5f : 1.6f, std::sin(a)}, {light, 0.86f * light, light});
        }
    for (uint32_t k = 0; k < n; ++k) {
        const uint32_t a = ring + k, b = ring + (k + 1) % n;
        m.indices.insert(m.indices.end(), {top, b, a});
        m.quad(a, b, b + n, a + n);
        m.indices.insert(m.indices.end(), {under, a + n, b + n});
    }
}

// Sprays of fine leaves at the rim and on top of a pad: narrow rhombuses that lie almost flat.
inline void addSpreadLeaves(PlantMesh& m, const SpreadPad& p, int part) {
    for (int i = 0; i < kSpreadLeaves; ++i) {
        const float a = 2.39996f * static_cast<float>(i) + static_cast<float>(part), rim = 0.50f + 0.50f * std::fabs(std::sin(3.7f * static_cast<float>(i + part)));
        const std::array<float, 3> out = {std::cos(a), 0, std::sin(a)}, side = {-out[2], 0, out[0]};
        const float x = p.x + p.wide * rim * out[0], z = p.z + p.wide * rim * out[2], y = p.y + p.thick * 0.95f * (0.95f - rim * rim), long_ = 0.07f, wide = 0.016f;
        const float light = 1.0f + 0.45f * std::fabs(std::sin(1.9f * static_cast<float>(i) + static_cast<float>(part)));
        const std::array<float, 3> rgb = {light * 1.1f, light * 0.9f, light}, n = {0.4f * out[0], 1, 0.4f * out[2]};
        const uint32_t foot = m.vertex({x, y, z}, n, rgb), left = m.vertex({x + 0.5f * long_ * out[0] + wide * side[0], y + 0.025f, z + 0.5f * long_ * out[2] + wide * side[2]}, n, rgb),
                       tip = m.vertex({x + long_ * out[0], y - 0.01f, z + long_ * out[2]}, n, rgb), right = m.vertex({x + 0.5f * long_ * out[0] - wide * side[0], y + 0.025f, z + 0.5f * long_ * out[2] - wide * side[2]}, n, rgb);
        m.quad(foot, left, tip, right);
    }
}

inline PlantMesh spreadNearMesh() {
    PlantMesh m;
    const std::array<float, 3> fork = {0.02f, 0.17f, 0.01f};
    addSpreadLimb(m, 7, {0, 0, 0}, fork, 0.052f, 0.044f);
    for (int k = 0; k < 4; ++k) {                                   // a bough to each pad of the inner ring, and from its elbow on to the outer ones
        const SpreadPad p = spreadPad(k + 1);
        const std::array<float, 3> elbow = {0.62f * p.x, 0.48f, 0.62f * p.z};
        addSpreadLimb(m, 5, fork, elbow, 0.036f, 0.024f);
        addSpreadLimb(m, 4, elbow, {p.x, p.y, p.z}, 0.022f, 0.009f);
    }
    for (int i = 5; i < kSpreadPads; ++i) {
        const SpreadPad p = spreadPad(i);
        float nearest = 9;
        std::array<float, 3> from = fork;
        for (int k = 1; k <= 4; ++k) {
            const SpreadPad q = spreadPad(k);
            const float d = std::hypot(q.x - p.x, q.z - p.z);
            if (d < nearest) nearest = d, from = {0.62f * q.x, 0.48f, 0.62f * q.z};
        }
        addSpreadLimb(m, 4, from, {p.x, p.y, p.z}, 0.020f, 0.008f);
    }
    for (int i = 0; i < kSpreadPads; ++i) {
        addSpreadPad(m, spreadPad(i), 10, i);
        addSpreadLeaves(m, spreadPad(i), i);
    }
    return m;
}

// One wide lens over a forked trunk, as wide as the pads reach.
inline PlantMesh spreadFarMesh() {
    PlantMesh m;
    addSpreadLimb(m, 3, {0, 0, 0}, {0, 0.2f, 0}, 0.07f, 0.06f);
    for (int k = 0; k < 3; ++k) {
        const float a = 2.0944f * static_cast<float>(k) + 0.4f;
        addSpreadLimb(m, 3, {0, 0.17f, 0}, {0.5f * std::cos(a), 0.68f, 0.5f * std::sin(a)}, 0.045f, 0.02f);
    }
    addSpreadPad(m, {0, 0.69f, 0, 0.86f, 0.31f}, 12, 1);
    return m;
}

}  // namespace streetkit

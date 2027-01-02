// Grain for the ground and the roads near the viewer: a small picture, the same everywhere, that the colour of a surface is multiplied
// by. The blades of a lawn, grains of sand and the stones in asphalt are finer than any tile holds, and without them a surface is
// flat paint up close. Further off the picture's mipmaps run together to its mean, so nothing has to fade. Pure, but for SurfaceGrain.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

#include "strata/strata.h"

namespace streetkit {

struct GrainKind {
    int texels;       // of its picture, each way: a power of two
    float metres;     // that it covers; a tile's side should be a whole number of them, so that there is no seam between two tiles
    float contrast;   // one standard deviation, as a share of the mean
    float weights[5]; // of the lumps 1, 2, 4, 8 and 16 texels wide. Wider ones would show that the picture repeats.
    uint32_t seed;
};
constexpr GrainKind kGroundGrain = {512, 4.0f, 0.14f, {0.8f, 1.0f, 0.75f, 0.40f, 0.25f}, 11};
constexpr GrainKind kRoadGrain = {256, 2.0f, 0.085f, {1.0f, 0.8f, 0.35f, 0.2f, 0.2f}, 23};
constexpr float kGrainMean = 0.6f;   // what the picture comes to on average: a texel can only darken, so the colour under it is lifted by 1 / mean

inline float grainChance(uint32_t x, uint32_t y, uint32_t salt) {
    uint32_t h = x * 374761393u + y * 668265263u + salt * 2246822519u;
    h = (h ^ (h >> 13)) * 1274126177u;
    return static_cast<float>((h ^ (h >> 16)) >> 8) / 16777216.0f;
}

// The picture as RGBA bytes, grey. It repeats without a seam, and its mean is kGrainMean to within a byte.
inline std::vector<uint8_t> grainPicture(const GrainKind& kind) {
    const uint32_t n = static_cast<uint32_t>(kind.texels);
    std::vector<float> sum(static_cast<size_t>(n) * n, 0.0f);
    for (uint32_t octave = 0; octave < 5; ++octave) {
        const uint32_t step = 1u << octave, cells = n / step, salt = kind.seed + octave;
        for (uint32_t y = 0; y < n; ++y) {
            const uint32_t cy = y / step, dy = (cy + 1) % cells;
            const float v = static_cast<float>(y % step) / static_cast<float>(step), fy = v * v * (3 - 2 * v);
            for (uint32_t x = 0; x < n; ++x) {
                const uint32_t cx = x / step, dx = (cx + 1) % cells;
                const float u = static_cast<float>(x % step) / static_cast<float>(step), fx = u * u * (3 - 2 * u);
                const float top = grainChance(cx, cy, salt) + (grainChance(dx, cy, salt) - grainChance(cx, cy, salt)) * fx;
                const float low = grainChance(cx, dy, salt) + (grainChance(dx, dy, salt) - grainChance(cx, dy, salt)) * fx;
                sum[static_cast<size_t>(y) * n + x] += kind.weights[octave] * (top + (low - top) * fy - 0.5f);
            }
        }
    }
    double mean = 0, square = 0;
    for (float v : sum) mean += static_cast<double>(v), square += static_cast<double>(v) * static_cast<double>(v);
    mean /= static_cast<double>(sum.size());
    const double spread = std::sqrt(std::max(1e-12, square / static_cast<double>(sum.size()) - mean * mean));
    std::vector<uint8_t> rgba(sum.size() * 4, 255);
    for (size_t i = 0; i < sum.size(); ++i) {
        const float off = std::clamp(static_cast<float>((static_cast<double>(sum[i]) - mean) / spread), -2.5f, 2.5f);
        const uint8_t v = static_cast<uint8_t>(std::lround(255 * std::clamp(kGrainMean * (1 + kind.contrast * off), 0.0f, 1.0f)));
        rgba[i * 4] = rgba[i * 4 + 1] = rgba[i * 4 + 2] = v;
    }
    return rgba;
}

// Lays a picture over a surface seen from above: a pair of texture coordinates for each vertex, from where it is in its tile, whose
// corner is at (ox, oz), and its colour lifted by what the picture takes away.
inline std::vector<float> layGrain(const GrainKind& kind, const std::vector<float>& positions, std::vector<float>& colours, float ox, float oz) {
    std::vector<float> uvs;
    uvs.reserve(positions.size() / 3 * 2);
    for (size_t i = 0; i < positions.size(); i += 3) uvs.insert(uvs.end(), {(positions[i] - ox) / kind.metres, (positions[i + 2] - oz) / kind.metres});
    for (float& c : colours) c /= kGrainMean;
    return uvs;
}

// The two pictures on the GPU, for as long as the engine lives.
struct SurfaceGrain {
    uint32_t ground = 0, road = 0;
    bool created() const { return ground != 0; }
    bool create(StrataEngine* engine) {
        auto one = [&](const GrainKind& kind, uint32_t& id) {
            const std::vector<uint8_t> picture = grainPicture(kind);
            return strata_create_texture_rgba8(engine, kind.texels, kind.texels, picture.data(), STRATA_TEXTURE_MIPMAPS, &id) == STRATA_OK;
        };
        return one(kGroundGrain, ground) && one(kRoadGrain, road);
    }
};

}  // namespace streetkit

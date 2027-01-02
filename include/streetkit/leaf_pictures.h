// Pictures of leaves for the plants near the viewer (palms.h, broad_trees.h): a palm's frond with its leaflets, a twig with its
// leaves, and a clump of them. Each lies on a card of two triangles or a few, and what is not leaf is cut out of it, so that a crown has the fine edge and
// the gaps of a real one for fewer triangles than leaves that are cut from the mesh. Pure.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

namespace streetkit {

struct LeafPicture {
    int wide = 0, high = 0;
    std::vector<uint8_t> rgba;   // grey, as a share of the plant's own colour; alpha 0 where there is no leaf
};

// The first corner of each picture is solid white, for the parts of a mesh that have no picture: trunk, limbs and the heart of a crown
// all have the texture coordinates (kSolidAt, kSolidAt). A card takes its own from kCardFrom to 1, clear of that corner.
constexpr int kSolidTexels = 8;
constexpr float kCardFrom = 0.07f, kSolidAt = 0.02f;
constexpr float kLeafCut = 0.34f;     // the alpha under which a texel is cut out: low, so that leaves seen small do not thin out
constexpr float kLeafMean = 0.85f;    // how light the leaves are on average; the colours of the cards are lifted by 1 / mean

inline float leafChance(int part, uint32_t salt) {
    uint32_t h = static_cast<uint32_t>(part) * 2654435761u ^ salt * 40503u;
    h = (h ^ (h >> 15)) * 2246822519u;
    h = (h ^ (h >> 13)) * 3266489917u;
    return static_cast<float>((h ^ (h >> 16)) & 0xFFFFu) / 65536.0f;
}

// A narrow leaf from (x0, y0) to (x1, y1), all in texels, `half` wide at its widest, which is `at` along it. What it covers becomes `tone`.
inline void paintLeaf(LeafPicture& p, float x0, float y0, float x1, float y1, float half, float at, float tone) {
    const float dx = x1 - x0, dy = y1 - y0, length = std::max(std::hypot(dx, dy), 1e-3f);
    const int left = std::max(0, static_cast<int>(std::min(x0, x1) - half - 1)), right = std::min(p.wide - 1, static_cast<int>(std::max(x0, x1) + half + 2));
    const int top = std::max(0, static_cast<int>(std::min(y0, y1) - half - 1)), low = std::min(p.high - 1, static_cast<int>(std::max(y0, y1) + half + 2));
    for (int y = top; y <= low; ++y)
        for (int x = left; x <= right; ++x) {
            const float px = static_cast<float>(x) + 0.5f - x0, py = static_cast<float>(y) + 0.5f - y0;
            const float along = (px * dx + py * dy) / (length * length), across = std::fabs(px * dy - py * dx) / length;
            if (along < 0 || along > 1) continue;
            const float full = half * (along < at ? std::sqrt(along / at) : std::sqrt(std::max(0.0f, 1 - (along - at) / (1 - at))));
            const float cover = std::clamp(full - across + 0.5f, 0.0f, 1.0f);
            uint8_t* texel = &p.rgba[static_cast<size_t>(y * p.wide + x) * 4];
            if (cover * 255 <= static_cast<float>(texel[3]) && cover < 0.5f) continue;
            const float vein = across < 0.16f * half ? 1.10f : 1.0f;    // the light rib in its middle
            const uint8_t grey = static_cast<uint8_t>(255 * std::clamp(tone * vein, 0.0f, 1.0f));
            texel[0] = texel[1] = texel[2] = grey;
            texel[3] = std::max(texel[3], static_cast<uint8_t>(255 * cover));
        }
}

inline LeafPicture leafPicture(int wide, int high) {
    LeafPicture p;
    p.wide = wide, p.high = high;
    p.rgba.assign(static_cast<size_t>(wide * high) * 4, 0);
    for (size_t i = 0; i < p.rgba.size(); i += 4) p.rgba[i] = p.rgba[i + 1] = p.rgba[i + 2] = static_cast<uint8_t>(255 * kLeafMean);   // so that no dark rim bleeds in at the edges
    return p;
}
inline void paintSolid(LeafPicture& p) {
    for (int y = 0; y < kSolidTexels; ++y)
        for (int x = 0; x < kSolidTexels; ++x)
            for (size_t c = 0; c < 4; ++c) p.rgba[static_cast<size_t>(y * p.wide + x) * 4 + c] = 255;
}

// A coconut palm's frond from its foot (left) to its tip, as wide as the card: leaflets that lean forward from both sides of the rib.
inline LeafPicture frondPicture() {
    LeafPicture p = leafPicture(256, 128);
    constexpr int kLeaflets = 38;
    const float from = kCardFrom * 256, run = 256 - from, middle = (kCardFrom + 1) * 64, reach = 128 - middle - 1;
    for (int i = 0; i < kLeaflets; ++i)
        for (int side = 0; side < 2; ++side) {
            const int part = i * 2 + side;
            const float t = (static_cast<float>(i) + 0.3f + 0.5f * leafChance(part, 1)) / kLeaflets, out = reach * (0.84f + 0.16f * leafChance(part, 2));
            const float x = from + run * (0.05f + 0.90f * t), lean = run * (0.045f + 0.05f * leafChance(part, 3) + 0.05f * t), way = side ? 1.0f : -1.0f;
            paintLeaf(p, x, middle, std::min(x + lean, 255.5f), middle + way * out, 3.5f, 0.3f, 0.66f + 0.30f * leafChance(part, 4));
        }
    paintLeaf(p, from, middle, 255, middle, 2.4f, 0.05f, 0.95f);
    paintSolid(p);
    return p;
}

// A twig from the middle of the card's foot (top row) to the far side, with broad leaves all round it.
inline LeafPicture twigPicture() {
    LeafPicture p = leafPicture(128, 128);
    constexpr int kLeaves = 34;
    const float from = kCardFrom * 128, middle = (kCardFrom + 1) * 64;
    paintLeaf(p, middle, from, middle, 118, 1.6f, 0.05f, 0.55f);
    for (int i = 0; i < kLeaves; ++i) {
        // Two rows of leaves on each side: some at the twig, some at the end of stalks that are too thin to see.
        const float t = static_cast<float>(i) / (kLeaves - 1), side = i % 2 ? 1.0f : -1.0f, off = i % 4 < 2 ? 0.0f : 20.0f + 8 * leafChance(i, 5), y = from + 4 + 92 * t;
        const float a = side * (1.30f - 1.10f * t + 0.7f * (leafChance(i, 1) - 0.5f)), length = 25 + 9 * leafChance(i, 2), x = middle + side * off * (1 - 0.5f * t);
        paintLeaf(p, x, y, x + length * std::sin(a), std::min(y + length * std::cos(a), 127.0f), 5.4f + 1.8f * leafChance(i, 3), 0.45f, 0.60f + 0.38f * leafChance(i, 4));
    }
    paintSolid(p);
    return p;
}

// A clump of many small leaves with a ragged edge, for the trees too far off to show one twig.
inline LeafPicture clumpPicture() {
    LeafPicture p = leafPicture(128, 128);
    constexpr int kLeaves = 110;
    const float middle = (kCardFrom + 1) * 64, reach = 128 - middle;
    for (int i = 0; i < kLeaves; ++i) {
        const float a = 2.39996f * static_cast<float>(i), out = reach * 0.84f * std::sqrt(1 - static_cast<float>(i) / kLeaves);   // the outermost first, the others over them
        const float turn = a + 1.6f * (leafChance(i, 1) - 0.5f), half = 7 + 4 * leafChance(i, 2), x = middle + out * std::cos(a), y = middle + out * std::sin(a);
        paintLeaf(p, x - half * std::cos(turn), y - half * std::sin(turn), x + half * std::cos(turn), y + half * std::sin(turn), 3.6f + 1.6f * leafChance(i, 3), 0.45f, 0.58f + 0.42f * leafChance(i, 4));
    }
    paintSolid(p);
    return p;
}

}  // namespace streetkit

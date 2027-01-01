// A tile's terrain as Strata meshes, cut into bands of rows. Pure: tested without a GPU.
//
// One mesh of a whole tile is tens of thousands of vertices, and handing it to Strata took the longest single step
// of a tile's upload. A band is a few rows, so each can be built and uploaded in its own step. Neighbouring bands
// repeat the row they meet on, and every normal is taken from the tile's heights (border included), so the seam
// is invisible.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

#include "tile.h"
#include "weather.h"

namespace streetkit {

struct TerrainData {
    std::vector<float> pos, nrm, col;
    std::vector<uint32_t> idx;
};

// The vertex rows a tile's terrain is cut at: bands + 1 rows from 0 to samples - 1, as even as whole rows allow.
// Fewer bands come back when the tile has too few rows for the number asked.
inline std::vector<int> terrainBandRows(int samples, int bands) {
    const int cells = std::max(1, samples - 1);  // quads down a tile
    bands = std::clamp(bands, 1, cells);
    std::vector<int> rows;
    for (int b = 0; b <= bands; ++b) rows.push_back(static_cast<int>(static_cast<int64_t>(cells) * b / bands));
    return rows;
}

// Rows [r0, r1] of the tile as one mesh, with the triangles of the quads between them. `linear` maps an sRGB byte to
// linear light. `look` is the season's paint over the ground (snow, dry grass); none by default.
inline TerrainData buildTerrainBand(const Tile& t, const float* linear, float ox, float oz, int r0, int r1, const GroundLook& look = GroundLook{}) {
    const int n = t.samples;
    const size_t rowsHere = static_cast<size_t>(r1 - r0 + 1), count = rowsHere * static_cast<size_t>(n);
    TerrainData d;
    d.pos.resize(count * 3);
    d.nrm.resize(count * 3);
    d.col.resize(count * 3);
    for (int r = r0; r <= r1; ++r) {
        for (int c = 0; c < n; ++c) {
            const size_t i = (static_cast<size_t>(r - r0) * static_cast<size_t>(n) + static_cast<size_t>(c)) * 3;
            const size_t src = (static_cast<size_t>(r) * static_cast<size_t>(n) + static_cast<size_t>(c)) * 3;
            d.pos[i] = ox + static_cast<float>(c) * t.cell;
            d.pos[i + 1] = t.height(c, r);
            d.pos[i + 2] = oz + static_cast<float>(r) * t.cell;
            const float dx = t.height(c - 1, r) - t.height(c + 1, r), dz = t.height(c, r - 1) - t.height(c, r + 1);
            const float up = 2 * t.cell, len = std::sqrt(dx * dx + up * up + dz * dz);
            d.nrm[i] = dx / len;
            d.nrm[i + 1] = up / len;
            d.nrm[i + 2] = dz / len;
            for (size_t k = 0; k < 3; ++k) d.col[i + k] = linear[t.colors[src + k]];
            paintGround(&d.col[i], Surface::Ground, d.pos[i], d.pos[i + 2], d.nrm[i + 1], look);
        }
    }
    d.idx.reserve(static_cast<size_t>(r1 - r0) * static_cast<size_t>(std::max(0, n - 1)) * 6);
    for (int r = 0; r < r1 - r0; ++r) {
        for (int c = 0; c + 1 < n; ++c) {
            const uint32_t a = static_cast<uint32_t>(r * n + c), b = a + 1, e = a + static_cast<uint32_t>(n), f = e + 1;
            d.idx.insert(d.idx.end(), {a, e, b, b, e, f});
        }
    }
    return d;
}

// Whether a tile's ground can be drawn at half its detail: an even number of quads down a side.
inline bool coarseTerrainFits(const Tile& t) { return t.samples >= 5 && t.samples % 2 == 1; }

// The whole ground of a tile for a viewer far off: every second sample, a quarter of the triangles. Each corner lies as low as the
// lowest sample round it, so that roads and doorsteps, which follow the full ground, stay above it; the border samples make that
// the same in both tiles along an edge. Its colour is the mean of those round it.
inline TerrainData buildCoarseTerrain(const Tile& t, const float* linear, float ox, float oz, const GroundLook& look = GroundLook{}) {
    const int n = (t.samples - 1) / 2 + 1;
    TerrainData d;
    d.pos.reserve(static_cast<size_t>(n) * static_cast<size_t>(n) * 3);
    d.nrm.reserve(d.pos.capacity());
    d.col.reserve(d.pos.capacity());
    for (int row = 0; row < n; ++row) {
        for (int column = 0; column < n; ++column) {
            const int c = column * 2, r = row * 2;
            float low = t.height(c, r), rgb[3] = {0, 0, 0}, count = 0;
            for (int y = r - 1; y <= r + 1; ++y)
                for (int x = c - 1; x <= c + 1; ++x) {
                    low = std::min(low, t.height(x, y));
                    if (x < 0 || y < 0 || x >= t.samples || y >= t.samples) continue;
                    const size_t src = (static_cast<size_t>(y) * static_cast<size_t>(t.samples) + static_cast<size_t>(x)) * 3;
                    for (size_t k = 0; k < 3; ++k) rgb[k] += linear[t.colors[src + k]];
                    count += 1;
                }
            const float dx = t.height(c - 1, r) - t.height(c + 1, r), dz = t.height(c, r - 1) - t.height(c, r + 1);
            const float up = 2 * t.cell, len = std::sqrt(dx * dx + up * up + dz * dz);
            const size_t i = d.pos.size();
            d.pos.insert(d.pos.end(), {ox + static_cast<float>(c) * t.cell, low, oz + static_cast<float>(r) * t.cell});
            d.nrm.insert(d.nrm.end(), {dx / len, up / len, dz / len});
            d.col.insert(d.col.end(), {rgb[0] / count, rgb[1] / count, rgb[2] / count});
            paintGround(&d.col[i], Surface::Ground, d.pos[i], d.pos[i + 2], d.nrm[i + 1], look);
        }
    }
    d.idx.reserve(static_cast<size_t>(n - 1) * static_cast<size_t>(n - 1) * 6);
    for (int r = 0; r + 1 < n; ++r)
        for (int c = 0; c + 1 < n; ++c) {
            const uint32_t a = static_cast<uint32_t>(r * n + c), b = a + 1, e = a + static_cast<uint32_t>(n), f = e + 1;
            d.idx.insert(d.idx.end(), {a, e, b, b, e, f});
        }
    return d;
}

// Triangles [first, first + count) of a building mesh as a mesh of their own, its vertices renumbered from 0 in the order
// the triangles first use them. A big mesh goes to Strata in several of these, one per step. `remap` is scratch of any
// size; it is left ready for the next call.
inline TileMesh meshChunk(const TileMesh& m, size_t first, size_t count, std::vector<uint32_t>& remap) {
    constexpr uint32_t kNone = 0xffffffffu;
    const size_t verts = m.positions.size() / 3, end = std::min(first + count, m.indices.size() / 3);
    if (remap.size() < verts) remap.resize(verts, kNone);
    TileMesh out;
    out.kind = m.kind;
    std::vector<uint32_t> used;
    for (size_t t = first; t < end; ++t) {
        for (size_t k = 0; k < 3; ++k) {
            const uint32_t v = m.indices[t * 3 + k];
            if (remap[v] == kNone) {
                remap[v] = static_cast<uint32_t>(used.size());
                used.push_back(v);
                out.positions.insert(out.positions.end(), m.positions.begin() + 3 * v, m.positions.begin() + 3 * v + 3);
                out.normals.insert(out.normals.end(), m.normals.begin() + 4 * v, m.normals.begin() + 4 * v + 4);
                out.colors.insert(out.colors.end(), m.colors.begin() + 4 * v, m.colors.begin() + 4 * v + 4);
            }
            out.indices.push_back(remap[v]);
        }
    }
    for (uint32_t v : used) remap[v] = kNone;
    return out;
}

}  // namespace streetkit

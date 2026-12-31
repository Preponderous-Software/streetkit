// Christmas lights: warm-white strings along a downtown's eaves, wraps up the trunks and limbs of its street trees, and one
// big decorated tree. Pure: the season, the bulbs' places and their glow are worked out here and tested without a GPU;
// tile_stream.h puts them on it, one mesh a tile.
//
// A bulb is two crossed quads with a soft glow for a texture, so that a string costs no items per frame and needs no
// post-processing. The texture is an sheet of kBulbPhases copies of the glow, whose brightness drifts apart over time
// (the twinkle), and one more cell, the faint band of light along a string, which holds a roofline together from far off.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <vector>

#include "bare_tree.h"
#include "night.h"
#include "palms.h"
#include "tile.h"
#include "tree_items.h"
#include "weather.h"

namespace streetkit {

// ------------------------------------------------------------------------------------------------------- the season

// From 25 November to 6 January, both included.
inline bool holidaySeason(Date d) {
    return (d.month == 11 && d.day >= 25) || d.month == 12 || (d.month == 1 && d.day <= 6);
}

// What a player picks: by the date, or always, or never.
enum class HolidayChoice : int { Auto, On, Off };
constexpr int kHolidayChoices = 3;

inline const char* holidayName(HolidayChoice c) {
    static const char* const names[kHolidayChoices] = {"Auto", "On", "Off"};
    return names[static_cast<int>(c)];
}

inline bool holidayLightsOn(HolidayChoice c, Date d) {
    return c == HolidayChoice::On || (c == HolidayChoice::Auto && holidaySeason(d));
}

// ---------------------------------------------------------------------------------------------------------- the plan

// Where a game hangs its lights. UTM metres, as the manifest's.
struct HolidayPlan {
    bool on = false;
    double east = 0, north = 0;          // the middle of downtown
    float eaveRadius = 230;              // buildings this close to it have their eaves strung
    float treeRadius = 130;              // and street trees this close are wrapped
    bool bigTree = false;
    double treeEast = 0, treeNorth = 0;  // where the big tree stands
    float treeHeight = 14;

    bool operator==(const HolidayPlan& o) const {
        return on == o.on && east == o.east && north == o.north && eaveRadius == o.eaveRadius && treeRadius == o.treeRadius &&
               bigTree == o.bigTree && treeEast == o.treeEast && treeNorth == o.treeNorth && treeHeight == o.treeHeight;
    }
};

// ---------------------------------------------------------------------------------------------------------- the glow

constexpr int kBulbPhases = 4;          // groups of bulbs that twinkle apart
constexpr int kGlowCell = 32;           // texels a side of one cell of the sheet
constexpr int kGlowCells = kBulbPhases + 1;
constexpr int kGlowWidth = kGlowCell * kGlowCells;
constexpr float kTwinkleDepth = 0.28f;  // how much of its light a bulb loses at the bottom of a twinkle

constexpr float kWarmWhite[3] = {1.0f, 0.74f, 0.36f};

// A bulb's glow at a distance from its middle, as a share of its quad's half width: a solid core and a soft halo.
inline float bulbShape(float r) {
    if (r >= 1) return 0;
    const float core = 1 - smoothBetween(0.22f, 0.40f, r), halo = (1 - r) * (1 - r);
    return std::min(1.0f, core + 0.62f * halo);
}

// How bright a phase is at a time: 1 when still.
inline float twinkleLevel(int phase, float seconds, bool twinkle) {
    if (!twinkle) return 1;
    const float rate = 0.37f + 0.11f * static_cast<float>(phase);   // cycles a second, unrelated enough not to pulse together
    const float wave = 0.5f + 0.5f * std::sin(6.2831853f * (rate * seconds + 0.29f * static_cast<float>(phase)));
    return 1 - kTwinkleDepth * wave * wave;
}

// The sheet, RGBA, for how far the lights have come on (0 to 1) at a time.
inline void holidaySheet(float level, float seconds, bool twinkle, std::vector<uint8_t>& out) {
    out.assign(static_cast<size_t>(kGlowWidth) * kGlowCell * 4, 255);
    for (int cell = 0; cell < kGlowCells; ++cell) {
        const float strength = level * (cell < kBulbPhases ? twinkleLevel(cell, seconds, twinkle) : 1.0f);
        for (int y = 0; y < kGlowCell; ++y) {
            for (int x = 0; x < kGlowCell; ++x) {
                const float u = (static_cast<float>(x) + 0.5f) / kGlowCell * 2 - 1, v = (static_cast<float>(y) + 0.5f) / kGlowCell * 2 - 1;
                const float a = cell < kBulbPhases ? bulbShape(std::hypot(u, v)) : 0.42f * poolShape(std::fabs(v));
                out[static_cast<size_t>(y * kGlowWidth + cell * kGlowCell + x) * 4 + 3] = static_cast<uint8_t>(255 * a * strength);
            }
        }
    }
}

// --------------------------------------------------------------------------------------------------------- the bulbs

struct HolidayMesh {
    GlowMesh glow;
    size_t bulbs = 0;
};

constexpr size_t kMostBulbs = 16000;    // in a tile
constexpr float kEaveSpacing = 0.65f;   // metres from one bulb to the next
constexpr float kEaveBulb = 0.40f;      // the glow's width; the lit core is about a third of it
constexpr float kEaveOut = 0.26f;       // off the wall, clear of the roof's edge
constexpr float kShortestStrungWall = 1.5f, kLowestStrungEave = 2.8f, kHighestStrungEave = 40.0f;

// The uv rectangle of a cell, half a texel in from its edges, so that neighbours do not bleed in.
inline void cellUv(int cell, float& u0, float& u1, float& v0, float& v1) {
    u0 = (static_cast<float>(cell * kGlowCell) + 0.5f) / kGlowWidth;
    u1 = (static_cast<float>((cell + 1) * kGlowCell) - 0.5f) / kGlowWidth;
    v0 = 0.5f / kGlowCell;
    v1 = 1 - v0;
}

inline void addGlowQuad(GlowMesh& out, const float centre[3], const float a[3], const float b[3], const float color[3],
                        float u0, float u1, float v0, float v1) {
    const float up[3] = {0, 1, 0};
    const uint32_t first = static_cast<uint32_t>(out.vertices());
    out.vertex(centre[0] - a[0] - b[0], centre[1] - a[1] - b[1], centre[2] - a[2] - b[2], up, color, u0, v0);
    out.vertex(centre[0] + a[0] - b[0], centre[1] + a[1] - b[1], centre[2] + a[2] - b[2], up, color, u1, v0);
    out.vertex(centre[0] + a[0] + b[0], centre[1] + a[1] + b[1], centre[2] + a[2] + b[2], up, color, u1, v1);
    out.vertex(centre[0] - a[0] + b[0], centre[1] - a[1] + b[1], centre[2] - a[2] + b[2], up, color, u0, v1);
    out.indices.insert(out.indices.end(), {first, first + 1, first + 2, first, first + 2, first + 3});
}

// One bulb: two upright quads crossed, so that it has a shape from every side. False when the mesh is full.
inline bool addBulb(HolidayMesh& m, float x, float y, float z, float size, const float color[3], uint32_t phase) {
    if (m.bulbs >= kMostBulbs) return false;
    float u0, u1, v0, v1;
    cellUv(static_cast<int>(phase % kBulbPhases), u0, u1, v0, v1);
    const float centre[3] = {x, y, z}, h = size * 0.5f, up[3] = {0, h, 0};
    const float ax[3] = {h * 0.92f, 0, h * 0.38f}, az[3] = {-h * 0.38f, 0, h * 0.92f};
    addGlowQuad(m.glow, centre, ax, up, color, u0, u1, v0, v1);
    addGlowQuad(m.glow, centre, az, up, color, u0, u1, v0, v1);
    ++m.bulbs;
    return true;
}

// The faint band of light along a level string from (ax, az) to (bx, bz), with (nx, nz) pointing off the wall.
inline void addStringGlow(HolidayMesh& m, float ax, float az, float bx, float bz, float y, float nx, float nz, float width) {
    float u0, u1, v0, v1;
    cellUv(kBulbPhases, u0, u1, v0, v1);
    const float centre[3] = {(ax + bx) * 0.5f, y, (az + bz) * 0.5f}, half[3] = {(bx - ax) * 0.5f, 0, (bz - az) * 0.5f};
    const float up[3] = {0, width * 0.5f, 0}, out[3] = {nx * width * 0.5f, 0, nz * width * 0.5f};
    const float u = (u0 + u1) * 0.5f;   // one column: the band is the same all the way along
    addGlowQuad(m.glow, centre, half, up, kWarmWhite, u, u, v0, v1);
    addGlowQuad(m.glow, centre, half, out, kWarmWhite, u, u, v0, v1);
}

// Strings along the eaves of a tile's buildings mesh, world positions being tile positions plus (ox, oz), for the walls
// within the plan's radius of (cx, cz). `inside(x, z)` says whether a point is in some building: a wall with another
// building hard against it at that place gets no string, as it could not be seen. The walls are read as litWindows reads
// them: a face that is not a roof is a quad whose first two corners are on the ground and third at the eave.
template <typename Inside>
inline void eaveLights(const TileMesh& buildings, float ox, float oz, float cx, float cz, float radius, Inside&& inside, HolidayMesh& out) {
    const auto& p = buildings.positions;
    const auto& idx = buildings.indices;
    for (size_t t = 0; t + 2 < idx.size();) {
        const uint32_t first = idx[t];
        for (t += 3; t + 2 < idx.size() && idx[t] == first;) t += 3;
        if ((static_cast<size_t>(first) + 1) * 4 > buildings.normals.size() || (static_cast<size_t>(first) + 3) * 3 > p.size()) continue;
        const int8_t* n = &buildings.normals[first * 4];
        if (std::abs(static_cast<int>(n[1])) > 12) continue;   // a roof
        const float nx = static_cast<float>(n[0]) / 127.0f, nz = static_cast<float>(n[2]) / 127.0f;
        const float ax = p[first * 3] + ox, base = p[first * 3 + 1], az = p[first * 3 + 2] + oz;
        const float bx = p[(first + 1) * 3] + ox, bz = p[(first + 1) * 3 + 2] + oz, eave = p[(first + 2) * 3 + 1];
        const float length = std::hypot(bx - ax, bz - az), tall = eave - base;
        if (length < kShortestStrungWall || tall < kLowestStrungEave || tall > kHighestStrungEave) continue;
        const float mx = (ax + bx) * 0.5f, mz = (az + bz) * 0.5f;
        if (std::hypot(mx - cx, mz - cz) > radius || inside(mx + nx * 0.7f, mz + nz * 0.7f)) continue;
        const float y = eave - 0.06f, sx = ax + nx * kEaveOut, sz = az + nz * kEaveOut, ex = bx + nx * kEaveOut, ez = bz + nz * kEaveOut;
        const int count = std::max(2, static_cast<int>(std::lround(length / kEaveSpacing)));
        const uint32_t salt = mixHash(mixHash(2166136261u, static_cast<uint32_t>(std::lround(ax * 10))), static_cast<uint32_t>(std::lround(az * 10)));
        for (int i = 0; i < count; ++i) {
            const float along = (static_cast<float>(i) + 0.5f) / static_cast<float>(count);
            if (!addBulb(out, sx + (ex - sx) * along, y, sz + (ez - sz) * along, kEaveBulb, kWarmWhite, mixHash(salt, static_cast<uint32_t>(i)))) return;
        }
        addStringGlow(out, sx, sz, ex, ez, y, nx, nz, 0.55f);
    }
}

// The number a tree's shape is made from: where it stands.
inline uint32_t treeNumber(float x, float z) {
    return mixHash(mixHash(2166136261u, static_cast<uint32_t>(std::lround(x * 4.0f))), static_cast<uint32_t>(std::lround(z * 4.0f)));
}

// Bulbs `spacing` apart along the straight run from a to b, winding round it `around` metres off its middle, so that the
// branch drawn there does not swallow them.
inline void stringBetween(HolidayMesh& m, const float a[3], const float b[3], float spacing, float size, float around, uint32_t salt) {
    const float length = std::hypot(b[0] - a[0], std::hypot(b[1] - a[1], b[2] - a[2]));
    const int count = static_cast<int>(length / spacing);
    for (int i = 0; i < count; ++i) {
        const float t = (static_cast<float>(i) + 0.5f) / static_cast<float>(count);
        const float angle = 2.4f * static_cast<float>(i);
        addBulb(m, a[0] + (b[0] - a[0]) * t + std::cos(angle) * around, a[1] + (b[1] - a[1]) * t + std::sin(angle * 0.7f) * around * 0.5f,
                a[2] + (b[2] - a[2]) * t + std::sin(angle) * around, size, kWarmWhite, mixHash(salt, static_cast<uint32_t>(i)));
    }
}

constexpr float kWrapTurn = 0.34f;      // metres a turn of the wrap climbs
constexpr float kWrapSpacing = 0.22f;   // metres between bulbs on a trunk
constexpr float kLimbSpacing = 0.34f;   // and along a limb
constexpr float kWrapBulb = 0.22f;
constexpr float kPalmWrapTop = 6.0f;    // metres

// A string spiralling up a palm: round its trunk alone, following the curve of it, and no further up than a ladder reaches.
inline void palmLights(const Tree& t, float x, float z, uint32_t tree, HolidayMesh& out) {
    const Palm palm = palmOf(t, x - t.x, z - t.z);
    const float top = std::min(palm.trunkHeight() * 0.8f, kPalmWrapTop), r = 0.014f * t.height + 0.07f;
    const float perTurn = std::hypot(6.2831853f * r, kWrapTurn);
    const int count = static_cast<int>(top / kWrapTurn * perTurn / kWrapSpacing);
    for (int i = 0; i < count; ++i) {
        const float up = (static_cast<float>(i) + 0.5f) / static_cast<float>(count) * top, angle = 6.2831853f * up / kWrapTurn;
        const std::array<float, 3> middle = palm.trunkAt(up / palm.trunkHeight());
        if (!addBulb(out, x + middle[0] + std::cos(angle) * r, t.y + 0.15f + up, z + middle[2] + std::sin(angle) * r, kWrapBulb, kWarmWhite, mixHash(tree, static_cast<uint32_t>(i)))) return;
    }
}

// A string spiralling up a street tree's trunk and out along the limbs it shows when bare (bare_tree.h). `x`, `z` are the
// tree's place in the world, `trunkRadius` the trunk as drawn.
inline void treeLights(const Tree& t, float x, float z, float trunkRadius, HolidayMesh& out) {
    if (t.conifer() && t.height < kJuniperHeight) return;   // a juniper is a bush to the ground: no trunk to wrap
    const uint32_t tree = treeNumber(x, z);
    if (t.palm()) return palmLights(t, x, z, tree, out);
    const float trunk = t.height * 0.45f, crown = t.height * 0.7f, r = trunkRadius + 0.07f;
    const float perTurn = std::hypot(6.2831853f * r, kWrapTurn);
    const int count = static_cast<int>(trunk / kWrapTurn * perTurn / kWrapSpacing);
    for (int i = 0; i < count; ++i) {
        const float up = (static_cast<float>(i) + 0.5f) / static_cast<float>(count) * trunk;
        const float angle = 6.2831853f * up / kWrapTurn;
        if (!addBulb(out, x + std::cos(angle) * r, t.y + 0.15f + up, z + std::sin(angle) * r, kWrapBulb, kWarmWhite, mixHash(tree, static_cast<uint32_t>(i)))) return;
    }
    if (t.conifer() || t.shape == TreeShape::Evergreen) return;   // it keeps its needles, so no limbs show
    const float centre[3] = {x, t.y + t.height - crown * 0.5f, z}, wood[3] = {0, 0, 0};
    std::vector<StrataWideLineVertex> limbs;
    bareTreeLines(centre, t.crown, crown, tree, false, wood, limbs);
    for (size_t i = 0; i + 1 < limbs.size(); i += 2)
        stringBetween(out, limbs[i].position, limbs[i + 1].position, kLimbSpacing, kWrapBulb, 0.16f, mixHash(tree, static_cast<uint32_t>(1000 + i)));
}

// ------------------------------------------------------------------------------------------------------ the big tree

// A lit triangle mesh, for strata_add_mesh.
struct SolidMesh {
    std::vector<float> positions, normals, colors;
    std::vector<uint32_t> indices;

    void triangle(const std::array<float, 3>& a, const std::array<float, 3>& b, const std::array<float, 3>& c, const float color[3]) {
        const float u[3] = {b[0] - a[0], b[1] - a[1], b[2] - a[2]}, v[3] = {c[0] - a[0], c[1] - a[1], c[2] - a[2]};
        float n[3] = {u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]};
        const float len = std::sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
        if (len <= 0) return;
        for (float& k : n) k /= len;
        for (const auto* p : {&a, &b, &c}) {
            indices.push_back(static_cast<uint32_t>(positions.size() / 3));
            positions.insert(positions.end(), p->begin(), p->end());
            normals.insert(normals.end(), n, n + 3);
            colors.insert(colors.end(), color, color + 3);
        }
    }
};

constexpr int kBigTreeSides = 16, kBigTreeTiers = 6;
constexpr float kBigTreeSpread = 0.34f;   // the widest tier's radius, as a share of the height

// The radius of the big tree's lights at a share of its height (0 the lowest boughs, 1 the tip).
inline float bigTreeRadius(float share, float height) { return height * kBigTreeSpread * (1 - 0.92f * std::clamp(share, 0.0f, 1.0f)); }

// The star's five points and its middle, facing along (fx, fz).
inline void starTriangles(float x, float y, float z, float size, float fx, float fz, std::vector<std::array<std::array<float, 3>, 3>>& out) {
    const float len = std::max(1e-4f, std::hypot(fx, fz)), sx = -fz / len, sz = fx / len;
    auto point = [&](int k) -> std::array<float, 3> {
        const float angle = 3.14159265f / 2 + static_cast<float>(k) * 3.14159265f / 5, r = k % 2 == 0 ? size : size * 0.42f;
        return {x + sx * std::cos(angle) * r, y + std::sin(angle) * r, z + sz * std::cos(angle) * r};
    };
    for (int k = 0; k < 10; ++k) out.push_back({std::array<float, 3>{x, y, z}, point(k), point((k + 1) % 10)});
}

// The fir itself and its star, standing at (x, y, z): tiers of boughs, each a ragged cone. Drawn day and night.
inline SolidMesh bigTreeSolid(float x, float y, float z, float height) {
    SolidMesh m;
    const float wood[3] = {0.07f, 0.04f, 0.02f}, greens[2][3] = {{0.012f, 0.075f, 0.030f}, {0.018f, 0.095f, 0.035f}};
    auto ring = [&](float radius, float at, int k) -> std::array<float, 3> {
        const float angle = 6.2831853f * static_cast<float>(k) / kBigTreeSides;
        return {x + std::cos(angle) * radius, y + at, z + std::sin(angle) * radius};
    };
    for (int k = 0; k < kBigTreeSides; ++k) {
        const auto a = ring(0.35f, 0, k), b = ring(0.35f, 0, k + 1), c = ring(0.35f, height * 0.2f, k + 1), d = ring(0.35f, height * 0.2f, k);
        m.triangle(a, d, c, wood);
        m.triangle(a, c, b, wood);
    }
    const float foot = height * 0.09f, step = (height * 0.93f - foot) / kBigTreeTiers;
    for (int tier = 0; tier < kBigTreeTiers; ++tier) {
        const float low = foot + step * static_cast<float>(tier), high = std::min(low + step * 1.75f, height * 0.93f);
        const float radius = bigTreeRadius(static_cast<float>(tier) / kBigTreeTiers, height) * 0.96f;
        const std::array<float, 3> tip = {x, y + high, z}, under = {x, y + low + step * 0.3f, z};
        for (int k = 0; k < kBigTreeSides; ++k) {
            const float ragged = k % 2 == 0 ? 1.0f : 0.84f, next = k % 2 == 0 ? 0.84f : 1.0f;
            const auto a = ring(radius * ragged, low + (k % 2 == 0 ? 0 : step * 0.18f), k);
            const auto b = ring(radius * next, low + (k % 2 == 0 ? step * 0.18f : 0), k + 1);
            m.triangle(a, tip, b, greens[tier % 2]);
            m.triangle(a, b, under, greens[0]);
        }
    }
    const float gold[3] = {0.75f, 0.50f, 0.05f};
    for (float face : {1.0f, -1.0f}) {
        std::vector<std::array<std::array<float, 3>, 3>> star;
        starTriangles(x, y + height, z, height * 0.065f, face * 0.7f, face * -0.7f, star);
        for (const auto& t : star) m.triangle(t[0], t[1], t[2], gold);
    }
    return m;
}

// The big tree's lights: a spiral of coloured bulbs, a warm white one between, and the lit star.
inline void bigTreeLights(float x, float y, float z, float height, HolidayMesh& out) {
    static const float colors[5][3] = {{1.0f, 0.10f, 0.06f}, {0.10f, 0.90f, 0.22f}, {0.15f, 0.40f, 1.0f}, {1.0f, 0.62f, 0.06f}, {0.95f, 0.18f, 0.75f}};
    const float foot = height * 0.11f, top = height * 0.92f;
    auto spiral = [&](float turns, float offset, float spacing, float size, bool coloured) {
        float angle = offset;
        uint32_t i = 0;
        for (float at = foot; at < top;) {
            const float share = (at - height * 0.09f) / (height * 0.84f), radius = bigTreeRadius(share, height) + 0.12f;
            addBulb(out, x + std::cos(angle) * radius, y + at, z + std::sin(angle) * radius, size,
                    coloured ? colors[i % 5] : kWarmWhite, mixHash(2166136261u, i));
            const float climb = (top - foot) / (turns * 6.2831853f);   // metres of height for a radian
            const float turn = spacing / std::hypot(radius, climb);
            angle += turn;
            at += climb * turn;
            ++i;
        }
    };
    spiral(9, 0, 0.55f, 0.52f, true);
    spiral(7, 3.14159265f, 0.60f, 0.26f, false);
    const float gold[3] = {1.0f, 0.85f, 0.32f};
    const float centre[2] = {0.5f * kGlowCell / kGlowWidth, 0.5f};   // the solid middle of the first cell
    for (float face : {1.0f, -1.0f}) {
        std::vector<std::array<std::array<float, 3>, 3>> star;
        starTriangles(x + face * 0.04f, y + height, z - face * 0.04f, height * 0.068f, face * 0.7f, face * -0.7f, star);
        const float up[3] = {0, 1, 0};
        for (const auto& t : star) {
            const uint32_t first = static_cast<uint32_t>(out.glow.vertices());
            for (const auto& p : t) out.glow.vertex(p[0], p[1], p[2], up, gold, centre[0], centre[1]);
            out.glow.indices.insert(out.glow.indices.end(), {first, first + 1, first + 2});
        }
    }
    float u0, u1, v0, v1;
    cellUv(0, u0, u1, v0, v1);
    const float c[3] = {x, y + height, z}, h = height * 0.12f, a[3] = {h * 0.7f, 0, h * -0.7f}, up[3] = {0, h, 0}, soft[3] = {1.0f, 0.78f, 0.30f};
    addGlowQuad(out.glow, c, a, up, soft, u0, u1, v0, v1);
}

}  // namespace streetkit

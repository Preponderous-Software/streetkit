// The Christmas lights' rules and geometry (holiday_lights.h): the season, where bulbs go and how they glow. No GPU:
// Strata is only here for the vertex type bare_tree.h gives branches in.
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <vector>

#include "holiday_lights.h"

using namespace streetkit;

static int failures = 0;
#define CHECK(c)                                                                \
    do {                                                                        \
        if (!(c)) {                                                             \
            std::fprintf(stderr, "%s:%d: CHECK(%s)\n", __FILE__, __LINE__, #c); \
            ++failures;                                                         \
        }                                                                       \
    } while (0)

namespace {

// One wall, 10 m along +x at z = 0, facing north (-z), from the ground to `eave`.
TileMesh wall(float eave) {
    TileMesh m;
    const float v[4][3] = {{0, 0, 0}, {10, 0, 0}, {10, eave, 0}, {0, eave, 0}};
    for (const auto& p : v) {
        m.positions.insert(m.positions.end(), {p[0], p[1], p[2]});
        m.normals.insert(m.normals.end(), {0, 0, -127, 0});
        m.colors.insert(m.colors.end(), {200, 200, 200, 255});
    }
    m.indices = {0, 1, 2, 0, 2, 3};
    return m;
}

void testSeason() {
    CHECK(!holidaySeason({2026, 11, 24}));
    CHECK(holidaySeason({2026, 11, 25}));
    CHECK(holidaySeason({2026, 12, 25}));
    CHECK(holidaySeason({2027, 1, 6}));
    CHECK(!holidaySeason({2027, 1, 7}));
    CHECK(!holidaySeason({2026, 7, 4}));
    CHECK(holidayLightsOn(HolidayChoice::Auto, {2026, 12, 1}));
    CHECK(!holidayLightsOn(HolidayChoice::Auto, {2026, 7, 1}));
    CHECK(holidayLightsOn(HolidayChoice::On, {2026, 7, 1}));
    CHECK(!holidayLightsOn(HolidayChoice::Off, {2026, 12, 25}));
}

void testEaves() {
    auto open = [](float, float) { return false; };
    HolidayMesh m;
    eaveLights(wall(8), 100, 200, 100, 200, 50, open, m);
    CHECK(m.bulbs == 15);   // 10 m at 0.65 m apart
    CHECK(m.glow.indices.size() == (m.bulbs * 2 + 2) * 6);   // two quads a bulb, two along the string
    for (size_t i = 0; i < m.glow.vertices(); ++i) {
        const float x = m.glow.positions[i * 3], y = m.glow.positions[i * 3 + 1], z = m.glow.positions[i * 3 + 2];
        CHECK(x > 99 && x < 111 && y > 7.4f && y < 8.4f && z > 199 && z < 200.05f);   // at the eave, off the wall's face
    }
    HolidayMesh far, shed, hidden;
    eaveLights(wall(8), 100, 200, 400, 200, 50, open, far);
    eaveLights(wall(2), 100, 200, 100, 200, 50, open, shed);
    eaveLights(wall(8), 100, 200, 100, 200, 50, [](float, float) { return true; }, hidden);
    CHECK(far.bulbs == 0 && shed.bulbs == 0 && hidden.bulbs == 0);
}

void testTree() {
    const Tree t{0, 2, 0, 10, 3, 0.1f, 0.4f, 0.1f};
    HolidayMesh m, again;
    treeLights(t, 50, 60, 0.2f, m);
    treeLights(t, 50, 60, 0.2f, again);
    CHECK(m.bulbs > 60 && m.bulbs < 500);
    CHECK(m.glow.positions == again.glow.positions);   // the same tree, the same lights
    for (size_t i = 0; i < m.glow.vertices(); ++i) {
        CHECK(std::hypot(m.glow.positions[i * 3] - 50, m.glow.positions[i * 3 + 2] - 60) < 3.3f);
        CHECK(m.glow.positions[i * 3 + 1] > 1.9f && m.glow.positions[i * 3 + 1] < 12.3f);
    }
}

// A palm's string follows the curve of its trunk and stops well under the fronds.
void testPalm() {
    Tree t{0, 2, 0, 14, 2.6f, 0.1f, 0.4f, 0.1f};
    t.shape = TreeShape::Palm;
    HolidayMesh m;
    treeLights(t, 50, 60, 0.2f, m);
    CHECK(m.bulbs > 60 && m.bulbs < 500);
    const Palm palm = palmOf(t, 50, 60);
    for (size_t i = 0; i < m.glow.vertices(); ++i) {
        const float y = m.glow.positions[i * 3 + 1] - 2;
        const std::array<float, 3> middle = palm.trunkAt(y / palm.trunkHeight());
        CHECK(y < kPalmWrapTop + 0.5f && std::hypot(m.glow.positions[i * 3] - 50 - middle[0], m.glow.positions[i * 3 + 2] - 60 - middle[2]) < 0.6f);
    }
}

void testBigTree() {
    const SolidMesh fir = bigTreeSolid(0, 0, 0, 14);
    CHECK(!fir.indices.empty() && fir.positions.size() == fir.normals.size() && fir.positions.size() == fir.colors.size());
    float top = 0;
    for (size_t i = 1; i < fir.positions.size(); i += 3) top = std::max(top, fir.positions[i]);
    CHECK(top > 14 && top < 15.2f);
    HolidayMesh m;
    bigTreeLights(0, 0, 0, 14, m);
    CHECK(m.bulbs > 300 && m.bulbs < 1500);
    bool red = false, blue = false;
    for (size_t i = 0; i + 2 < m.glow.colors.size(); i += 3) {
        red = red || (m.glow.colors[i] > 0.9f && m.glow.colors[i + 2] < 0.2f && m.glow.colors[i + 1] < 0.2f);
        blue = blue || (m.glow.colors[i + 2] > 0.9f && m.glow.colors[i] < 0.3f);
    }
    CHECK(red && blue);
}

void testGlow() {
    CHECK(bulbShape(0) == 1.0f && bulbShape(1) == 0.0f && bulbShape(0.5f) > 0.1f);
    CHECK(twinkleLevel(1, 3.0f, false) == 1.0f);
    for (int i = 0; i < 100; ++i) {
        const float level = twinkleLevel(i % 4, static_cast<float>(i) * 0.13f, true);
        CHECK(level <= 1 && level >= 1 - kTwinkleDepth);
    }
    std::vector<uint8_t> off, on;
    holidaySheet(0, 0, false, off);
    holidaySheet(1, 0, false, on);
    CHECK(on.size() == static_cast<size_t>(kGlowWidth) * kGlowCell * 4);
    const size_t middle = static_cast<size_t>(kGlowCell / 2 * kGlowWidth + kGlowCell / 2) * 4 + 3;
    CHECK(on[middle] == 255 && off[middle] == 0 && on[3] == 0);   // a lit core, dark when off, clear corners
}

}  // namespace

int main() {
    testSeason();
    testEaves();
    testTree();
    testPalm();
    testBigTree();
    testGlow();
    if (failures) {
        std::fprintf(stderr, "test_holiday: %d check(s) failed\n", failures);
        return 1;
    }
    std::printf("test_holiday: ok\n");
    return 0;
}

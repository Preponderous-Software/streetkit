// The buses of app/transit_view.h: the bus mesh, where a bus stands, which pool slot it takes, and, on a headless Strata
// surface, that the right meshes are in the engine where the timetable says (found by casting rays at them).
//
// The pure checks run anywhere. The engine ones need a headless surface (EGL with Mesa's llvmpipe on Linux); where there
// is none the test exits 77 (skipped), unless STREETKIT_REQUIRE_GL is set, as it is in Linux CI.
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

#include "streetkit/app/transit_view.h"

using namespace streetkit;
using namespace streetkit::app;

static int failures = 0;
#define CHECK(c)                                                                \
    do {                                                                        \
        if (!(c)) {                                                             \
            std::fprintf(stderr, "%s:%d: CHECK(%s)\n", __FILE__, __LINE__, #c); \
            ++failures;                                                         \
        }                                                                       \
    } while (0)

namespace {

constexpr int kDate = 20261221;  // a Monday
constexpr float kSize = 100;

bool near(double a, double b, double eps = 1e-3) { return std::fabs(a - b) < eps; }

// The volume a closed mesh holds, by the divergence theorem: positive when the triangles wind counter-clockwise from outside.
double volume(const BusMesh& m) {
    double v = 0;
    for (size_t i = 0; i < m.indices.size(); i += 3) {
        const float* a = &m.positions[m.indices[i] * 3];
        const float* b = &m.positions[m.indices[i + 1] * 3];
        const float* c = &m.positions[m.indices[i + 2] * 3];
        v += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6.0;
    }
    return v;
}

void testMesh() {
    const BusMesh m = busMesh(200, 30, 30);
    CHECK(m.positions.size() == m.colors.size() && !m.indices.empty() && m.indices.size() % 3 == 0);
    for (uint32_t i : m.indices) CHECK(i < m.positions.size() / 3);
    // A bus is about its body: 12 x 2.6 x 2.75 m, a little more with the roof and the wheels sticking out.
    CHECK(volume(m) > 0.9 * kBusLength * kBusWidth * 2.75 && volume(m) < 1.3 * kBusLength * kBusWidth * 3.2);
    float lowest = 1e9f, highest = -1e9f, longest = 0;
    for (size_t i = 0; i < m.positions.size(); i += 3) {
        lowest = std::min(lowest, m.positions[i + 1]);
        highest = std::max(highest, m.positions[i + 1]);
        longest = std::max(longest, std::fabs(m.positions[i + 2]));
    }
    CHECK(near(lowest, 0) && near(highest, kBusHeight) && longest <= kBusLength / 2 + 0.05f);
    // The route's colour is what the body is: red in, red out.
    CHECK(m.colors[0] > 10 * m.colors[1]);
}

// Where the model matrix sends the bus's nose (0, 0, -1) and its middle.
void checkPose(const BusPose& p, float noseX, float noseY, float noseZ) {
    auto apply = [&](float x, float y, float z, float out[3]) {
        for (int r = 0; r < 3; ++r) out[r] = p.matrix[r] * x + p.matrix[4 + r] * y + p.matrix[8 + r] * z + p.matrix[12 + r];
    };
    float nose[3], middle[3];
    apply(0, 0, -1, nose);
    apply(0, 0, 0, middle);
    CHECK(near(nose[0] - middle[0], noseX) && near(nose[1] - middle[1], noseY) && near(nose[2] - middle[2], noseZ));
    CHECK(near(middle[0], p.x) && near(middle[1], p.y) && near(middle[2], p.z));
}

void testPose() {
    const float pi = 3.14159265f;
    checkPose(busPose(0, 5, 2, 7, 0, 0), 0, 0, -1);            // heading north: the nose stays on -Z
    checkPose(busPose(0, 5, 2, 7, pi / 2, 0), 1, 0, 0);        // east
    checkPose(busPose(0, 5, 2, 7, pi, 0), 0, 0, 1);            // south
    checkPose(busPose(0, 5, 2, 7, -pi / 2, 0), -1, 0, 0);      // west
    checkPose(busPose(0, 5, 2, 7, 0, pi / 6), 0, 0.5f, -std::cos(pi / 6));  // climbing: the nose lifts
}

void testSlots() {
    // A bus that stays near keeps its slot, and the new route takes the empty one, not the one in use.
    CHECK((assignSlots({-1, 3, -1}, {3, 5}) == std::vector<int>{1, 0}));
    // Two buses of one route take two slots of that route before any other.
    CHECK((assignSlots({4, 4, -1}, {4, 4}) == std::vector<int>{0, 1}));
    // With no empty slot a bus takes one nobody wants.
    CHECK((assignSlots({1, 2}, {2, 7}) == std::vector<int>{1, 0}));
    CHECK(assignSlots({-1, -1}, {}).empty());
}

// By day a bus has no glow; at night its windows and lamps are points on and about it, turned with it, and fade with the night.
void testGlow() {
    const BusPose bus = busPose(0, 100, 5, 200, 1.5707963f, 0);  // heading east
    std::vector<StrataPoint> none, lit, half;
    addBusGlow(bus, 0, none);
    addBusGlow(bus, 1, lit);
    addBusGlow(bus, 0.5f, half);
    CHECK(none.empty() && lit.size() == 8 + 6 && half.size() == lit.size());
    for (const StrataPoint& p : lit) {
        CHECK(std::hypot(p.position[0] - 100, p.position[2] - 200) < kBusLength / 2 + 1);
        CHECK(p.position[1] > 5 && p.position[1] < 5 + kBusHeight);
    }
    float frontest = -1e9f;
    for (const StrataPoint& p : lit) frontest = std::max(frontest, p.position[0]);
    CHECK(frontest > 100 + kBusLength / 2);  // the lamps are at the nose: east of the middle
    CHECK(half[0].color[3] < lit[0].color[3]);
}

// ---- the engine

struct Bytes {
    std::vector<char> data;
    template <class T>
    void put(T v) {
        const char* p = reinterpret_cast<const char*>(&v);
        data.insert(data.end(), p, p + sizeof v);
    }
    void putString(const std::string& s) { data.insert(data.end(), s.begin(), s.end()); }
};

// Two routes (red, blue) over one shape along z = 50 in the start tile (east from x = 10 to x = 90, 1 m a second),
// every day. The red trip starts at t = 0; the blue one starts at t = 1000.
// With `depot`, a third trip (the blue route) also waits at the shape's start for the first 300 s, where the red one is at 0.
std::vector<char> makeFeed(bool depot = false) {
    Bytes b;
    b.putString("SKTRANS1");
    b.put<uint32_t>(1);
    b.put<double>(0), b.put<double>(0);  // the origin is the start tile's south-west corner: east = x, north = 100 - z there
    b.put<uint32_t>(2), b.put<uint32_t>(1), b.put<uint32_t>(1), b.put<uint32_t>(depot ? 3 : 2);
    for (int route = 0; route < 2; ++route) {
        b.put<uint16_t>(1), b.putString(route ? "B" : "R");
        b.put<uint8_t>(route ? 20 : 200), b.put<uint8_t>(30), b.put<uint8_t>(route ? 200 : 20);
    }
    b.put<uint32_t>(2);
    for (float p : {10.f, 50.f, 90.f, 50.f}) b.put<float>(p);
    b.put<uint8_t>(0x7f), b.put<uint8_t>(0), b.put<uint8_t>(0), b.put<uint8_t>(0);
    b.put<uint32_t>(20260101), b.put<uint32_t>(20271231), b.put<uint32_t>(0), b.put<uint32_t>(0);
    for (int route = 0; route < 2; ++route) {
        const int start = route * 1000;
        b.put<uint32_t>(static_cast<uint32_t>(route)), b.put<uint32_t>(0), b.put<uint32_t>(0), b.put<uint32_t>(2);
        b.put<int32_t>(start), b.put<int32_t>(start), b.put<float>(0);
        b.put<int32_t>(start + 80), b.put<int32_t>(start + 80), b.put<float>(80);
    }
    if (depot) {
        b.put<uint32_t>(1), b.put<uint32_t>(0), b.put<uint32_t>(0), b.put<uint32_t>(2);
        b.put<int32_t>(-10), b.put<int32_t>(300), b.put<float>(0);
        b.put<int32_t>(380), b.put<int32_t>(380), b.put<float>(80);
    }
    return b.data;
}

struct Engine {
    StrataEngine* e = nullptr;
    Engine() {
        StrataEngineDesc d{};
        d.struct_size = sizeof d;
        d.abi_version = STRATA_ABI_VERSION;
        d.surface = STRATA_SURFACE_HEADLESS;
        d.width = d.height = 64;
        if (strata_create(&d, &e) != STRATA_OK) e = nullptr;
    }
    ~Engine() {
        if (e) strata_destroy(e);
    }
};

// A flat-ish tile 100 m across (a ramp of half a metre a cell, as test_stream's), and nothing on it.
Tile makeTile(TileKey key) {
    Tile t;
    t.key = key;
    t.size = kSize;
    t.samples = 4;
    t.cell = kSize / 3;
    for (int r = -1; r <= t.samples; ++r)
        for (int c = -1; c <= t.samples; ++c) t.heights.push_back(static_cast<float>(c + 1) * 0.5f);
    t.colors.assign(static_cast<size_t>(t.samples * t.samples * 3), 120);
    return t;
}

// The bus hit by a ray dropped on (x, z) from above, or 0. The ground is a mesh too, but this tile's is lower than 2.5 m
// and a bus's roof is higher than that.
uint32_t meshAt(StrataEngine* e, float x, float z) {
    const float from[3] = {x, 40, z}, down[3] = {0, -1, 0};
    StrataRayHit hit{};
    CHECK(strata_raycast_meshes(e, from, down, 100, &hit) == STRATA_OK);
    return hit.mesh_id && hit.point[1] > 2.5f ? hit.mesh_id : 0;
}

// Two buses dwelling at one stop do not stand in each other: the second moves aside by a bay, to the right of its heading.
void testBaysAtAStop(StrataEngine* e) {
    const Transit transit = Transit::parse(makeFeed(true));
    Manifest manifest;
    manifest.tileSize = kSize;
    manifest.tiles.push_back({0, 0});
    StreamConfig config;
    Stream stream(e, manifest, {0, 0}, config, [](TileKey k, Tile& out, std::string*) {
        out = makeTile(k);
        return TileFetch::Ready;
    });
    CHECK(stream.update(50, 50, 1, 0));
    TransitView view;
    view.update(transit, kDate, 0, stream, 10, 50);
    CHECK(view.buses().size() == 2);
    if (view.buses().size() == 2) {
        const BusPose &a = view.buses()[0], &b = view.buses()[1];
        CHECK(near(a.x, 10) && near(a.z, 50));                                        // the first stays where the timetable has it
        CHECK(near(b.x, 10) && near(std::fabs(b.z - 50), kBusBay));                   // the second is a bay to one side, along the road's width
    }
}

void testEngine(StrataEngine* e) {
    const Transit transit = Transit::parse(makeFeed());
    Manifest manifest;
    manifest.tileSize = kSize;
    manifest.tiles.push_back({0, 0});
    StreamConfig config;
    config.loadRadius = 10;
    config.unloadRadius = 20;
    Stream stream(e, manifest, {0, 0}, config, [](TileKey k, Tile& out, std::string*) {
        out = makeTile(k);
        return TileFetch::Ready;
    });
    CHECK(stream.update(50, 50, 1, 0));
    TransitView view;

    // t = 40: the red bus is halfway, at x = 50 on z = 50, nose to the east.
    view.update(transit, kDate, 40, stream, 50, 50);
    CHECK(view.buses().size() == 1 && view.nearest(5) != nullptr && view.nearest(5)->route == 0);
    CHECK(near(view.buses()[0].x, 50) && near(view.buses()[0].z, 50) && near(view.buses()[0].y, stream.groundAt(50, 50), 0.05));
    CHECK(view.upload(e, transit));
    const uint32_t red = meshAt(e, 50, 50);
    CHECK(red != 0 && meshAt(e, 80, 50) == 0 && meshAt(e, 50, 80) == 0);  // it is there, and nowhere else

    // t = 70: the same bus has gone on 30 m, and it is still the one mesh.
    view.update(transit, kDate, 70, stream, 50, 50);
    CHECK(view.upload(e, transit));
    CHECK(meshAt(e, 50, 50) == 0 && meshAt(e, 80, 50) == red);

    // The blue bus's trip, with no red one running: the slot is rebuilt in the blue.
    view.update(transit, kDate, 1040, stream, 50, 50);
    CHECK(view.buses().size() == 1 && view.buses()[0].route == 1);
    CHECK(view.upload(e, transit));
    CHECK(meshAt(e, 50, 50) != 0);

    // Out of reach, nothing is drawn, and the mesh is given back.
    view.update(transit, kDate, 1040, stream, 50 + 2 * kBusReach, 50);
    CHECK(view.buses().empty() && view.nearest(1e9f) == nullptr);
    CHECK(view.upload(e, transit));
    CHECK(meshAt(e, 50, 50) == 0);

    view.update(transit, kDate, 1040, stream, 50, 50);
    CHECK(view.upload(e, transit));
    view.clear(e);
    CHECK(meshAt(e, 50, 50) == 0);
}

}  // namespace

int main() {
    testMesh();
    testPose();
    testSlots();
    testGlow();
    if (failures) return 1;
    bool have = false;
    {
        Engine probe;
        have = probe.e != nullptr;
    }
    if (!have) {
        std::fprintf(stderr, "test_transit_view: no headless Strata surface here (%s)\n", strata_last_error());
        const char* require = std::getenv("STREETKIT_REQUIRE_GL");
        if (require && *require) return 1;
        std::fprintf(stderr, "test_transit_view: skipped the engine checks\n");
        return 77;
    }
    {
        Engine e;  // one at a time: a context is current for the engine made last
        testEngine(e.e);
    }
    Engine bays;
    testBaysAtAStop(bays.e);
    if (failures) std::fprintf(stderr, "test_transit_view: %d check(s) failed\n", failures);
    return failures ? 1 : 0;
}

// Stream (tile_stream.h) against a real Strata engine: the staged upload, abandoning a half-uploaded tile, the trees kept
// per tile, the source's Pending and Failed answers, restart and the night meshes. The tiles are tiny and built in memory.
//
// Needs a headless Strata surface (EGL with Mesa's llvmpipe on Linux). Where there is none (the Windows runner has no GL)
// the test exits 77, which CTest reports as skipped, unless STREETKIT_REQUIRE_GL is set, as it is in Linux CI.
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <vector>

#include "tile_stream.h"
#include "weather_view.h"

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

constexpr float kSize = 100;       // metres a tile
constexpr int kTiles = 10;         // a row of tiles: {0, 0} .. {9, 0}
constexpr double kOneStep = 1e-9;  // a budget no step fits inside: an update runs one step of the tile in progress
constexpr double kSlowRead = 3;    // ms the source takes to read a tile, so a small budget is spent by it

void busyWait(double ms) {
    const auto t0 = Clock::now();
    while (msSince(t0) < ms) {
    }
}

// A tile 100 m across: a ramp for ground, one 20 m building in the middle, and `trees` trees along its south edge.
Tile makeTile(TileKey key, int trees, int buildings = 1, int samples = 4) {
    Tile t;
    t.key = key;
    t.size = kSize;
    t.samples = samples;
    t.cell = kSize / static_cast<float>(samples - 1);
    for (int r = -1; r <= t.samples; ++r)
        for (int c = -1; c <= t.samples; ++c) t.heights.push_back(static_cast<float>(c + 1) * 0.5f);
    t.colors.assign(static_cast<size_t>(t.samples * t.samples * 3), 120);
    // A box, 40..60 in x and z, 12 m high: four walls (a, b on the ground, then b, a at the eave) and a roof, each a fan.
    TileMesh m;
    const float lo = 40, hi = 60, top = 12;
    auto face = [&](const float (&v)[4][3], int8_t nx, int8_t ny, int8_t nz) {
        const uint32_t first = static_cast<uint32_t>(m.positions.size() / 3);
        for (const auto& p : v) {
            m.positions.insert(m.positions.end(), {p[0], p[1], p[2]});
            m.normals.insert(m.normals.end(), {nx, ny, nz, 0});
            m.colors.insert(m.colors.end(), {200, 190, 180, 255});
        }
        m.indices.insert(m.indices.end(), {first, first + 1, first + 2, first, first + 2, first + 3});
    };
    face({{lo, 0, lo}, {hi, 0, lo}, {hi, top, lo}, {lo, top, lo}}, 0, 0, -127);
    face({{hi, 0, lo}, {hi, 0, hi}, {hi, top, hi}, {hi, top, lo}}, 127, 0, 0);
    face({{hi, 0, hi}, {lo, 0, hi}, {lo, top, hi}, {hi, top, hi}}, 0, 0, 127);
    face({{lo, 0, hi}, {lo, 0, lo}, {lo, top, lo}, {lo, top, hi}}, -127, 0, 0);
    face({{lo, top, lo}, {hi, top, lo}, {hi, top, hi}, {lo, top, hi}}, 0, 127, 0);
    for (int i = 1; i < buildings; ++i) t.meshes.push_back(m);   // the same box again: more meshes, nothing else changes
    t.meshes.push_back(std::move(m));
    t.footprints.push_back({{lo, lo, hi, lo, hi, hi, lo, hi}});
    for (int i = 0; i < trees; ++i) t.trees.push_back({5.0f + 8.0f * static_cast<float>(i), 0, 95, 9, 3, 0.1f, 0.5f, 0.1f});
    return t;
}

// A world of kTiles tiles in a row with one named road across the south of each, so that every tile has lamps.
struct World {
    Manifest manifest;
    std::map<TileKey, int> trees;                 // trees in each tile
    std::map<TileKey, TileFetch> answer;          // what the source says for a tile, when not Ready
    double readMs = 0;                            // how long a read takes
    int reads = 0;                                // calls that were Ready
    int buildings = 1;                            // building meshes in each tile
    int samples = 4;                              // ground samples along a tile: a tile cannot be cut into more bands than it has rows

    explicit World(int treesPerTile = 3, int tiles = kTiles) {
        manifest.tileSize = kSize;
        for (int i = 0; i < tiles; ++i) {
            manifest.tiles.push_back({i, 0});
            trees[{i, 0}] = treesPerTile + i;     // every tile has its own number
        }
        manifest.streets.addName(0, "Main Street");
        StreetRoad r;
        r.street = 0;
        r.en = {0, 20, kSize * static_cast<float>(tiles), 20};       // north = 20: z = 80 in the start tile
        manifest.streets.roads.push_back(r);
    }

    TileSource source() {
        return [this](TileKey k, Tile& out, std::string* err) {
            const auto a = answer.find(k);
            if (a != answer.end() && a->second != TileFetch::Ready) {
                if (a->second == TileFetch::Failed && err) *err = "no such tile (test)";
                return a->second;
            }
            busyWait(readMs);
            ++reads;
            out = makeTile(k, trees[k], buildings, samples);
            return TileFetch::Ready;
        };
    }
};

StreamConfig config(float radius) {
    StreamConfig c;
    c.loadRadius = radius;
    c.unloadRadius = radius + 10;
    c.maxTiles = 60;
    return c;
}

constexpr TileKey kStart{0, 0};
float centreX(int tile) { return static_cast<float>(tile) * kSize + kSize / 2; }
constexpr float kCentreZ = kSize / 2;

// Runs updates one step at a time until the tile in progress is in, at most `most` of them. Returns the steps run.
int finish(Stream& s, float x, float z, int most = 40) {
    int n = 0;
    while (s.loading() && n < most) {
        CHECK(s.update(x, z, 1, kOneStep));
        ++n;
    }
    return n;
}

// Starts the tile under (x, z) and leaves it part way: the slow read spends the small budget, after the first step.
void startPending(Stream& s, World& w, float x, float z) {
    w.readMs = kSlowRead;
    CHECK(s.update(x, z, 1, 0.5));
    w.readMs = 0;
}

struct Engine {
    StrataEngine* e = nullptr;
    explicit Engine(int size = 64) {
        StrataEngineDesc d{};
        d.struct_size = sizeof d;
        d.abi_version = STRATA_ABI_VERSION;
        d.surface = STRATA_SURFACE_HEADLESS;
        d.width = d.height = size;
        const StrataStatus st = strata_create(&d, &e);
        if (st != STRATA_OK) e = nullptr;
    }
    ~Engine() {
        if (e) strata_destroy(e);
    }
};

// One frame from straight above (50, 80) in the start tile, where a lamp's pool lies, as bytes.
std::vector<uint8_t> frame(StrataEngine* e) {
    const float eye[3] = {50, 40, 80}, at[3] = {50, 0, 80}, up[3] = {0, 0, -1};
    CHECK(strata_resize(e, 64, 64) == STRATA_OK);
    StrataCamera cam{};
    CHECK(strata_camera_look_at(eye, at, up, 60.0f, 1.0f, 0.1f, 200.0f, &cam) == STRATA_OK);
    StrataLighting light{};
    light.mode = STRATA_LIGHTING_LEGACY;
    light.legacy_direction[1] = -1;
    light.legacy_ambient = 0.5f;
    StrataFrameDesc fd{};
    fd.clear_flags = STRATA_CLEAR_COLOR | STRATA_CLEAR_DEPTH;
    fd.clear_color[3] = 1;
    CHECK(strata_set_camera(e, &cam) == STRATA_OK);
    CHECK(strata_set_lighting(e, &light) == STRATA_OK);
    CHECK(strata_begin_frame(e, &fd) == STRATA_OK);
    if (strata_end_frame(e) != STRATA_OK) { std::fprintf(stderr, "end_frame: %s\n", strata_last_error()); ++failures; }
    std::vector<uint8_t> px(64 * 64 * 4);
    int32_t w = 0, h = 0;
    CHECK(strata_read_pixels_rgba8(e, px.data(), static_cast<int32_t>(px.size()), &w, &h) == STRATA_OK);
    CHECK(w == 64 && h == 64);
    return px;
}

// ---------------------------------------------------------------------------------------------------------------

void testWholeTile(StrataEngine* e) {
    World w;
    Stream s(e, w.manifest, kStart, config(10), w.source());
    CHECK(s.tileCount() == 0 && !s.walkable(50, 50) && s.meshes() == 0);
    CHECK(s.update(50, 50, 1, 0));
    CHECK(s.tileCount() == 1 && s.walkable(50, 50) && !s.walkable(150, 50));
    CHECK(s.waiting() == 0 && !s.loading());
    CHECK(s.meshes() >= 2);                      // at least the terrain and the building
    CHECK(s.solids().inside(50, 50) && !s.solids().inside(20, 20));
    CHECK(s.trees().size() == 3 * 2);            // a trunk and a crown each
    CHECK(s.groundAt(0, 0) == 0.0f && s.groundAt(50, 50) > 0.0f);
    CHECK(s.loads() == 1 && s.unloads() == 0);
}

void testStaged(StrataEngine* e) {
    int wholeMeshes = 0;
    {
        World w;
        Stream whole(e, w.manifest, kStart, config(10), w.source());
        CHECK(whole.update(50, 50, 1, 0));
        wholeMeshes = whole.meshes();
        CHECK(wholeMeshes >= 2);
    }
    World w;
    Stream s(e, w.manifest, kStart, config(10), w.source());
    startPending(s, w, 50, 50);
    // Part way: counted as waiting, not in, and nothing walks on or collides with it.
    CHECK(s.loading());
    CHECK(s.tileCount() == 0 && !s.walkable(50, 50) && s.waiting() == 1);
    CHECK(s.trees().empty() && !s.solids().inside(50, 50));
    CHECK(s.loads() == 0);
    // A budget that does not fit one step runs exactly one step, so the tile takes several updates.
    int n = 0;
    while (s.loading() && n < 40) {
        CHECK(s.update(50, 50, 1, kOneStep));
        if (s.loading()) CHECK(s.tileCount() == 0 && s.waiting() == 1 && !s.walkable(50, 50));
        ++n;
    }
    CHECK(n >= 4 && n < 40);                     // terrain, its upload, a building, the solids, the finish at least
    CHECK(!s.loading() && s.tileCount() == 1 && s.walkable(50, 50) && s.waiting() == 0);
    CHECK(s.meshes() == wholeMeshes);
    CHECK(s.solids().inside(50, 50) && s.trees().size() == 6);
    CHECK(s.loads() == 1);
    // And it stays: another update asks for nothing.
    CHECK(s.update(50, 50, 1, kOneStep));
    CHECK(s.tileCount() == 1 && s.meshes() == wholeMeshes && w.reads == 1);

    // A budget that fits it all (and a start) gets a tile in with one update, like budget 0.
    World w2;
    Stream t(e, w2.manifest, kStart, config(10), w2.source());
    CHECK(t.update(50, 50, 1, 60000));
    CHECK(t.tileCount() == 1 && t.meshes() == wholeMeshes);
    // The config's budget is the default one: tiny, so one update only starts the tile.
    World w3;
    StreamConfig c = config(10);
    c.uploadBudgetMs = 0.5;
    Stream u(e, w3.manifest, kStart, c, w3.source());
    w3.readMs = kSlowRead;
    CHECK(u.update(50, 50, 1));
    CHECK(u.loading() && u.tileCount() == 0);
    w3.readMs = 0;
    for (int i = 0; i < 50 && u.tileCount() == 0; ++i) CHECK(u.update(50, 50, 1));
    CHECK(u.tileCount() == 1 && u.meshes() == wholeMeshes);
}

// A budget that planning has already spent still lets a tile start and take its first step, so tiles never starve.
void testProgress(StrataEngine* e) {
    World w;
    Stream s(e, w.manifest, kStart, config(10), w.source());
    CHECK(s.update(50, 50, 1, kOneStep));   // nothing in progress, a budget no step fits inside
    CHECK(s.loading() && s.tileCount() == 0 && w.reads == 1);
    finish(s, 50, 50);
    CHECK(s.tileCount() == 1 && !s.loading());
    // The same one update at a time over a row of tiles: each update moves something forward, until all are in.
    World row;
    Stream r(e, row.manifest, kStart, config(250), row.source());
    int updates = 0;
    while (r.waiting() > 0 || updates == 0) {
        CHECK(r.update(centreX(1), kCentreZ, 1, kOneStep));
        if (++updates > 400) break;
    }
    CHECK(updates <= 400 && r.waiting() == 0 && r.tileCount() >= 3);
}

// The terrain in bands and a big building in pieces make the same tile in more steps and more meshes.
void testBandsAndPieces(StrataEngine* e) {
    World w;
    StreamConfig c = config(10);
    Stream whole(e, w.manifest, kStart, c, w.source());
    CHECK(whole.update(50, 50, 1, 0));
    const int wholeSteps = [&] {
        World v;
        Stream t(e, v.manifest, kStart, c, v.source());
        return 1 + [&] { int n = 0; CHECK(t.update(50, 50, 1, kOneStep)); while (t.loading() && n < 99) { CHECK(t.update(50, 50, 1, kOneStep)); ++n; } return n; }();
    }();

    World v;
    c.terrainBands = 3;
    c.meshChunkTriangles = 4;   // the building's ten triangles: pieces of 4, 4 and 2
    Stream s(e, v.manifest, kStart, c, v.source());
    CHECK(s.update(50, 50, 1, kOneStep));
    int steps = 1;
    while (s.loading() && steps < 99) {
        CHECK(s.update(50, 50, 1, kOneStep));
        ++steps;
    }
    CHECK(s.tileCount() == 1 && s.walkable(50, 50));
    CHECK(steps == wholeSteps + 4 + 2);           // two more bands (a build and an upload each), two more building pieces
    CHECK(s.meshes() == whole.meshes() + 2 + 2);
    CHECK(s.solids().inside(50, 50) && s.trees().size() == 3 * 2);
    for (float x : {5.0f, 33.0f, 50.0f, 71.0f, 95.0f})
        for (float z : {5.0f, 34.0f, 50.0f, 66.0f, 95.0f}) CHECK(s.groundAt(x, z) == whole.groundAt(x, z));
    CHECK(s.groundAt(50, 50) > 0.0f);
}

void testBandsDraw(StrataEngine* e) {
    // Drawn from above, the cut terrain and building look as the whole ones do.
    World w;
    StreamConfig c = config(10);
    std::vector<uint8_t> flat;
    {
        Stream whole(e, w.manifest, kStart, c, w.source());
        CHECK(whole.update(50, 50, 1, 0));
        flat = frame(e);
    }
    World v;
    c.terrainBands = 3;
    c.meshChunkTriangles = 4;
    Stream s(e, v.manifest, kStart, c, v.source());
    CHECK(s.update(50, 50, 1, 0));
    CHECK(frame(e) == flat);
}

void testMaxLoads(StrataEngine* e) {
    World w;
    Stream s(e, w.manifest, kStart, config(60), w.source());   // from (95, 50): the start tile and the next
    CHECK(s.update(95, 50, 1, 0));
    CHECK(s.tileCount() == 1 && s.waiting() == 1);
    CHECK(s.update(95, 50, 1, 0));
    CHECK(s.tileCount() == 2 && s.waiting() == 0);
    // maxLoads limits new tiles only: the one in progress is finished first.
    World v;
    Stream t(e, v.manifest, kStart, config(60), v.source());
    startPending(t, v, 95, 50);
    CHECK(t.loading());
    CHECK(t.update(95, 50, 0, kOneStep));      // no new tiles, but the one begun goes on
    int n = 0;
    while (t.loading() && n++ < 40) CHECK(t.update(95, 50, 0, kOneStep));
    CHECK(t.tileCount() == 1 && t.waiting() == 1);
}

void testAbandon(StrataEngine* e) {
    // A tile left after `steps` of its steps, from the first to the last before it is let in, then the viewer turns away.
    for (int steps = 0; steps < 12; ++steps) {
        World w;
        Stream s(e, w.manifest, kStart, config(10), w.source());
        startPending(s, w, 50, 50);
        for (int i = 0; i < steps && s.loading(); ++i) CHECK(s.update(50, 50, 1, kOneStep));
        if (!s.loading()) {
            CHECK(steps >= 4);                   // it can only have finished when it had no steps left
            continue;
        }
        CHECK(steps < 1 || s.meshes() >= 1);     // the terrain is on the GPU from the second step
        // The viewer is now 400 m east: the start tile is nowhere near the plan, so it is abandoned, and the tile there starts.
        CHECK(s.update(centreX(4), kCentreZ, 1, 0));
        CHECK(!s.solids().inside(50, 50));       // its footprints are gone, whichever step it had got to
        CHECK(s.tileCount() == 1 && s.walkable(centreX(4), kCentreZ) && !s.walkable(50, 50));
        World ref;
        Stream one(e, ref.manifest, kStart, config(10), ref.source());
        CHECK(one.update(50, 50, 1, 0));
        CHECK(s.meshes() == one.meshes());       // nothing of the abandoned tile is left over
    }
    {
        // Turning away from a half-loaded tile toward nothing: no mesh stays.
        World w;
        Stream s(e, w.manifest, kStart, config(10), w.source());
        startPending(s, w, 50, 50);
        CHECK(s.update(50, 50, 1, kOneStep));      // the terrain uploaded
        CHECK(s.loading() && s.meshes() >= 1);
        CHECK(s.update(-5000, 50, 1, 0));
        CHECK(!s.loading() && s.meshes() == 0 && s.tileCount() == 0 && s.waiting() == 0 && !s.solids().inside(50, 50));
    }
    {
        // A loaded tile stays through it: the neighbour that was half done is the one that goes.
        World w;
        Stream s(e, w.manifest, kStart, config(60), w.source());
        CHECK(s.update(95, 50, 1, 0));
        const int one = s.meshes();
        CHECK(s.tileCount() == 1);
        startPending(s, w, 95, 50);              // the next tile, part way
        CHECK(s.update(95, 50, 1, kOneStep));
        CHECK(s.loading() && s.meshes() > one);
        CHECK(s.update(20, 50, 1, 0));           // 80 m from the next tile: out of the plan, the start tile stays
        CHECK(!s.loading() && s.tileCount() == 1 && s.meshes() == one && s.waiting() == 0);
        CHECK(s.solids().inside(50, 50) && !s.solids().inside(150, 50));
        CHECK(s.trees().size() == 3 * 2);
    }
}

// Tree shapes need no GPU: a negative crown is a conifer, drawn as a trunk and a stack of narrowing boughs
// (or, under kJuniperHeight, as a juniper bush).
void testConifers() {
    const Tree broadleaf{10, 2, 20, 12, 3, 0.1f, 0.4f, 0.1f}, conifer{10, 2, 20, 12, -3, 0.1f, 0.4f, 0.1f};
    CHECK(!broadleaf.conifer() && conifer.conifer() && conifer.crownRadius() == 3);
    std::vector<StrataRenderItem> items;
    appendTreeItems(broadleaf, 100, 200, items);
    CHECK(items.size() == 2 && items[1].kind == STRATA_PRIMITIVE_SPHERE && items[1].position[0] == 110 && items[1].position[2] == 220);
    items.clear();
    appendTreeItems(conifer, 100, 200, items);
    CHECK(items.size() == 1 + static_cast<size_t>(kConiferBoughs));
    for (size_t i = 1; i < items.size(); ++i) CHECK(isEvergreen(items[i]));   // needles stay through autumn and winter
    float widest = 0, previous = 1e9f, lowest = 1e9f, topY = 0;
    for (size_t i = 1; i < items.size(); ++i) {
        CHECK(items[i].kind == STRATA_PRIMITIVE_SPHERE && items[i].position[0] == 110 && items[i].position[2] == 220);
        CHECK(items[i].scale[0] < previous);                     // each bough is narrower than the one under it
        previous = items[i].scale[0];
        widest = std::max(widest, items[i].scale[0]);
        lowest = std::min(lowest, items[i].position[1] - items[i].scale[1] * 0.5f);
        topY = std::max(topY, items[i].position[1] + items[i].scale[1] * 0.5f);
    }
    CHECK(widest <= 6 && widest > 5);                            // about as wide as the crown
    CHECK(lowest >= 2 + kEyeHeight);                             // the lowest branches clear a walker's head
    CHECK(items[0].scale[1] * 2 >= 0.28f * 12);                  // a trunk shows below them
    CHECK(topY <= 2 + 12 + 1.5f);                                // and the top is near the tree's top
    // A short conifer is a juniper: a few lumps from the ground up, no trunk, about as wide as it is tall.
    const Tree juniper{0, 0, 0, 4, -1, 0.1f, 0.4f, 0.1f};
    items.clear();
    appendTreeItems(juniper, 0, 0, items);
    CHECK(items.size() == static_cast<size_t>(kJuniperLumps));
    float jLow = 1e9f, jTop = 0, jWide = 0;
    for (const auto& it : items) {
        CHECK(it.kind == STRATA_PRIMITIVE_SPHERE);
        jLow = std::min(jLow, it.position[1] - it.scale[1] * 0.5f);
        jTop = std::max(jTop, it.position[1] + it.scale[1] * 0.5f);
        jWide = std::max(jWide, 2 * (std::hypot(it.position[0], it.position[2]) + it.scale[0] * 0.5f));   // footprint across
    }
    CHECK(jLow <= 0.5f && jTop <= 4.01f && jWide >= 4 * 0.6f && jWide <= 4 * 1.6f);
    std::vector<StrataRenderItem> j1, j2;
    appendTreeItems(juniper, 0, 0, j1);
    appendTreeItems(juniper, 0, 0, j2);
    CHECK(j1[0].position[0] == j2[0].position[0] && j1[0].color[2] == j2[0].color[2]);   // the same bush every load
    // Two trees in one forest differ in tone, and the same tree always has the same one.
    std::vector<StrataRenderItem> a, b, again;
    appendTreeItems(Tree{10, 0, 20, 12, -3, 0.1f, 0.4f, 0.1f}, 0, 0, a);
    appendTreeItems(Tree{33, 0, 47, 12, -3, 0.1f, 0.4f, 0.1f}, 0, 0, b);
    appendTreeItems(Tree{10, 0, 20, 12, -3, 0.1f, 0.4f, 0.1f}, 0, 0, again);
    CHECK(a[3].color[1] != b[3].color[1] && a[3].color[1] == again[3].color[1]);
}

// A palm needs no GPU to be measured: it stands as tall as its tree, leans only a little and costs less than one ball of leaves.
void testPalmShape() {
    Tree t{10, 2, 20, 12, 2.6f, 0.1f, 0.4f, 0.1f};
    t.shape = TreeShape::Palm;
    const Palm palm = palmOf(t, 100, 200), again = palmOf(t, 100, 200);
    CHECK(palm.x == 110 && palm.z == 220 && palm.turn == again.turn && palm.lean == again.lean);
    const std::array<float, 3> foot = palm.trunkAt(0), top = palm.trunkAt(1);
    CHECK(foot[0] == 0 && foot[1] == 0 && std::hypot(top[0], top[2]) < 0.17f * 12 && top[1] > 10 && top[1] < 12);
    const PalmMesh trunk = palmTrunkMesh(), crown = palmCrownMesh(), far = palmFarMesh();
    constexpr size_t kBall = 16 * 24 * 2;   // the triangles of Strata's sphere
    CHECK(trunk.triangles() + crown.triangles() < kBall && far.triangles() < kBall / 8);
    float low = 0, high = 0, wide = 0;
    for (size_t i = 0; i < crown.positions.size(); i += 3) {
        wide = std::max(wide, std::hypot(crown.positions[i], crown.positions[i + 2]));
        low = std::min(low, crown.positions[i + 1]);
        high = std::max(high, crown.positions[i + 1]);
    }
    CHECK(wide > 0.8f && wide < 1.25f && low < -0.4f && high > 0.25f && high < 0.7f);   // it reaches out about its radius and droops
    std::vector<StrataRenderItem> items;   // for a Strata that cannot draw instances
    appendTreeItems(t, 0, 0, items);
    CHECK(items.size() == 2 && isEvergreen(items[1]));
    t.shape = TreeShape::Evergreen;
    items.clear();
    appendTreeItems(t, 0, 0, items);
    CHECK(items.size() == 3 && isEvergreen(items[1]) && isEvergreen(items[2]) && items[1].scale[0] > items[1].scale[1]);
}

// Palms are the engine's own instanced meshes: three of them however many palms there are, gone and placed again with their tiles.
void testPalms(StrataEngine* e) {
    World w;
    const TileSource plain = w.source();
    Stream s(e, w.manifest, kStart, config(60), [&](TileKey k, Tile& out, std::string* err) {
        const TileFetch got = plain(k, out, err);
        for (Tree& t : out.trees) t.shape = TreeShape::Palm;
        return got;
    });
    CHECK(s.update(95, 50, 2, 0));                             // tile 0: 3 trees, tile 1: 4 trees
    if (!PalmField::supported()) {
        CHECK(s.trees().size() == (3 + 4) * 2);
        return;
    }
    const int meshes = s.meshes();
    CHECK(s.treesNear(95, 50, 300).empty() && s.palms().near() + s.palms().far() == 7 && s.palms().near() > 0);
    CHECK(s.meshes() == meshes + 3);
    s.treesNear(96, 50, 300);
    CHECK(s.meshes() == meshes + 3);
    CHECK(frame(e).size() > 0);
    CHECK(s.treesNear(95, 50, 20).empty() && s.palms().near() + s.palms().far() < 7);
}

// Nor does a broad evergreen: it stands as tall and as wide as its tree, costs less than one ball of leaves, and only some of the
// low ones are in flower.
void testBroadTreeShape() {
    Tree t{10, 2, 20, 12, 5, 0.1f, 0.4f, 0.1f};
    t.shape = TreeShape::Evergreen;
    const BroadTree one = broadTreeOf(t, 100, 200), again = broadTreeOf(t, 100, 200);
    CHECK(one.x == 110 && one.z == 220 && one.turn == again.turn && one.g == again.g && one.flower == -1);
    const PlantMesh near = broadNearMesh(), far = broadFarMesh(), blossoms = broadBlossomMesh();
    constexpr size_t kBall = 16 * 24 * 2;
    CHECK(near.triangles() + blossoms.triangles() < 2 * kBall && far.triangles() < kBall / 6);   // no more than the two balls before
    for (const PlantMesh* m : {&near, &far}) {
        float low = 1, high = 0, wide = 0;
        for (size_t i = 0; i < m->positions.size(); i += 3) {
            wide = std::max(wide, std::hypot(m->positions[i], m->positions[i + 2]));
            low = std::min(low, m->positions[i + 1]);
            high = std::max(high, m->positions[i + 1]);
        }
        CHECK(low == 0 && high > 0.85f && high < 1.1f && wide > 0.8f && wide < 1.25f);
        for (uint32_t i : m->indices) CHECK(i < m->positions.size() / 3);
    }
    int flowering = 0;
    for (int i = 0; i < 300; ++i) {
        t.x = static_cast<float>(i) * 1.7f, t.height = 5;
        flowering += broadTreeOf(t, 0, 0).flower >= 0 ? 1 : 0;
    }
    CHECK(flowering > 50 && flowering < 160);
}

// The pictures of leaves: solid where the trunk and the limbs take their colour, leaf and gap on the rest, and as light as said.
void testLeafPictures() {
    for (const LeafPicture& p : {frondPicture(), twigPicture(), clumpPicture()}) {
        CHECK(p.rgba.size() == static_cast<size_t>(p.wide * p.high) * 4);
        const auto texel = [&](int x, int y) { return &p.rgba[static_cast<size_t>(y * p.wide + x) * 4]; };
        for (int y = 0; y < kSolidTexels; ++y)
            for (int x = 0; x < kSolidTexels; ++x) CHECK(texel(x, y)[0] == 255 && texel(x, y)[3] == 255);
        CHECK(kSolidAt * static_cast<float>(std::max(p.wide, p.high)) < kSolidTexels && kCardFrom * static_cast<float>(std::min(p.wide, p.high)) > kSolidTexels);
        float leaf = 0, light = 0;
        for (size_t i = 0; i < p.rgba.size(); i += 4)
            if (static_cast<float>(p.rgba[i + 3]) > 255 * kLeafCut) leaf += 1, light += static_cast<float>(p.rgba[i]) / 255;
        CHECK(leaf > 0.3f * static_cast<float>(p.wide * p.high) && leaf < 0.7f * static_cast<float>(p.wide * p.high) && std::fabs(light / leaf - kLeafMean) < 0.07f);
    }
    for (const PlantMesh& m : {palmCrownMesh(), broadNearMesh(), broadFarMesh(), spreadNearMesh(), spreadFarMesh()}) {
        CHECK(m.uvs.size() / 2 == m.positions.size() / 3);
        for (float at : m.uvs) CHECK(at == kSolidAt || (at >= kCardFrom && at <= 1));
    }
}

// The far plants out of view are not drawn; a steep or a wide view has them all, and a small turn changes nothing.
void testPlantLook() {
    const PlantLook north = plantLook(0, 0, 50, 0.5f), all;
    CHECK(north.sees(0, -100, 100) && !north.sees(0, 100, 100) && !north.sees(100, 0, 100) && all.sees(0, 100, 100));
    CHECK(plantLook(90, 0, 50, 0.5f).sees(100, 0, 100) && plantLook(0, 60, 50, 1).sees(0, 100, 100));
    // Whatever is in the picture is seen: points along its edges, for several pictures.
    for (float pitch : {-35.0f, -12.0f, 0.0f, 20.0f})
        for (float aspect : {0.5f, 1.0f, 2.2f}) {
            const PlantLook look = plantLook(0, pitch, 70, aspect);
            const float p = pitch * 3.14159265f / 180, tall = std::tan(35 * 3.14159265f / 180);
            for (float up = -1; up <= 1; up += 0.25f) {
                const float x = tall * aspect, ahead = std::cos(p) - up * tall * std::sin(p);
                CHECK(look.sees(x, -ahead, std::hypot(x, ahead)));
            }
        }
    PlantWindow w;
    w.look(north);
    w.chosen(0, 0, 100);
    w.look(plantLook(6, 0, 50, 0.5f));
    CHECK(!w.due(0, 0, 100));
    w.look(plantLook(14, 0, 50, 0.5f));
    CHECK(w.due(0, 0, 100));
}

// A tree much wider than usual has a mesh of its own, with its crown up on long limbs, and costs no more than two balls of leaves.
void testSpreadingTreeShape() {
    Tree t{10, 2, 20, 14, 12, 0.1f, 0.4f, 0.1f};
    t.shape = TreeShape::Evergreen;
    CHECK(broadTreeOf(t, 0, 0).spreading());
    t.crown = 6;
    CHECK(!broadTreeOf(t, 0, 0).spreading());
    const PlantMesh near = spreadNearMesh(), far = spreadFarMesh();
    CHECK(near.triangles() < 2 * 16 * 24 * 2 && far.triangles() < 16 * 24 * 2 / 6);
    for (const PlantMesh* m : {&near, &far}) {
        float low = 1, high = 0, wide = 0, lowLeaf = 1;
        for (size_t i = 0; i < m->positions.size(); i += 3) {
            const float out = std::hypot(m->positions[i], m->positions[i + 2]);
            wide = std::max(wide, out);
            low = std::min(low, m->positions[i + 1]);
            high = std::max(high, m->positions[i + 1]);
            if (out > 0.8f) lowLeaf = std::min(lowLeaf, m->positions[i + 1]);
        }
        CHECK(low == 0 && high > 0.9f && high < 1.1f && wide > 0.85f && wide < 1.2f && lowLeaf > 0.5f);
        for (uint32_t i : m->indices) CHECK(i < m->positions.size() / 3);
    }
}

// The grain keeps the mean colour of what it lies on, repeats without a seam and is the same each time.
void testGrainPicture() {
    for (const GrainKind& kind : {kGroundGrain, kRoadGrain}) {
        const std::vector<uint8_t> picture = grainPicture(kind);
        const size_t n = static_cast<size_t>(kind.texels);
        CHECK(picture.size() == n * n * 4 && picture == grainPicture(kind));
        double mean = 0, inside = 0, seam = 0;
        for (size_t y = 0; y < n; ++y)
            for (size_t x = 0; x < n; ++x) {
                const int v = picture[(y * n + x) * 4], next = picture[(y * n + (x + 1) % n) * 4];
                mean += v / 255.0;
                (x + 1 < n ? inside : seam) += std::abs(v - next);
            }
        mean /= static_cast<double>(n * n);
        CHECK(std::fabs(mean - static_cast<double>(kGrainMean)) < 0.005);
        CHECK(seam / static_cast<double>(n) < 1.3 * inside / static_cast<double>(n * (n - 1)));
        CHECK(std::fmod(500.0f, kind.metres) == 0);
    }
    std::vector<float> colours = {0.3f, 0.3f, 0.3f};
    const std::vector<float> uvs = layGrain(kGroundGrain, {102, 5, 208}, colours, 100, 200);
    CHECK(uvs.size() == 2 && uvs[0] == 0.5f && uvs[1] == 2.0f && std::fabs(colours[0] * kGrainMean - 0.3f) < 1e-6f);
}

// With grain a tile takes as many meshes as without, and still draws.
void testGrainedStream(StrataEngine* e) {
    World w;
    StreamConfig grained = config(60);
    grained.surfaceGrain = true;
    int meshes = 0;
    for (const StreamConfig& c : {config(60), grained}) {
        Stream s(e, w.manifest, kStart, c, w.source());
        CHECK(s.update(95, 50, 2, 0) && s.tileCount() == 2);
        CHECK(frame(e).size() > 0);
        if (meshes) CHECK(s.meshes() == meshes);
        meshes = s.meshes();
    }
}

// Broad evergreens are five instanced meshes however many there are, beside the palms' three.
void testBroadTrees(StrataEngine* e) {
    World w;
    const TileSource plain = w.source();
    Stream s(e, w.manifest, kStart, config(60), [&](TileKey k, Tile& out, std::string* err) {
        const TileFetch got = plain(k, out, err);
        for (size_t i = 0; i < out.trees.size(); ++i) out.trees[i].shape = i == 0 ? TreeShape::Palm : TreeShape::Evergreen;
        return got;
    });
    CHECK(s.update(95, 50, 2, 0));                             // tile 0: 3 trees, tile 1: 4 trees, one a palm in each
    if (!plantMeshesSupported()) return;
    const int meshes = s.meshes();
    CHECK(s.treesNear(95, 60, 300).empty() && s.broadTrees().near() + s.broadTrees().far() == 5 && s.broadTrees().near() > 0);
    CHECK(s.palms().near() + s.palms().far() == 2 && s.meshes() == meshes + 8);
    CHECK(frame(e).size() > 0);
    CHECK(s.treesNear(95, 50, 20).empty() && s.broadTrees().near() + s.broadTrees().far() < 5);
}

void testTrees(StrataEngine* e) {
    World w;
    Stream s(e, w.manifest, kStart, config(60), w.source());
    CHECK(s.update(95, 50, 2, 0));               // tile 0: 3 trees, tile 1: 4 trees
    CHECK(s.tileCount() == 2 && s.trees().size() == (3 + 4) * 2);
    // Trees are placed in world space: tile 1's are east of x = 100.
    int east = 0;
    for (const StrataRenderItem& t : s.trees()) east += t.position[0] > kSize ? 1 : 0;
    CHECK(east == 4 * 2);
    CHECK(s.treesNear(95, 90, 60).size() > 0);
    // Drop the first tile (the viewer walks on) and keep the second: its trees stay, and are still found.
    CHECK(s.update(190, 50, 0, 0));              // 90 m from the start tile: unloaded
    CHECK(!s.walkable(50, 50) && s.walkable(150, 50));
    CHECK(s.trees().size() == 4 * 2);
    for (const StrataRenderItem& t : s.trees()) CHECK(t.position[0] > kSize && t.position[0] < 2 * kSize);
    CHECK(s.treesNear(115, 95, 100).size() == 4 * 2);   // within full range of all of them
    CHECK(s.treesNear(50, 95, 20).empty());             // nothing near where the first tile's were
    // Three tiles in turn, the first dropped: the others' trees are the ones left, in their own places.
    World y;
    Stream q(e, y.manifest, kStart, config(60), y.source());
    CHECK(q.update(95, 50, 2, 0));
    CHECK(q.update(190, 50, 1, 0));              // tile 0 unloads, tile 2 (5 trees) loads beside tile 1 (4)
    CHECK(q.tileCount() == 2 && !q.walkable(50, 50) && q.trees().size() == (4 + 5) * 2);
    CHECK(q.treesNear(215, 95, 40).size() > 0);
    // A tile on its own, after the viewer moved on.
    World x;
    Stream r(e, x.manifest, {1, 0}, config(10), x.source());
    CHECK(r.update(50, 50, 1, 0));               // x is from the start tile {1, 0}
    CHECK(r.update(150, 50, 1, 0));              // tile 1 unloads (100 m off, past 20), tile 2 loads
    CHECK(r.tileCount() == 1 && r.trees().size() == 5 * 2);
    for (const StrataRenderItem& tr : r.trees()) CHECK(tr.position[0] > kSize && tr.position[0] < 2 * kSize);
}

void testPendingAndFailed(StrataEngine* e) {
    World w;
    w.answer[kStart] = TileFetch::Pending;
    Stream s(e, w.manifest, kStart, config(10), w.source());
    CHECK(s.update(50, 50, 1, 0));
    CHECK(s.tileCount() == 0 && s.waiting() == 1 && !s.loading() && s.meshes() == 0);
    CHECK(s.update(50, 50, 1, 0));
    CHECK(s.waiting() == 1 && s.tileCount() == 0);            // still not there: still waiting, still fine
    w.answer.erase(kStart);                                    // it arrives
    CHECK(s.update(50, 50, 1, 0));
    CHECK(s.tileCount() == 1 && s.waiting() == 0);
    // Failed ends the update with false, and does not count the tile as in.
    World f;
    f.answer[kStart] = TileFetch::Failed;
    Stream t(e, f.manifest, kStart, config(10), f.source());
    std::fprintf(stderr, "(the next line, a message about a tile that cannot be read, is expected)\n");
    CHECK(!t.update(50, 50, 1, 0));
    CHECK(t.tileCount() == 0 && !t.loading() && t.meshes() == 0);
    // A tile that was pending while the one before it was half loaded does not stop the update from being asked again.
    World g;
    g.answer[{1, 0}] = TileFetch::Pending;
    Stream u(e, g.manifest, kStart, config(60), g.source());
    CHECK(u.update(95, 50, 5, 0));
    CHECK(u.tileCount() == 1 && u.waiting() == 1);
}

void testRestart(StrataEngine* e) {
    World w;
    Stream s(e, w.manifest, kStart, config(60), w.source());
    CHECK(s.update(95, 50, 2, 0));
    CHECK(s.tileCount() == 2 && s.meshes() >= 4);
    // Restart onto a fresh engine, as after a lost GPU: nothing is left, and the tiles come again.
    Engine fresh;
    CHECK(fresh.e != nullptr);
    s.restart(fresh.e);
    CHECK(s.tileCount() == 0 && s.meshes() == 0 && !s.loading() && s.trees().empty() && !s.walkable(50, 50));
    CHECK(!s.solids().inside(50, 50));
    CHECK(s.update(95, 50, 2, 0));
    CHECK(s.tileCount() == 2 && s.trees().size() == (3 + 4) * 2 && s.solids().inside(50, 50));
    // A tile in progress goes too.
    World v;
    Stream t(e, v.manifest, kStart, config(10), v.source());
    startPending(t, v, 50, 50);
    CHECK(t.loading());
    Engine other;
    t.restart(other.e);
    CHECK(!t.loading() && t.meshes() == 0 && t.tileCount() == 0);
    CHECK(t.update(50, 50, 1, 0));
    CHECK(t.tileCount() == 1 && !t.loading());
}

// The night meshes (lit windows, lamp pools) follow the night level that is current when the tile is let in, however
// the level moved while it was on its way. Seen as pixels: the pools show at night and not by day.
void testNight() {
    // Every picture has an engine of its own: the meshes of an earlier stream would still be in the scene.
    auto drawn = [&](int level, int stepsBefore, bool lateSet) {
        Engine g;
        StrataEngine* e = g.e;
        World w;
        Stream s(e, w.manifest, kStart, config(10), w.source());
        if (!lateSet) CHECK(s.setNightLevel(static_cast<float>(level)));
        startPending(s, w, 50, 50);
        for (int i = 0; i < stepsBefore && s.loading(); ++i) CHECK(s.update(50, 50, 1, kOneStep));
        if (lateSet) CHECK(s.setNightLevel(static_cast<float>(level)));
        finish(s, 50, 50);
        CHECK(s.tileCount() == 1);
        const std::vector<uint8_t> px = frame(e);
        return std::make_pair(px, s.meshes());
    };
    // Whole tiles, as the reference: by day and by night.
    auto dayRef = [&] {
        Engine g;
        StrataEngine* e = g.e;
        World w;
        Stream s(e, w.manifest, kStart, config(10), w.source());
        CHECK(s.update(50, 50, 1, 0));
        return std::make_pair(frame(e), s.meshes());
    }();
    auto nightRef = [&] {
        Engine g;
        StrataEngine* e = g.e;
        World w;
        Stream s(e, w.manifest, kStart, config(10), w.source());
        CHECK(s.update(50, 50, 1, 0));
        CHECK(s.setNightLevel(1));
        return std::make_pair(frame(e), s.meshes());
    }();
    CHECK(dayRef.second == nightRef.second);
    CHECK(dayRef.first != nightRef.first);       // the lamp pools show at night; if not, the rest proves nothing
    // The level set before the tile started, or while it was at its first, middle or last steps.
    for (int steps : {0, 1, 3, 4, 5}) {
        const auto lit = drawn(1, steps, true);
        CHECK(lit.second == nightRef.second);
        CHECK(lit.first == nightRef.first);
    }
    {
        const auto lit = drawn(1, 0, false);
        CHECK(lit.first == nightRef.first);
    }
    // Night comes and goes while a tile is on its way: by day at the end, the pools are out of sight again.
    Engine g;
    StrataEngine* e = g.e;
    World w;
    Stream s(e, w.manifest, kStart, config(10), w.source());
    CHECK(s.setNightLevel(1));
    startPending(s, w, 50, 50);
    for (int i = 0; i < 4 && s.loading(); ++i) CHECK(s.update(50, 50, 1, kOneStep));
    CHECK(s.setNightLevel(0));
    finish(s, 50, 50);
    CHECK(s.tileCount() == 1 && s.meshes() == dayRef.second);
    CHECK(frame(e) == dayRef.first);
    CHECK(s.setNightLevel(1));
    CHECK(frame(e) == nightRef.first);
}


// ---------------------------------------------------------------------------------------------------------------
// Strata holds 256 meshes. A view that wants more tiles than fit with the ground cut finely cuts it more coarsely, and
// one that is full anyway keeps what it has: it must not fail, and it must not stop drawing.

constexpr int kMeshLimit = STRATA_MAX_MESHES;

// Updates one position until nothing waits or the stream stops growing, at most `most` times. False if an update failed.
bool settle(Stream& s, float x, float z, int most = 4000) {
    for (int n = 0; n < most; ++n) {
        if (!s.update(x, z, 4, 0)) return false;
        if (s.waiting() == 0 && !s.loading()) return true;
    }
    return true;
}

void testCoarseGround(StrataEngine* e) {
    World w;
    w.samples = 9;
    StreamConfig c = config(450);
    Stream plain(e, w.manifest, kStart, c, w.source());
    CHECK(settle(plain, 50, 50));
    CHECK(plain.coarseTiles() == 0);
    c.coarseGroundFrom = 150;
    Stream s(e, w.manifest, kStart, c, w.source());
    CHECK(settle(s, 50, 50));
    CHECK(s.tileCount() == plain.tileCount());
    CHECK(s.meshes() == plain.meshes() + s.tileCount());   // one more a tile
    // Tiles 0, 1 and 2 begin 0, 50 and 150 m away: the rest are far.
    CHECK(s.coarseTiles() == s.tileCount() - 3);
    CHECK(s.groundAt(450, 50) == plain.groundAt(450, 50));   // what is walked on is the full ground, whichever is drawn
    const int far = s.coarseTiles();
    CHECK(s.update(45, 50, 0));                              // 155 m from tile 2: far
    CHECK(s.coarseTiles() == far + 1);
    CHECK(s.update(55, 50, 0));                              // 145 m: near enough only from 127.5 m
    CHECK(s.coarseTiles() == far + 1);
    CHECK(s.update(80, 50, 0));
    CHECK(s.coarseTiles() == far);
    w.samples = 8;                                           // an odd number of quads: no half of it
    Stream odd(e, w.manifest, kStart, c, w.source());
    CHECK(settle(odd, 50, 50));
    CHECK(odd.coarseTiles() == 0 && odd.meshes() == plain.meshes());
}

void testWideViewFits(StrataEngine* e) {
    // 60 tiles in a row in view at once, each wanting 6 bands of ground: 60 x 7 meshes would be 420.
    World w(2, 60);
    w.samples = 8;
    StreamConfig c = config(6000);
    c.terrainBands = 6;
    Stream s(e, w.manifest, kStart, c, w.source());
    CHECK(settle(s, 50, 50));
    CHECK(s.tileCount() == 60);
    CHECK(s.peakMeshes() <= kMeshLimit - 8);   // room is left over for the host
    CHECK(!s.meshLimitReached());              // a view that was planned to fit never gets there
    CHECK(s.bandsInView() >= 1 && s.bandsInView() < 6);
    for (int i = 0; i < 60; ++i) CHECK(s.tileMeshes({i, 0}) >= 2);
    // And at night as well: the lit windows and pools take two more a tile where there is room, and never more than that.
    CHECK(s.setNightLevel(1));
    CHECK(s.meshes() <= kMeshLimit - 8);
}

void testNightFitsToo(StrataEngine* e) {
    World w(2, 40);
    w.samples = 8;
    StreamConfig c = config(4000);
    c.terrainBands = 6;
    Stream s(e, w.manifest, kStart, c, w.source());
    CHECK(s.setNightLevel(1));
    CHECK(settle(s, 50, 50));
    CHECK(s.tileCount() == 40 && s.meshes() <= kMeshLimit - 8);
    CHECK(s.tileMeshes({0, 0}) > s.tileMeshes({39, 0}) - 1);   // the nearest tiles keep their night meshes
}

void testShortViewKeepsItsBands(StrataEngine* e) {
    // A short view still cuts the ground as finely as asked: that is what keeps each upload step short.
    World w(2, 10);
    w.samples = 8;
    StreamConfig c = config(250);
    c.terrainBands = 6;
    Stream s(e, w.manifest, kStart, c, w.source());
    CHECK(s.bandsInView() == 6);
    CHECK(settle(s, 250, 50));
    CHECK(s.tileCount() >= 3 && s.bandsInView() == 6);
    for (int i = 0; i < 3; ++i) CHECK(s.tileMeshes({i, 0}) >= 6 + 1);
}

void testBandsStayPut(StrataEngine* e) {
    // Walking along the row, every tile is cut the same way, and the number does not change on the way.
    World w(2, 30);
    w.samples = 8;
    StreamConfig c = config(1200);
    c.unloadRadius = 1400;
    c.terrainBands = 6;
    Stream s(e, w.manifest, kStart, c, w.source());
    const int bands = s.bandsInView();
    CHECK(bands >= 1);
    std::vector<int> seen;
    for (int step = 0; step < 29 * 4; ++step) {
        const float x = 50 + static_cast<float>(step) * 25;
        CHECK(s.update(x, 50, 2, 0));
        CHECK(s.bandsInView() == bands);
        CHECK(s.meshes() <= kMeshLimit - 8);
    }
    CHECK(s.unloads() > 0);
    int sizes = -1;
    for (int i = 0; i < 30; ++i) {
        const int m = s.tileMeshes({i, 0});
        if (m == 0) continue;
        if (sizes < 0) sizes = m;
        CHECK(m == sizes);   // night meshes aside (every tile here has them), all alike
    }
}

void testFullKeepsDrawing(StrataEngine* e) {
    // Tiles of 60 buildings each: no plan for the ground can make six of them fit. The stream keeps what it holds and
    // says so, rather than failing, and the nearest tiles are the ones it holds.
    World w(2, 10);
    w.samples = 8;
    w.buildings = 60;
    StreamConfig c = config(500);
    c.terrainBands = 6;
    Stream s(e, w.manifest, kStart, c, w.source());
    bool ok = true;
    for (int n = 0; n < 200 && ok; ++n) ok = s.update(50, 50, 4, 0);
    CHECK(ok);
    CHECK(s.tileCount() >= 2 && s.tileCount() < 6);
    CHECK(s.meshes() <= kMeshLimit - 8);
    CHECK(s.meshLimitReached());
    CHECK(s.walkable(50, 50) && s.walkable(150, 50));
    // It stops reading tiles it cannot hold, rather than reading one every frame to throw it away.
    const int reads = w.reads;
    for (int n = 0; n < 20; ++n) CHECK(s.update(50, 50, 4, 0));
    CHECK(w.reads == reads);
    // Walking on frees the far ones, and the ones ahead come in.
    const float far = centreX(9);
    for (int n = 0; n < 200; ++n) CHECK(s.update(far, 50, 4, 0));
    CHECK(s.walkable(far, 50) && s.meshes() <= kMeshLimit - 8);
}

void testHostMeshesTakeRoom(StrataEngine* e) {
    // The host has meshes of its own that the stream knows nothing of: Strata refuses a mesh before the stream's own
    // count is full. That is not a failure either.
    constexpr int kHostMeshes = 190;
    const float pos[9] = {0, 0, 0, 1, 0, 0, 0, 0, 1}, nrm[9] = {0, 1, 0, 0, 1, 0, 0, 1, 0}, col[9] = {1, 1, 1, 1, 1, 1, 1, 1, 1};
    const uint32_t idx[3] = {0, 1, 2};
    StrataMesh m{};
    m.positions = pos;
    m.normals = nrm;
    m.colors = col;
    m.indices = idx;
    m.vertex_count = 3;
    m.index_count = 3;
    for (int i = 0; i < kHostMeshes; ++i) {
        uint32_t id = 0;
        CHECK(strata_add_mesh(e, &m, &id) == STRATA_OK);
    }
    World w(2, 20);
    w.samples = 8;
    StreamConfig c = config(2000);
    c.terrainBands = 6;
    Stream s(e, w.manifest, kStart, c, w.source());
    bool ok = true;
    for (int n = 0; n < 300 && ok; ++n) ok = s.update(50, 50, 4, 0);
    CHECK(ok);
    CHECK(s.tileCount() >= 3 && s.tileCount() < 20);
    CHECK(s.meshLimitReached());
    CHECK(s.walkable(50, 50));
    CHECK(frame(e).size() == 64 * 64 * 4);   // and the scene still draws
}

void testPiecesTakeOnlySpare(StrataEngine* e) {
    // Building meshes cut in pieces use spare meshes only: a wide view still fits, with its night meshes, and tiles near
    // the viewer have their lights.
    World w(2, 40);
    w.samples = 8;
    StreamConfig c = config(4000);
    c.terrainBands = 6;
    c.meshChunkTriangles = 4;   // each box (ten triangles) in three pieces if there is room
    Stream s(e, w.manifest, kStart, c, w.source());
    CHECK(settle(s, 50, 50));
    CHECK(s.tileCount() == 40 && s.meshes() <= kMeshLimit - 8 && !s.meshLimitReached());
    CHECK(s.tileMeshes({0, 0}) > s.tileMeshes({39, 0}));   // the first tiles, with room to spare, were cut finer
}

// A new snow cover or grass colour uploads the tiles in memory again, nearest first, and nothing goes missing while it does.
void testRepaint(StrataEngine* e) {
    World w(3, 3);
    Stream s(e, w.manifest, kStart, config(150), w.source());
    CHECK(s.update(centreX(1), kCentreZ, 10, 0));
    CHECK(s.tileCount() == 3 && s.repainting() == 0);
    const int meshes = s.meshes(), reads = w.reads;
    const std::vector<uint8_t> plain = frame(e);
    Conditions winter;
    winter.sky = Sky::Snow;
    winter.snowCover = 1;
    winter.day = 20;
    s.setConditions(winter);
    CHECK(s.repainting() == 3 && !s.groundLook().plain());
    s.setConditions(winter);   // the same look again changes nothing
    CHECK(s.repainting() == 3);
    int rounds = 0;
    while (s.repainting() > 0 && rounds++ < 100) {
        CHECK(s.update(centreX(1), kCentreZ, 1, kOneStep));
        CHECK(s.tileCount() == 3 && s.walkable(centreX(0), kCentreZ) && s.walkable(centreX(2), kCentreZ));   // never a hole
        CHECK(s.meshes() >= meshes);   // the old tile's meshes stay until the new one is in
    }
    CHECK(s.repainting() == 0 && !s.loading());
    CHECK(s.meshes() == meshes && w.reads == reads + 3);
    CHECK(s.solids().inside(centreX(1), kCentreZ) && s.trees().size() == 3 * 2 + 4 * 2 + 5 * 2);
    CHECK(s.loads() == 6 && s.unloads() == 0);
    CHECK(frame(e) != plain);   // the ground is white now
    s.setConditions(Conditions{});   // summer again
    CHECK(s.repainting() == 3);
    rounds = 0;
    while (s.repainting() > 0 && rounds++ < 100) CHECK(s.update(centreX(1), kCentreZ, 1, 0));
    CHECK(frame(e) == plain);
}

// Trees are dressed as they are handed out: bare in winter, in leaf in summer, and as the tiles have them with no season set.
void testSeasonalTrees(StrataEngine* e) {
    World w(4, 1);
    Stream s(e, w.manifest, kStart, config(150), w.source());
    CHECK(s.update(50, 50, 1, 0));
    const size_t kept = s.trees().size();
    CHECK(kept == 8 && s.treesNear(50, 50, 500).size() == kept);
    Conditions c;   // summer
    s.setConditions(c);
    const auto& summer = s.treesNear(50, 50, 500);
    CHECK(summer.size() == kept && summer[1].color[1] == s.trees()[1].color[1] && summer[1].scale[0] == s.trees()[1].scale[0]);
    c.day = 20;
    s.setConditions(c);
    const auto& winter = s.treesNear(50, 50, 500);
    CHECK(winter.size() == 4);   // the trunks; the crowns are branches
    for (const StrataRenderItem& item : winter) CHECK(item.kind == STRATA_PRIMITIVE_CYLINDER);
    CHECK(s.branches().size() == 4 * (1 + kLimbs + kLimbs * kTwigsPerLimb) * 2);   // trees this close have their twigs too
    for (const StrataWideLineVertex& v : s.branches()) CHECK(v.world_width > 0 && v.color[3] > 0);
    s.treesNear(50, 50, 500);   // again: the same branches, not more of them
    CHECK(s.branches().size() == 4 * (1 + kLimbs + kLimbs * kTwigsPerLimb) * 2);
    s.treesNear(1000, 1000, 5000);   // far from them all, they have limbs and no twigs
    CHECK(!s.branches().empty() && s.branches().size() % ((1 + kLimbs) * 2) == 0 && s.branches().size() <= 4 * (1 + kLimbs) * 2);   // some are thinned out by distance
    c.day = 288;
    s.setConditions(c);
    const auto& autumn = s.treesNear(50, 50, 500);
    CHECK(s.branches().empty());
    CHECK(autumn.size() == kept && autumn[1].color[0] > s.trees()[1].color[0] * 2);   // 0.1 red in summer, gold in October
}
// A bare tree's branches leave the trunk's axis and stay inside the crown's reach, the same every time.
void testBareTree(StrataEngine*) {
    const float centre[3] = {10, 8, -4}, wood[3] = {0.2f, 0.15f, 0.1f};
    std::vector<StrataWideLineVertex> a, b, fine;
    bareTreeLines(centre, 3, 6, 4242, false, wood, a);
    bareTreeLines(centre, 3, 6, 4242, false, wood, b);
    bareTreeLines(centre, 3, 6, 4242, true, wood, fine);
    CHECK(a.size() == (1 + kLimbs) * 2 && fine.size() == (1 + kLimbs + kLimbs * kTwigsPerLimb) * 2);
    CHECK(a.size() == b.size() && std::memcmp(a.data(), b.data(), a.size() * sizeof a[0]) == 0);
    for (size_t i = 0; i < a.size(); i += 2) {   // each segment's first end is on the trunk's axis (the leader's start, or up the leader)
        const float dx = a[i].position[0] - centre[0], dz = a[i].position[2] - centre[2];
        CHECK(std::hypot(dx, dz) < 1.0f && a[i].position[1] >= centre[1] - 6 * 0.4f - 1e-3f);
    }
    for (const StrataWideLineVertex& v : fine) CHECK(std::hypot(v.position[0] - centre[0], v.position[2] - centre[2]) < 3 * 2 && v.position[1] < centre[1] + 6 * 2.0f);
    std::vector<StrataWideLineVertex> other;
    bareTreeLines(centre, 3, 6, 4243, false, wood, other);
    CHECK(std::memcmp(a.data(), other.data(), a.size() * sizeof a[0]) != 0);   // no two trees alike
}

// The weather's view: the veil, rain as lines, snow as points, haze that thins with height, and an easy change of weather.
void testWeatherView(StrataEngine* e) {
    WeatherView v;
    CHECK(v.create(e));
    const float eye[3] = {50, 2, 50}, high[3] = {50, 300, 50};
    v.aim(Sky::Clear, 60, 1600, 2);
    v.update(0.016f, eye);
    CHECK(v.lines().empty() && v.points().empty() && v.atmosphere().farPlane == 1600 && v.atmosphere().veil[3] == 0);
    v.aim(Sky::Rain, 60, 1600, 2);
    for (int i = 0; i < 1000; ++i) v.update(0.016f, eye);   // a weather takes two seconds to come on; this is sixteen
    CHECK(v.lines().size() > static_cast<size_t>(kRainDrops) * 2 * 9 / 10 && v.points().empty() && v.atmosphere().farPlane < 1000 && v.atmosphere().veil[3] > 0.8f);
    v.aim(Sky::Snow, 60, 1600, 2);
    for (int i = 0; i < 1000; ++i) v.update(0.016f, eye);
    CHECK(v.lines().empty() && v.points().size() > static_cast<size_t>(kSnowFlakes) * 9 / 10);
    v.aim(Sky::Fog, 60, 1600, 2);
    for (int i = 0; i < 1000; ++i) v.update(0.016f, eye);
    const float fogNear = v.atmosphere().farPlane;
    CHECK(fogNear < 200 && v.lines().empty() && v.points().empty());
    v.aim(Sky::Fog, 60, 1600, 200);   // the same fog seen from 200 m up
    for (int i = 0; i < 1000; ++i) v.update(0.016f, high);
    CHECK(v.atmosphere().farPlane > 590 && v.atmosphere().farPlane < 610);
    v.aim(Sky::Clear, 60, 1600, 200);   // and it does not pass the game's own view
    for (int i = 0; i < 1000; ++i) v.update(0.016f, high);
    CHECK(v.atmosphere().farPlane > 1590);
    CHECK(v.restart(e));   // after a lost GPU
}

// Christmas lights: hung on the tiles in memory when the plan comes, lit with the night, taken down when it goes, and no
// mesh left behind.
void testHoliday(StrataEngine* e) {
    World w;
    Stream s(e, w.manifest, {0, 0}, config(150), w.source());
    CHECK(s.update(50, 50, 100, 0));
    const int plain = s.meshes();
    HolidayPlan plan;
    plan.on = true;
    plan.east = 50;
    plan.north = 50;
    plan.bigTree = true;
    plan.treeEast = 20;
    plan.treeNorth = 80;
    s.setHoliday(plan);
    CHECK(s.repainting() > 0);
    for (int i = 0; i < 20 && s.repainting() > 0; ++i) CHECK(s.update(50, 50, 100, 0));
    CHECK(s.repainting() == 0 && s.holidayBulbs() > 100 && s.meshes() > plain);
    CHECK(s.solids().inside(20, 20));   // the big tree cannot be walked into
    StrataPointLight light{};
    CHECK(!s.holidayLight(light));   // by day
    CHECK(s.setNightLevel(1) && s.tickHoliday(0.2f));
    CHECK(s.holidayLight(light) && light.intensity > 0);
    CHECK(s.tickHoliday(0.2f) && s.tickHoliday(0.2f, false));
    s.setHoliday({});
    for (int i = 0; i < 20 && s.repainting() > 0; ++i) CHECK(s.update(50, 50, 100, 0));
    CHECK(s.holidayBulbs() == 0 && s.meshes() == plain && !s.holidayLight(light) && !s.solids().inside(20, 20));
}

}  // namespace

int main() {
    testConifers();
    testPalmShape();
    testBroadTreeShape();
    testLeafPictures();
    testSpreadingTreeShape();
    testGrainPicture();
    testPlantLook();
    bool have = false;
    {
        Engine probe;   // a context is current for the engine made last, so none is kept while another is in use
        have = probe.e != nullptr;
        if (have) std::printf("test_stream: %s\n", strata_gpu_description(probe.e));
    }
    if (!have) {
        std::fprintf(stderr, "test_stream: no headless Strata surface here (%s)\n", strata_last_error());
        const char* require = std::getenv("STREETKIT_REQUIRE_GL");   // set but empty counts as not set
        if (require && *require) return 1;
        std::fprintf(stderr, "test_stream: skipped\n");
        return 77;
    }
    // A Stream leaves its meshes in the engine when it ends, and Strata holds 256: each group has an engine of its own.
    auto group = [](void (*test)(StrataEngine*)) {
        Engine e;
        CHECK(e.e != nullptr);
        if (e.e) test(e.e);
    };
    group(testWholeTile);
    group(testStaged);
    group(testProgress);
    group(testBandsAndPieces);
    group(testCoarseGround);
    group(testBandsDraw);
    group(testMaxLoads);
    group(testAbandon);
    group(testGrainedStream);
    group(testTrees);
    group(testPalms);
    group(testBroadTrees);
    group(testPendingAndFailed);
    group(testRestart);
    group(testWideViewFits);
    group(testRepaint);
    group(testSeasonalTrees);
    group(testWeatherView);
    group(testBareTree);
    group(testNightFitsToo);
    group(testShortViewKeepsItsBands);
    group(testBandsStayPut);
    group(testFullKeepsDrawing);
    group(testHostMeshesTakeRoom);
    group(testPiecesTakeOnlySpare);
    group(testHoliday);
    testNight();
    if (failures) {
        std::fprintf(stderr, "test_stream: %d check(s) failed\n", failures);
        return 1;
    }
    std::printf("test_stream: ok\n");
    return 0;
}

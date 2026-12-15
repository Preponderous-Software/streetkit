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
#include <map>
#include <string>
#include <vector>

#include "tile_stream.h"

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
Tile makeTile(TileKey key, int trees) {
    Tile t;
    t.key = key;
    t.size = kSize;
    t.samples = 4;
    t.cell = kSize / 3;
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

    explicit World(int treesPerTile = 3) {
        manifest.tileSize = kSize;
        for (int i = 0; i < kTiles; ++i) {
            manifest.tiles.push_back({i, 0});
            trees[{i, 0}] = treesPerTile + i;     // every tile has its own number
        }
        manifest.streets.addName(0, "Main Street");
        StreetRoad r;
        r.street = 0;
        r.en = {0, 20, kSize * kTiles, 20};       // north = 20: z = 80 in the start tile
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
            out = makeTile(k, trees[k]);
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

}  // namespace

int main() {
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
    group(testBandsDraw);
    group(testMaxLoads);
    group(testAbandon);
    group(testTrees);
    group(testPendingAndFailed);
    group(testRestart);
    testNight();
    if (failures) {
        std::fprintf(stderr, "test_stream: %d check(s) failed\n", failures);
        return 1;
    }
    std::printf("test_stream: ok\n");
    return 0;
}

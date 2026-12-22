// StreamV2 (stream_v2.h) against a real Strata engine, over a format v2 set served through HttpTileSource: a scripted flight
// from 1 km up to street level. Every frame the tiles drawn must cover the view exactly once (no holes, no overlap) from
// the moment the top tile is in, the meshes held must stay inside Strata's budget, and at street level the finest tile
// must be under the camera and the ground height come from it. Finally a flight back up, which must keep covering too.
//
//   test_stream_v2 <set folder> [flight start height in metres, default 1000]
//
// Needs a headless Strata surface, as test_stream.cpp does (exit 77 where there is none, unless STREETKIT_REQUIRE_GL).
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <set>
#include <string>
#include <vector>

#include "directory_http_transport.h"
#include "http_tile_source.h"
#include "set_loading.h"
#include "eras.h"
#include "stream_v2.h"

using namespace streetkit;

static int failures = 0;
#define CHECK(c)                                                                \
    do {                                                                        \
        if (!(c)) {                                                             \
            std::fprintf(stderr, "%s:%d: CHECK(%s)\n", __FILE__, __LINE__, #c); \
            if (++failures > 50) std::exit(1);                                  \
        }                                                                       \
    } while (0)

namespace {

constexpr int kFramesPerStep = 6;      // frames each step of the flight lasts at least
constexpr int kMaxSettleFrames = 400;  // at the end, frames to wait for the finest tiles
constexpr double kUploadBudgetMs = 2;
constexpr float kReserved = 8;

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

// One frame looking down from (x, y, z): the whole draw path, tiles hidden or shown included.
bool render(StrataEngine* e, float x, float y, float z) {
    const float eye[3] = {x, y, z}, at[3] = {x, 0, z - 1}, up[3] = {0, 0, -1};
    StrataCamera cam{};
    StrataLighting light{};
    light.mode = STRATA_LIGHTING_LEGACY;
    light.legacy_direction[1] = -1;
    light.legacy_ambient = 0.5f;
    StrataFrameDesc fd{};
    fd.clear_flags = STRATA_CLEAR_COLOR | STRATA_CLEAR_DEPTH;
    fd.clear_color[3] = 1;
    return strata_camera_look_at(eye, at, up, 60.0f, 1.0f, 0.1f, 40000.0f, &cam) == STRATA_OK && strata_set_camera(e, &cam) == STRATA_OK &&
           strata_set_lighting(e, &light) == STRATA_OK && strata_begin_frame(e, &fd) == STRATA_OK && strata_end_frame(e) == STRATA_OK;
}

// The level 0 tiles the set has, read from every subtree manifest: the ground that must be covered. Elsewhere the set has no
// tile of any level, since a quadrant with no data has no tile.
std::set<v2::TileId> levelZeroTiles(v2::TileSource& source, const v2::RootManifest& root) {
    std::set<v2::TileId> found;
    std::vector<v2::SubtreeRef> todo{root.top};
    while (!todo.empty()) {
        const v2::SubtreeRef ref = todo.back();
        todo.pop_back();
        std::vector<char> bytes;
        v2::Subtree subtree;
        std::string error;
        v2::Fetch got = v2::Fetch::Pending;
        for (int asks = 0; got == v2::Fetch::Pending && asks < 100; ++asks) got = source.request(v2::Blob::Subtree, ref.hash, bytes, &error);
        CHECK(got == v2::Fetch::Ready && v2::parseSubtree(std::string(bytes.begin(), bytes.end()), subtree, &error));
        for (const v2::TileEntry& t : subtree.tiles)
            if (t.id.level == 0) found.insert(t.id);
        todo.insert(todo.end(), subtree.deeper.begin(), subtree.deeper.end());
    }
    return found;
}

struct Flight {
    StrataEngine* engine;
    StreamV2& stream;
    v2::RootManifest root;
    const std::set<v2::TileId>& ground;   // level 0 tiles of the set
    TileKey origin;
    double startEast, startNorth;
    bool topLoaded = false;
    int frames = 0, holes = 0;
    int peakDrawn = 0;
    size_t worstBytesBeforeFirstFine = 0;

    float xAt(double east) const { return static_cast<float>(east - origin.ix * static_cast<double>(root.tileSize)); }
    float zAt(double north) const { return static_cast<float>((origin.iy + 1) * static_cast<double>(root.tileSize) - north); }

    // Exactly one drawn tile over each of the points around the camera, once the top tile is in.
    void checkCoverage(float x, float z, float height) {
        const double reach = std::min(2.0 * height + 20.0, 400.0);
        for (int i = -1; i <= 1; ++i) {
            for (int j = -1; j <= 1; ++j) {
                const double east = stream.east(x) + i * reach, north = stream.north(z) + j * reach;
                const v2::TileId under{0, static_cast<int>(std::floor(east / root.tileSize)), static_cast<int>(std::floor(north / root.tileSize))};
                if (!ground.count(under)) continue;
                int covering = 0;
                for (const v2::TileId& id : stream.drawn()) {
                    const double s = root.tileSize * std::ldexp(1.0, id.level);
                    covering += std::floor(east / s) == id.ix && std::floor(north / s) == id.iy;
                }
                if (covering != 1) {
                    ++holes;
                    std::fprintf(stderr, "frame %d: %d tiles over (%.0f, %.0f), %zu drawn, camera height %.0f\n", frames, covering, east, north, stream.drawn().size(), height);
                }
                CHECK(covering == 1);
            }
        }
    }

    void frame(float x, float y, float z) {
        CHECK(stream.update(x, y, z, kUploadBudgetMs));
        ++frames;
        topLoaded = topLoaded || stream.resident(root.root);   // before it, a finer tile may be the only one in and cover less
        if (topLoaded) {
            checkCoverage(x, z, y - stream.groundAt(x, z));
            CHECK(!stream.drawn().empty());
        }
        peakDrawn = std::max(peakDrawn, static_cast<int>(stream.drawn().size()));
        CHECK(stream.meshes() <= STRATA_MAX_MESHES - static_cast<int>(kReserved));
        CHECK(static_cast<int>(stream.drawn().size()) <= stream.drawCapacity());
        CHECK(render(engine, x, y, z));
    }

    // Lowers the camera from `from` to `to` metres above the ground at the start, in `steps` steps.
    void descend(float from, float to, int steps) {
        const float x = xAt(startEast), z = zAt(startNorth);
        for (int i = 0; i <= steps; ++i) {
            const float height = from + (to - from) * static_cast<float>(i) / static_cast<float>(steps);
            const float y = stream.groundAt(x, z) + height;
            for (int f = 0; f < kFramesPerStep; ++f) frame(x, y, z);
        }
    }

    void settle(float height) {
        const float x = xAt(startEast), z = zAt(startNorth);
        for (int f = 0; f < kMaxSettleFrames && stream.waiting() > 0; ++f) frame(x, stream.groundAt(x, z) + height, z);
    }
};

// The fixture has no named road, so no lamps: the world with one across the start tile, 20 m north of its south edge, running on across its neighbours.
World withMainStreet(World world, double tile) {
    world.streets.addName(0, "Main Street");
    StreetRoad road;
    road.street = 0;
    const double south = std::floor(world.startNorth / tile) * tile + 20, west = std::floor(world.startEast / tile) * tile;
    road.en = {west - 10 * tile, south, west + 10 * tile, south};   // across the whole fixture
    world.streets.roads.push_back(road);
    return world;
}

// A tile's lamps are those inside its area, at most the cap, and the same places as on the whole map.
void checkLampsByArea() {
    Streets streets;
    streets.addName(0, "Long Road");
    StreetRoad road;
    road.street = 0;
    road.en = {0, 50, 1000, 50};
    streets.roads.push_back(road);
    const std::vector<Lamp> all = placeLamps(streets);
    const LampArea tile{200, 0, 400, 100};
    const std::vector<Lamp> part = placeLamps(streets, tile);
    CHECK(!part.empty() && part.size() < all.size());
    for (const Lamp& l : part) {
        CHECK(tile.holds(l.east, l.north));
        CHECK(std::any_of(all.begin(), all.end(), [&](const Lamp& a) { return a.east == l.east && a.north == l.north; }));
    }
    CHECK(placeLamps(streets, tile, 2).size() == 2);
}

// Holds back one tile (answers Pending) until released.
class HoldingSource : public v2::TileSource {
public:
    explicit HoldingSource(v2::TileSource& inner) : inner_(inner) {}
    std::string held;
    v2::Fetch request(v2::Blob kind, const std::string& hash, std::vector<char>& bytes, std::string* error = nullptr) override {
        if (kind == v2::Blob::Tile && !held.empty() && hash == held) return v2::Fetch::Pending;
        return inner_.request(kind, hash, bytes, error);
    }

private:
    v2::TileSource& inner_;
};

// Fails the first `failures` requests for the held tile, then serves it.
class FlakySource : public v2::TileSource {
public:
    explicit FlakySource(v2::TileSource& inner) : inner_(inner) {}
    std::string flaky;
    int failures = 0;
    v2::Fetch request(v2::Blob kind, const std::string& hash, std::vector<char>& bytes, std::string* error = nullptr) override {
        if (kind == v2::Blob::Tile && hash == flaky && failures > 0) {
            --failures;
            if (error) *error = "flaky";
            return v2::Fetch::Failed;
        }
        return inner_.request(kind, hash, bytes, error);
    }

private:
    v2::TileSource& inner_;
};

// The level 0 tiles of the set with their hashes.
std::vector<v2::TileEntry> levelZeroEntries(v2::TileSource& source, const v2::RootManifest& root) {
    std::vector<v2::TileEntry> found;
    std::vector<v2::SubtreeRef> todo{root.top};
    while (!todo.empty()) {
        const v2::SubtreeRef ref = todo.back();
        todo.pop_back();
        std::vector<char> bytes;
        v2::Subtree subtree;
        std::string error;
        v2::Fetch got = v2::Fetch::Pending;
        for (int asks = 0; got == v2::Fetch::Pending && asks < 100; ++asks) got = source.request(v2::Blob::Subtree, ref.hash, bytes, &error);
        CHECK(got == v2::Fetch::Ready && v2::parseSubtree(std::string(bytes.begin(), bytes.end()), subtree, &error));
        for (const v2::TileEntry& t : subtree.tiles)
            if (t.id.level == 0) found.push_back(t);
        todo.insert(todo.end(), subtree.deeper.begin(), subtree.deeper.end());
    }
    return found;
}

// A tile that fails is asked for again after a wait and arrives; one that keeps failing is given up on after its retries.
void checkFailedTilesAreRetried(StrataEngine* engine, v2::TileSource& source, const v2::RootManifest& root, const World& world) {
    const std::vector<v2::TileEntry> tiles = levelZeroEntries(source, root);
    const v2::TileId nearId{0, static_cast<int>(std::floor(world.startEast / root.tileSize)), static_cast<int>(std::floor(world.startNorth / root.tileSize))};
    std::string nearHash;
    for (const v2::TileEntry& t : tiles)
        if (t.id == nearId) nearHash = t.hash;
    CHECK(!nearHash.empty());
    FlakySource flaky(source);
    flaky.flaky = nearHash;
    LodStreamConfig config;
    config.reservedMeshes = static_cast<int>(kReserved);
    config.retryFrames = 3;
    config.maxTileRetries = 2;
    const float x = static_cast<float>(root.tileSize / 2), z = static_cast<float>(root.tileSize / 2);
    flaky.failures = 2;   // two failures, three tries allowed
    {
        StreamV2 stream(engine, root, TileKey{nearId.ix, nearId.iy}, config, flaky);
        for (int f = 0; f < kMaxSettleFrames && !stream.resident(nearId); ++f) CHECK(stream.update(x, 30.0f, z, kUploadBudgetMs));
        CHECK(stream.resident(nearId));
        CHECK(stream.failedTiles() == 0);
        CHECK(stream.retrying() == 0);
    }
    flaky.failures = 1000;   // never
    StreamV2 stream(engine, root, TileKey{nearId.ix, nearId.iy}, config, flaky);
    for (int f = 0; f < 200; ++f) CHECK(stream.update(x, 30.0f, z, kUploadBudgetMs));
    CHECK(!stream.resident(nearId));
    CHECK(stream.failedTiles() == 1);
    const int left = flaky.failures;
    for (int f = 0; f < 200; ++f) CHECK(stream.update(x, 30.0f, z, kUploadBudgetMs));
    CHECK(flaky.failures == left);   // given up: no more asks
}

// From street level, nearest-first gets the tile under the camera with fewer downloads than coarsest-first, which first
// fetches the ancestors that would have covered it.
void checkNearestFirst(StrataEngine* engine, v2::TileSource& source, const v2::RootManifest& root, const World& world) {
    const TileKey origin{static_cast<int>(std::floor(world.startEast / root.tileSize)), static_cast<int>(std::floor(world.startNorth / root.tileSize))};
    const float x = static_cast<float>(root.tileSize / 2), z = static_cast<float>(root.tileSize / 2);
    auto fetchesUntilUnderfoot = [&](LoadOrder order) {
        LodStreamConfig config;
        config.reservedMeshes = static_cast<int>(kReserved);
        config.maxRequests = 1;
        config.loadOrder = order;
        StreamV2 stream(engine, root, origin, config, source);
        const v2::TileId under{0, origin.ix, origin.iy};
        for (int f = 0; f < 2 * kMaxSettleFrames && !stream.resident(under); ++f) CHECK(stream.update(x, 2.0f, z, kUploadBudgetMs));
        CHECK(stream.resident(under));
        return stream.tilesFetched();
    };
    const int coarse = fetchesUntilUnderfoot(LoadOrder::CoarsestFirst), near = fetchesUntilUnderfoot(LoadOrder::NearestFirst);
    CHECK(near < coarse);
    CHECK(near >= 1);
}

// A larger threshold draws a coarser cut once the coarse tiles are in.
void checkThresholdSetter(StrataEngine* engine, v2::TileSource& source, const v2::RootManifest& root, const World& world) {
    LodStreamConfig config;
    config.reservedMeshes = static_cast<int>(kReserved);
    const TileKey origin{static_cast<int>(std::floor(world.startEast / root.tileSize)), static_cast<int>(std::floor(world.startNorth / root.tileSize))};
    StreamV2 stream(engine, root, origin, config, source);
    const float x = static_cast<float>(root.tileSize / 2), z = static_cast<float>(root.tileSize / 2);
    for (int f = 0; f < kMaxSettleFrames && (stream.drawn().empty() || stream.waiting() > 0); ++f) CHECK(stream.update(x, 60.0f, z, kUploadBudgetMs));
    const size_t fine = stream.drawn().size();
    CHECK(fine > 1);
    stream.setSseThreshold(1e6);
    CHECK(stream.sseThreshold() == 1e6);
    for (int f = 0; f < kMaxSettleFrames && stream.drawn().size() >= fine; ++f) CHECK(stream.update(x, 60.0f, z, kUploadBudgetMs));   // the coarse tiles must come first
    CHECK(stream.drawn().size() < fine);
}

// With one night slot, a far tile takes it while the near tile is held back; when the near tile arrives it takes the slot over.
void checkNearerTileTakesTheNightSlot(StrataEngine* engine, v2::TileSource& source, const v2::RootManifest& root, const World& world) {
    const std::vector<v2::TileEntry> tiles = levelZeroEntries(source, root);
    const v2::TileId nearId{0, static_cast<int>(std::floor(world.startEast / root.tileSize)), static_cast<int>(std::floor(world.startNorth / root.tileSize))};
    const v2::TileEntry* far = nullptr;
    std::string nearHash;
    for (const v2::TileEntry& t : tiles) {
        if (t.id == nearId) nearHash = t.hash;
        else if (t.id.iy == nearId.iy) far = &t;   // the road runs along this row
    }
    CHECK(far != nullptr && !nearHash.empty());
    if (!far || nearHash.empty()) return;

    HoldingSource holding(source);
    holding.held = nearHash;
    LodStreamConfig config;
    config.reservedMeshes = static_cast<int>(kReserved);
    config.nightTiles = 1;
    const TileKey origin{nearId.ix, nearId.iy};
    StreamV2 stream(engine, root, origin, config, holding);
    stream.setWorld(withMainStreet(world, root.tileSize));
    // The middle of the near tile: the fixture's start is the corner where four tiles meet, equally near to all.
    const float x = static_cast<float>(root.tileSize / 2), z = static_cast<float>(root.tileSize / 2);
    for (int f = 0; f < kMaxSettleFrames && !stream.hasNight(far->id); ++f) CHECK(stream.update(x, 30.0f, z, kUploadBudgetMs));
    CHECK(stream.hasNight(far->id));
    CHECK(!stream.resident(nearId));
    holding.held.clear();
    for (int f = 0; f < kMaxSettleFrames && !stream.hasNight(nearId); ++f) CHECK(stream.update(x, 30.0f, z, kUploadBudgetMs));
    CHECK(stream.hasNight(nearId));
    CHECK(!stream.hasNight(far->id));
    CHECK(stream.nightMeshes() <= kBudgetNightMeshes);
}

// The nearest level 0 tiles have night meshes, within the reservation of mesh_budget.h, which come and go with the dark and
// never push the stream past Strata's limit.
void checkNight(StreamV2& stream, Flight& flight, float x, float z) {
    const v2::TileId under{0, static_cast<int>(std::floor(stream.east(x) / flight.root.tileSize)), static_cast<int>(std::floor(stream.north(z) / flight.root.tileSize))};
    CHECK(stream.nightMeshes() > 0);
    CHECK(!stream.lamps().empty());                       // the lamps NightView puts posts and lights on
    CHECK(stream.nightMeshes() <= kBudgetNightMeshes);   // one slot
    CHECK(stream.hasNight(under));                        // and the nearest tile has it, however the tiles arrived
    const int day = stream.meshes();
    CHECK(stream.setNightLevel(1.0f));
    for (int f = 0; f < 3; ++f) flight.frame(x, stream.groundAt(x, z) + 2.0f, z);
    CHECK(stream.meshes() == day);
    CHECK(stream.setNightLevel(0.5f) && stream.setNightLevel(0.0f));
    for (int f = 0; f < 3; ++f) flight.frame(x, stream.groundAt(x, z) + 2.0f, z);
    CHECK(stream.meshes() == day);
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) {
        std::fprintf(stderr, "usage: test_stream_v2 <format v2 folder> [start height]\n");
        return 2;
    }
    const float startHeight = argc > 2 ? static_cast<float>(std::atof(argv[2])) : 1000.0f;
    Engine host;
    if (!host.e) {
        std::fprintf(stderr, "test_stream_v2: no headless Strata surface here (%s)\n", strata_last_error());
        const char* require = std::getenv("STREETKIT_REQUIRE_GL");
        if (require && *require) return 1;
        std::fprintf(stderr, "test_stream_v2: skipped\n");
        return 77;
    }

    checkLampsByArea();
    DirectoryHttpTransport transport(argv[1], "http://tiles.test/set", 2);
    v2::HttpTileSource source(transport, "http://tiles.test/set");
    v2::RootManifest root;
    World world;
    std::string error;
    int asks = 0;
    while (v2::fetchRootManifest(source, root, &error) == v2::Fetch::Pending && ++asks < 100) {}
    CHECK(root.levels > 0);
    while (v2::fetchWorld(source, root, world, &error) == v2::Fetch::Pending && ++asks < 100) {}
    CHECK(world.startEast > 0 && world.startNorth > 0);
    if (failures) return 1;

    const TileKey origin{static_cast<int>(std::floor(world.startEast / root.tileSize)), static_cast<int>(std::floor(world.startNorth / root.tileSize))};
    LodStreamConfig config;
    config.reservedMeshes = static_cast<int>(kReserved);
    config.nightTiles = 1;   // the fixture has four level 0 tiles: one slot, so the nearest must win it
    StreamV2 stream(host.e, root, origin, config, source);
    const float lookDown[3] = {0, -1, 0}, screenUp[3] = {0, 0, -1};   // as render() looks
    stream.setLook(lookDown, screenUp);
    stream.setWorld(withMainStreet(world, root.tileSize));
    checkNearerTileTakesTheNightSlot(host.e, source, root, world);
    checkFailedTilesAreRetried(host.e, source, root, world);
    checkThresholdSetter(host.e, source, root, world);
    checkNearestFirst(host.e, source, root, world);
    const std::set<v2::TileId> ground = levelZeroTiles(source, root);
    CHECK(!ground.empty());
    Flight flight{host.e, stream, root, ground, origin, world.startEast, world.startNorth};

    flight.descend(startHeight, 2.0f, 40);
    flight.settle(2.0f);
    const float x = flight.xAt(world.startEast), z = flight.zAt(world.startNorth);
    CHECK(stream.levelAt(x, z) == 0);                       // the finest tile is under the walker
    CHECK(stream.groundAt(x, z) > -1000 && stream.groundAt(x, z) < 10000);
    CHECK(std::any_of(stream.drawn().begin(), stream.drawn().end(), [](const v2::TileId& id) { return id.level == 0; }));
    CHECK(stream.waiting() == 0);
    checkNight(stream, flight, x, z);
    const size_t downBytes = stream.bytesFetched();
    const int downMeshes = stream.peakMeshes();

    flight.descend(2.0f, startHeight, 40);   // and back up: the coarse tiles come again
    flight.settle(startHeight);
    CHECK(stream.waiting() == 0);
    CHECK(stream.drawn().size() < 40);

    // A set with eras: switching to each in turn shows that era's tiles at the same place, from the top tile down.
    std::vector<std::string> eras;
    if (v2::fetchEras(source, eras) == v2::Fetch::Ready) {
        std::vector<v2::RootManifest> roots(eras.size());
        for (size_t i = 0; i < eras.size(); ++i) {
            for (int tries = 0; v2::fetchEraRoot(source, eras[i], roots[i], &error) == v2::Fetch::Pending && tries < 100; ++tries) {}
            CHECK(roots[i].levels == root.levels);
        }
        for (size_t i = 0; i < eras.size(); ++i) {
            stream.switchEra(roots[i]);
            CHECK(stream.tileCount() == 0 && stream.meshes() == 0);   // nothing of the other era stays
            flight.root = roots[i];
            flight.topLoaded = false;
            flight.settle(2.0f);
            CHECK(stream.waiting() == 0 && stream.resident(roots[i].root));
            CHECK(stream.levelAt(x, z) == 0);
        }
    }

    std::printf("stream_v2: %d frames, %zu bytes fetched on the way down (%zu in all), peak %d meshes, up to %d tiles drawn, %d subtree manifests, "
                "%d requests served\n", flight.frames, downBytes, stream.bytesFetched(), downMeshes, flight.peakDrawn, stream.subtreesLoaded(),
                transport.served());
    if (failures) {
        std::fprintf(stderr, "test_stream_v2: %d check(s) failed\n", failures);
        return 1;
    }
    std::puts("stream_v2 ok");
    return 0;
}

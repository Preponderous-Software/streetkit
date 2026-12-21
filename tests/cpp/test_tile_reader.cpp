// The worker-thread tile reader (app/tile_reader.h): Pending until the file is read, then handed over once. A blocking
// ask reads on the spot, and a tile that cannot be read says why instead of staying Pending forever. Needs no GL, only
// Strata's headers (the reader shares TileFetch with the stream) and the fixture tiles tests/make_fixture.py builds.
#include <chrono>
#include <cstdio>
#include <string>
#include <thread>

#include "streetkit/app/tile_reader.h"

using namespace streetkit;
using streetkit::app::TileReader;

static int failures = 0;
#define CHECK(c)                                                                \
    do {                                                                        \
        if (!(c)) {                                                             \
            std::fprintf(stderr, "%s:%d: CHECK(%s)\n", __FILE__, __LINE__, #c); \
            ++failures;                                                         \
        }                                                                       \
    } while (0)

static TileFetch waitFor(TileReader& r, TileKey k, Tile& t, std::string* why) {
    TileFetch got = TileFetch::Pending;
    for (int i = 0; i < 2000 && got == TileFetch::Pending; ++i) {
        got = r.fetch(k, t, why, false);
        if (got == TileFetch::Pending) std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    return got;
}

static void testUnreadable() {
    Manifest none;
    none.dir = "no-such-dir";
    TileReader r(none);
    Tile t;
    std::string why;
    CHECK(r.fetch({1, 2}, t, &why, true) == TileFetch::Failed && !why.empty());
    why.clear();
    CHECK(waitFor(r, {1, 2}, t, &why) == TileFetch::Failed && !why.empty());
    CHECK(r.held() == 0 && r.queued() == 0);  // the answer was handed over once
}

static void testReadsInTheBackground(const std::string& tilesDir) {
    Manifest m;
    std::string err;
    if (!loadManifest(tilesDir, m, &err)) {
        std::fprintf(stderr, "test_tile_reader: %s\n", err.c_str());
        ++failures;
        return;
    }
    TileReader r(m);
    const TileKey k = m.tiles[0];
    Tile blocking, later;
    CHECK(r.fetch(k, blocking, &err, true) == TileFetch::Ready);
    CHECK(r.fetch(k, later, &err, false) == TileFetch::Pending);  // asked, not here yet
    CHECK(waitFor(r, k, later, &err) == TileFetch::Ready);
    CHECK(later.key == k && later.heights == blocking.heights && later.meshes.size() == blocking.meshes.size());
    CHECK(r.held() == 0);
}

int main(int argc, char** argv) {
    testUnreadable();
    testReadsInTheBackground(argc > 1 ? argv[1] : "build/fixture");
    if (failures) std::fprintf(stderr, "test_tile_reader: %d failure(s)\n", failures);
    else std::puts("test_tile_reader: ok");
    return failures ? 1 : 0;
}

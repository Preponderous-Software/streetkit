// Eras (eras.h): the era list and changes of a set built by tests/make_eras_fixture.py, one root manifest an era over one store,
// the tiles two eras share, and the columns that mark the changes. No GPU.
//   test_eras <eras format v2 folder>
#include <cstdio>
#include <set>
#include <string>
#include <vector>

#include "directory_tile_source.h"
#include "eras.h"
#include "streetkit/app/change_highlight.h"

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

// Every tile hash the era's pyramid names, from its subtree manifests.
std::set<std::string> tileHashes(v2::TileSource& source, const v2::RootManifest& root) {
    std::set<std::string> found;
    std::vector<v2::SubtreeRef> todo{root.top};
    while (!todo.empty()) {
        const v2::SubtreeRef ref = todo.back();
        todo.pop_back();
        std::vector<char> bytes;
        v2::Subtree subtree;
        std::string error;
        CHECK(source.request(v2::Blob::Subtree, ref.hash, bytes, &error) == v2::Fetch::Ready);
        CHECK(v2::parseSubtree(std::string(bytes.begin(), bytes.end()), subtree, &error));
        for (const v2::TileEntry& t : subtree.tiles) found.insert(t.hash);
        todo.insert(todo.end(), subtree.deeper.begin(), subtree.deeper.end());
    }
    return found;
}

void testParsing() {
    std::vector<std::string> names;
    std::string error;
    CHECK(v2::parseEras("streetkit-eras 1\nera 2013 manifest2-2013.txt\nera 2020 manifest2-2020.txt\n", names, &error));
    CHECK((names == std::vector<std::string>{"2013", "2020"}));
    CHECK(!v2::parseEras("streetkit-eras 1\nera ../x f\n", names, &error));   // a name goes into a path
    CHECK(!v2::parseEras("streetkit-manifest 2\n", names, &error));

    CHECK(v2::parseEras("streetkit-eras 1\r\nera 2013 f\r\n", names, &error) && names.size() == 1);

    std::vector<v2::Change> changes;
    CHECK(v2::parseChanges("streetkit-changes 1\nchange new w4 2013 2020 - 15.0 4 10 20 30 20 30 40 10 40\nchange gone w5 2013 2020 8.5 - 3 0 0 5 0 5 5\n", changes, &error));
    CHECK(changes.size() == 2 && changes[0].kind == "new" && changes[0].roofBefore < 0 && changes[0].roofAfter == 15.0 && changes[0].ring.size() == 8);
    CHECK(changes[1].kind == "gone" && changes[1].roofBefore == 8.5 && changes[1].roofAfter < 0);
    CHECK(!v2::parseChanges("streetkit-changes 1\nchange new w4 2013 2020 - 15 4 1 2 3\n", changes, &error));   // the ring is short
}

void testSet(const char* folder) {
    v2::DirectoryTileSource source(folder);
    std::vector<std::string> names;
    CHECK(v2::fetchEras(source, names) == v2::Fetch::Ready && names.size() == 2);
    if (names.size() != 2) return;   // the rest reads the first and last
    v2::RootManifest older, newer, standard;
    CHECK(v2::fetchEraRoot(source, names.front(), older) == v2::Fetch::Ready);
    CHECK(v2::fetchEraRoot(source, names.back(), newer) == v2::Fetch::Ready);
    CHECK(v2::fetchRootManifest(source, standard) == v2::Fetch::Ready);
    CHECK(older.rootHash != newer.rootHash);       // the eras differ
    CHECK(standard.rootHash == newer.rootHash);    // and a client without eras sees the newest
    CHECK(older.datum == newer.datum && older.tileSize == newer.tileSize && older.levels == newer.levels);   // on one grid
    CHECK(older.world == newer.world);

    const std::set<std::string> then = tileHashes(source, older), now = tileHashes(source, newer);
    size_t shared = 0;
    for (const std::string& h : then) shared += now.count(h);
    CHECK(shared > 0 && shared < then.size());     // some tiles are one file in both eras, and not all of them

    std::vector<char> bytes;
    std::string error;
    CHECK(source.request(v2::Blob::Era, "../manifest2", bytes, &error) == v2::Fetch::Failed);   // not a name that goes into a path
    CHECK(source.request(v2::Blob::Era, "1999", bytes, &error) == v2::Fetch::Failed);          // no such era

    std::vector<v2::Change> changes;
    CHECK(v2::fetchChanges(source, changes) == v2::Fetch::Ready && changes.size() == 1);
    CHECK(changes[0].kind == "new" && changes[0].before == names.front() && changes[0].after == names.back());
    const auto flat = [](float, float) { return 100.0f; };
    const auto items = app::highlightChanges(changes, names.front(), names.back(), 1000.0, 2050.0, flat);
    CHECK(items.size() == 1);
    CHECK(app::highlightChanges(changes, names.back(), names.front(), 1000.0, 2050.0, flat).empty());   // no change that way
    if (items.size() == 1) {
        CHECK(items[0].color[1] > items[0].color[0]);                                  // new is green
        CHECK(items[0].scale[0] >= 20 && items[0].position[1] > 100);                   // as wide as the 20 m block, above ground
        CHECK(items[0].position[0] == 20.0f && items[0].position[2] == 2050.0f - 2030.0f);   // its centre, in world x, z
    }
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) {
        std::fprintf(stderr, "usage: test_eras <eras format v2 folder>\n");
        return 2;
    }
    testParsing();
    testSet(argv[1]);
    if (failures) {
        std::fprintf(stderr, "test_eras: %d check(s) failed\n", failures);
        return 1;
    }
    std::puts("eras ok");
    return 0;
}

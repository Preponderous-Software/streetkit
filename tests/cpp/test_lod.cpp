// Tile format v2 on a synthetic quadtree of 4 levels (85 tiles, 4 km a side at the top): manifests, selection, and
// the two tile sources. No GPU and no real tile files.
#include <cmath>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <string>
#include <vector>

#include "directory_tile_source.h"
#include "lod.h"
#include "manifest_v2.h"
#include "memory_tile_source.h"

using namespace streetkit::v2;

static int failures = 0;
#define CHECK(c)                                                                \
    do {                                                                        \
        if (!(c)) {                                                             \
            std::fprintf(stderr, "%s:%d: CHECK(%s)\n", __FILE__, __LINE__, #c); \
            ++failures;                                                         \
        }                                                                       \
    } while (0)

namespace {

constexpr double kTile = 500;
constexpr int kLevels = 4, kSubtreeLevels = 2;
constexpr double kPi = 3.14159265358979323846;

std::string hashOf(char kind, const TileId& id) {
    char buf[40];
    std::snprintf(buf, sizeof buf, "%c%07x%08x%08x%08x", kind, static_cast<unsigned>(id.level), static_cast<unsigned>(id.ix),
                  static_cast<unsigned>(id.iy), 0xabcdu);
    return buf;
}

TileEntry entryOf(const TileId& id) {
    TileEntry t;
    t.id = id;
    t.hash = hashOf('a', id);
    t.bytes = 1000;
    t.geometricError = id.level == 0 ? 0.f : 5.f * static_cast<float>(1 << (id.level - 1));   // 0, 5, 10, 20
    t.minHeight = 0;
    t.maxHeight = 20;
    t.children = id.level == 0 ? 0 : 15;
    return t;
}

// The subtree rooted at `root` over `kSubtreeLevels` levels, and the manifests of those hanging below it.
Subtree subtreeAt(const TileId& root) {
    Subtree s;
    s.root = root;
    s.tiles.push_back(entryOf(root));
    for (int q = 0; q < 4; ++q) {
        const TileId child = root.child(q);
        s.tiles.push_back(entryOf(child));
        if (child.level == 0) continue;
        for (int r = 0; r < 4; ++r) s.deeper.push_back({child.child(r), hashOf('b', child.child(r))});
    }
    return s;
}

struct World {
    RootManifest root;
    std::map<TileId, Subtree> subtrees;
    std::set<TileId> allTiles;

    World() {
        root.name = "synthetic";
        root.epsg = 32613;
        root.tileSize = kTile;
        root.levels = kLevels;
        root.subtreeLevels = kSubtreeLevels;
        root.root = {kLevels - 1, 0, 0};
        root.rootHash = hashOf('a', root.root);
        root.top = {root.root, hashOf('b', root.root)};
        addSubtree(root.root);
    }

    void addSubtree(const TileId& at) {
        const Subtree s = subtreeAt(at);
        subtrees[at] = s;
        for (const TileEntry& t : s.tiles) allTiles.insert(t.id);
        for (const SubtreeRef& r : s.deeper) {
            if (r.root.level == 0) {
                allTiles.insert(r.root);
            } else {
                addSubtree(r.root);
            }
        }
    }
};

// Every subtree through the text round trip, as a client would have fetched them.
TileTree fullTree(const World& w) {
    TileTree tree(w.root);
    std::vector<TileId> pending{w.root.root};
    while (!pending.empty()) {
        const TileId at = pending.back();
        pending.pop_back();
        Subtree parsed;
        const bool ok = parseSubtree(writeSubtree(w.subtrees.at(at)), parsed);
        CHECK(ok);
        CHECK(tree.addSubtree(parsed));
        for (const SubtreeRef& r : parsed.deeper)
            if (w.subtrees.count(r.root)) pending.push_back(r.root);
    }
    return tree;
}

LodView viewAt(double east, double north, double height) {
    LodView v;
    v.east = east, v.north = north, v.height = height;
    v.verticalFov = kPi / 3;
    v.viewportHeightPx = 1080;
    v.sseThresholdPx = 16;
    return v;
}

LodView lookingAt(double east, double north, double height, double forwardEast, double forwardNorth, double forwardUp) {
    LodView v = viewAt(east, north, height);
    LodLook look;
    look.forward[0] = forwardEast, look.forward[1] = forwardNorth, look.forward[2] = forwardUp;
    v.look = look;
    return v;
}

double areaOf(const std::vector<TileId>& tiles) {
    double area = 0;
    for (const TileId& t : tiles) {
        const double size = kTile * std::ldexp(1.0, t.level);
        area += size * size;
    }
    return area;
}

int finestLevel(const std::vector<TileId>& tiles) {
    int finest = 99;
    for (const TileId& t : tiles) finest = std::min(finest, t.level);
    return finest;
}

// The level of the drawn tile that covers a point of the grid, or -1.
int levelAt(const std::vector<TileId>& tiles, double east, double north) {
    for (const TileId& t : tiles) {
        const double size = kTile * std::ldexp(1.0, t.level);
        if (east >= t.ix * size && east < (t.ix + 1) * size && north >= t.iy * size && north < (t.iy + 1) * size) return t.level;
    }
    return -1;
}

bool has(const std::vector<TileId>& tiles, const TileId& id) { return std::find(tiles.begin(), tiles.end(), id) != tiles.end(); }

constexpr double kWholeArea = 4000.0 * 4000.0;

void testFrustumExcludesBoxesOutsideTheSides() {
    LodLook look;   // looking north, 60 degrees tall, 16:9
    const detail::Frustum frustum(look, kPi / 3);
    const detail::Vec3 eye{0, 0, 0};
    CHECK(!frustum.excludes(eye, {-5, 100, -5}, {5, 110, 5}));          // dead ahead
    CHECK(frustum.excludes(eye, {-5, -110, -5}, {5, -100, 5}));         // behind
    CHECK(frustum.excludes(eye, {200, 10, -5}, {210, 20, 5}));          // far to the east, barely ahead
    CHECK(!frustum.excludes(eye, {-1000, -1000, -1000}, {1000, 1000, 1000}));   // the camera is inside
    CHECK(frustum.excludes(eye, {-5, 100, 500}, {5, 110, 510}));        // far above the view
    CHECK(!frustum.excludes(eye, {80, 100, -5}, {90, 110, 5}));         // 40 degrees right, inside the 51 degree half width
    CHECK(frustum.excludes(eye, {130, 100, -5}, {140, 110, 5}));        // 53 degrees right
}

void testLookingAwayDoesNotRefineBehind() {
    const World w;
    const TileTree tree = fullTree(w);
    const LodPlan north = planLod(tree, lookingAt(2100, 2100, 2, 0, 1, 0), w.allTiles);
    const LodPlan unculled = planLod(tree, viewAt(2100, 2100, 2), w.allTiles);
    CHECK(levelAt(north.draw, 2150, 2300) == levelAt(unculled.draw, 2150, 2300));   // ahead keeps its detail
    CHECK(levelAt(north.draw, 1900, 1800) > levelAt(unculled.draw, 1900, 1800));       // behind is coarser
    CHECK(north.cut.size() < unculled.cut.size());
    CHECK(areaOf(north.draw) == kWholeArea);                                          // and still nothing is bare
}

void testTurningKeepsTheViewCovered() {
    const World w;
    const TileTree tree = fullTree(w);
    const LodPlan north = planLod(tree, lookingAt(2100, 2100, 2, 0, 1, 0), w.allTiles);
    const std::set<TileId> loaded(north.draw.begin(), north.draw.end());
    const LodPlan south = planLod(tree, lookingAt(2100, 2100, 2, 0, -1, 0), loaded);
    CHECK(areaOf(south.draw) == kWholeArea);                      // the tiles already in stay until the new ones arrive
    CHECK(!south.load.empty());
    for (const TileRequest& r : south.load) CHECK(!loaded.count(r.id));
}

void testLookingStraightDownIsSeenAllAround() {
    const World w;
    const TileTree tree = fullTree(w);
    LodView down = lookingAt(2100, 2100, 300, 0, 0, -1);
    down.look->up[1] = 1;
    const LodPlan plan = planLod(tree, down, w.allTiles);
    CHECK(areaOf(plan.draw) == kWholeArea);
    CHECK(levelAt(plan.draw, 2110, 2110) == 0);
}

void testManifestRoundTrip() {
    const World w;
    RootManifest back;
    std::string error;
    CHECK(parseRootManifest(writeRootManifest(w.root), back, &error));
    CHECK(back.name == "synthetic" && back.epsg == 32613 && back.tileSize == kTile && back.levels == kLevels);
    CHECK(back.root == w.root.root && back.rootHash == w.root.rootHash && back.top.hash == w.root.top.hash);
    CHECK(back.compression == "none");
    RootManifest zstd = w.root;
    zstd.compression = "zstd";
    CHECK(parseRootManifest(writeRootManifest(zstd), back, &error) && back.compression == "zstd");

    TileEntry t = entryOf({2, 1, 0});
    t.geometricError = 12.34567f, t.minHeight = -3.5f, t.maxHeight = 1601.25f, t.bytes = 4000000000u, t.children = 9;
    Subtree s;
    s.root = t.id;
    s.tiles = {t, entryOf(t.id.child(0)), entryOf(t.id.child(3))};
    s.deeper.clear();
    s.tiles[1].children = s.tiles[2].children = 0;
    Subtree parsed;
    CHECK(parseSubtree(writeSubtree(s), parsed, &error));
    CHECK(parsed.tiles.size() == 3 && parsed.tiles[0].geometricError == 12.34567f && parsed.tiles[0].minHeight == -3.5f);
    CHECK(parsed.tiles[0].maxHeight == 1601.25f && parsed.tiles[0].bytes == 4000000000u && parsed.tiles[0].children == 9);
    CHECK(writeSubtree(parsed) == writeSubtree(s));
}

void replaceOnce(std::string& text, const std::string& from, const std::string& to) {
    const size_t at = text.find(from);
    CHECK(at != std::string::npos);
    if (at != std::string::npos) text.replace(at, from.size(), to);
}

bool rootRejects(const std::string& from, const std::string& to) {
    std::string text = writeRootManifest(World().root);
    replaceOnce(text, from, to);
    RootManifest m;
    std::string error;
    return !parseRootManifest(text, m, &error) && !error.empty();
}

bool subtreeRejects(const std::string& from, const std::string& to) {
    std::string text = writeSubtree(subtreeAt({1, 0, 0}));
    replaceOnce(text, from, to);
    Subtree s;
    std::string error;
    return !parseSubtree(text, s, &error) && !error.empty();
}

void testMalformedRootManifest() {
    RootManifest m;
    CHECK(!parseRootManifest("", m));
    CHECK(!parseRootManifest("streetkit-manifest 1\n", m));
    CHECK(rootRejects("streetkit-manifest 2", "streetkit-manifest 3"));
    CHECK(rootRejects("epsg 32613", "epsg abc"));
    CHECK(rootRejects("compression none", "compression lz4"));
    CHECK(rootRejects("epsg 32613\n", ""));                     // missing line
    CHECK(rootRejects("levels 4", "levels 4\nlevels 4"));       // repeated
    CHECK(rootRejects("tile_size 500", "tile_size -1"));
    CHECK(rootRejects("datum 0", "datum nan"));
    CHECK(rootRejects("levels 4", "levels 5"));                 // root is not at the top level
    CHECK(rootRejects("subtree 3 0 0", "subtree 3 0 1"));       // not rooted at the root
    CHECK(rootRejects("root 3 0 0 a", "root 3 0 0 zz"));        // short or non-hex hash
    CHECK(rootRejects("name synthetic", "colour red"));         // unknown line
    CHECK(rootRejects("subtree_levels 2", "subtree_levels 0"));
}

void testMalformedSubtree() {
    Subtree s;
    CHECK(!parseSubtree("streetkit-subtree 2\n", s));
    CHECK(subtreeRejects("streetkit-subtree 2", "streetkit-subtree 1"));
    CHECK(subtreeRejects("root 1 0 0", "root 1 0"));
    CHECK(subtreeRejects(" 1000 5 0 20 15", " 1000 5 20 0 15"));        // min above max
    CHECK(subtreeRejects(" 1000 5 0 20 15", " -1 5 0 20 15"));          // negative size
    CHECK(subtreeRejects(" 1000 5 0 20 15", " 1000 -5 0 20 15"));       // negative error
    CHECK(subtreeRejects(" 1000 5 0 20 15", " 1000 5 0 20 16"));        // five children
    CHECK(subtreeRejects(" 1000 0 0 20 0", " 1000 0 0 20 3"));          // level 0 with children
    CHECK(subtreeRejects(" 1000 5 0 20 15", " 1000 5 0 20 x"));
    CHECK(subtreeRejects("tile 0 1 0", "tile 0 0 0"));                  // repeated tile
    CHECK(subtreeRejects("tile 0 1 1", "tile 0 5 5"));                  // outside the root, and not a child
    CHECK(subtreeRejects("\ntile 0 1 1 ", "\nzone 0 1 1 "));            // unknown line
}

void testChildMissingFromSubtreeIsRejected() {
    Subtree s = subtreeAt({1, 0, 0});
    s.tiles.pop_back();   // the root announces four children and lists three
    Subtree parsed;
    std::string error;
    CHECK(!parseSubtree(writeSubtree(s), parsed, &error));
}

void testRootSubtreeIsFetchedFirst() {
    const World w;
    const TileTree tree(w.root);
    const LodPlan plan = planLod(tree, viewAt(10, 10, 2), {});
    CHECK(plan.draw.empty() && plan.load.empty());
    CHECK(plan.fetchSubtrees.size() == 1 && plan.fetchSubtrees[0].ref.root == w.root.root);
    CHECK(plan.fetchSubtrees[0].ref.hash == w.root.top.hash);
}

void testCameraInCornerRefinesThereOnly() {
    const World w;
    const TileTree tree = fullTree(w);
    const LodPlan plan = planLod(tree, viewAt(10, 10, 2), w.allTiles);
    CHECK(has(plan.draw, {0, 0, 0}));
    CHECK(finestLevel(plan.draw) == 0);
    CHECK(areaOf(plan.draw) == kWholeArea);
    CHECK(plan.load.empty() && plan.fetchSubtrees.empty());
    for (const TileId& t : plan.draw)
        if (t.ix * std::ldexp(kTile, t.level) > 2500 && t.iy * std::ldexp(kTile, t.level) > 2500) CHECK(t.level >= 2);
    CHECK(has(plan.draw, {2, 1, 1}));   // the far corner stays one coarse tile
}

void testFlyingUpCoarsens() {
    const World w;
    const TileTree tree = fullTree(w);
    const LodPlan ground = planLod(tree, viewAt(10, 10, 2), w.allTiles);
    const LodPlan low = planLod(tree, viewAt(10, 10, 400), w.allTiles);
    const LodPlan high = planLod(tree, viewAt(10, 10, 6000), w.allTiles);
    CHECK(finestLevel(ground.draw) == 0);
    CHECK(finestLevel(low.draw) > 0 && finestLevel(low.draw) < 3);
    CHECK(high.draw.size() == 1 && high.draw[0] == w.root.root);
    CHECK(areaOf(low.draw) == kWholeArea && areaOf(high.draw) == kWholeArea);
    CHECK(ground.draw.size() > low.draw.size() && low.draw.size() > high.draw.size());
}

void testMissingChildKeepsParent() {
    const World w;
    const TileTree tree = fullTree(w);
    std::set<TileId> ready = w.allTiles;
    ready.erase({0, 1, 0});   // one of the four level 0 tiles under (1, 0, 0) is still downloading
    const LodPlan plan = planLod(tree, viewAt(10, 10, 2), ready);
    CHECK(has(plan.draw, {1, 0, 0}));
    CHECK(!has(plan.draw, {0, 0, 0}) && !has(plan.draw, {0, 1, 0}) && !has(plan.draw, {0, 0, 1}));
    CHECK(areaOf(plan.draw) == kWholeArea);
    CHECK(!plan.load.empty() && plan.load[0].id == TileId({0, 1, 0}));
    CHECK(plan.load[0].hash == hashOf('a', {0, 1, 0}));
}

void testHolesAppearOnlyWhereNothingCoarserIsReady() {
    const World w;
    const TileTree tree = fullTree(w);
    const LodPlan plan = planLod(tree, viewAt(10, 10, 2), {});
    CHECK(plan.draw.empty());
    CHECK(!plan.load.empty());
    std::set<TileId> onlyRoot{w.root.root};
    const LodPlan coarse = planLod(tree, viewAt(10, 10, 2), onlyRoot);
    CHECK(coarse.draw.size() == 1 && coarse.draw[0] == w.root.root);
}

// Flying up asks for the coarse tile, and the fine ones stay on screen until it is in, however deep they are.
void testFlyingUpKeepsTheFineTilesUntilTheCoarseOneIsIn() {
    const World w;
    const TileTree tree = fullTree(w);
    std::set<TileId> ready = w.allTiles;
    ready.erase(w.root.root);
    const LodPlan children = planLod(tree, viewAt(10, 10, 6000), ready);
    CHECK(areaOf(children.draw) == kWholeArea && finestLevel(children.draw) == w.root.root.level - 1);
    CHECK(children.load.size() == 1 && children.load[0].id == w.root.root);
    for (const TileId& id : w.allTiles)
        if (id.level == w.root.root.level - 1) ready.erase(id);
    const LodPlan grandchildren = planLod(tree, viewAt(10, 10, 6000), ready);
    CHECK(areaOf(grandchildren.draw) == kWholeArea && finestLevel(grandchildren.draw) == w.root.root.level - 2);
    CHECK(planLod(tree, viewAt(10, 10, 6000), {}).draw.empty());   // nothing ready: nothing to keep
    for (const TileId& id : w.allTiles)
        if (id.level > 0) ready.erase(id);
    ready.erase({0, 1, 0});                                       // a hole under one tile: its three siblings are not drawn from below either
    const LodPlan partial = planLod(tree, viewAt(10, 10, 6000), ready);
    CHECK(areaOf(partial.draw) < kWholeArea && !has(partial.draw, {0, 0, 0}) && !has(partial.draw, {0, 0, 1}));
}

void testUnfetchedSubtreeKeepsParentAndAsksForIt() {
    const World w;
    TileTree tree(w.root);
    CHECK(tree.addSubtree(w.subtrees.at(w.root.root)));
    const LodPlan plan = planLod(tree, viewAt(10, 10, 2), w.allTiles);
    CHECK(finestLevel(plan.draw) == 2);
    CHECK(areaOf(plan.draw) == kWholeArea);
    CHECK(!plan.fetchSubtrees.empty());
    CHECK(plan.fetchSubtrees[0].ref.root.level == 1 && plan.fetchSubtrees[0].ref.root.ix == 0 && plan.fetchSubtrees[0].ref.root.iy == 0);
    for (size_t i = 1; i < plan.fetchSubtrees.size(); ++i) CHECK(plan.fetchSubtrees[i - 1].priority >= plan.fetchSubtrees[i].priority);
    CHECK(plan.fetchSubtrees[0].ref.hash == hashOf('b', plan.fetchSubtrees[0].ref.root));
}

void testChildWithNoSubtreeKeepsParent() {
    World w;
    Subtree top = w.subtrees.at(w.root.root);
    top.deeper.erase(top.deeper.begin());   // the manifest names no subtree for one child that its parent announces
    TileTree tree(w.root);
    CHECK(tree.addSubtree(top));
    const LodPlan plan = planLod(tree, viewAt(10, 10, 2), w.allTiles);
    CHECK(has(plan.draw, {2, 0, 0}) && areaOf(plan.draw) == kWholeArea);
}

void testBudgetCoarsensFarthestFirst() {
    const World w;
    const TileTree tree = fullTree(w);
    LodView view = viewAt(10, 10, 2);
    const LodPlan open = planLod(tree, view, w.allTiles);
    view.budget.meshLimit = 16 + 5 * 8;   // night meshes + 8 tiles of one band, three meshes and a skirt
    CHECK(drawCapacity(view) == 8);
    CHECK(open.draw.size() > 8);
    const LodPlan tight = planLod(tree, view, w.allTiles);
    CHECK(tight.draw.size() <= 8);
    CHECK(areaOf(tight.draw) == kWholeArea);
    CHECK(levelAt(tight.draw, 10, 10) < levelAt(tight.draw, 3900, 3900));   // the nearest ground keeps more detail
    CHECK(levelAt(tight.draw, 10, 10) <= 1);
    CHECK(levelAt(tight.draw, 3900, 3900) == 2);
    CHECK(has(tight.draw, {2, 1, 1}));      // the far corner was coarse already
    view.maxTiles = 4;
    CHECK(drawCapacity(view) == 4);
    const LodPlan least = planLod(tree, view, w.allTiles);
    CHECK(least.draw.size() <= 4 && areaOf(least.draw) == kWholeArea);
    view.maxTiles = 1;
    const LodPlan one = planLod(tree, view, w.allTiles);
    CHECK(one.draw.size() == 1 && one.draw[0] == w.root.root);
}

void testLoadsAreRankedNearestFirst() {
    const World w;
    const TileTree tree = fullTree(w);
    const LodPlan plan = planLod(tree, viewAt(10, 10, 2), {});
    CHECK(plan.load.size() > 4);
    for (size_t i = 1; i < plan.load.size(); ++i) CHECK(plan.load[i - 1].priority >= plan.load[i].priority);
    CHECK(plan.load[0].id.ix == 0 && plan.load[0].id.iy == 0);   // coarse tiles over the camera first, so there are no holes
    CHECK(plan.load.back().priority <= plan.load[0].priority);
    std::set<TileId> unique;
    for (const TileRequest& r : plan.load) CHECK(unique.insert(r.id).second);
}

void testSubtreeMustBeNamedBeforeItIsAdded() {
    const World w;
    TileTree tree(w.root);
    CHECK(!tree.addSubtree(w.subtrees.at({1, 0, 0})));
    CHECK(tree.addSubtree(w.subtrees.at(w.root.root)));
    CHECK(!tree.addSubtree(w.subtrees.at(w.root.root)));
    CHECK(tree.addSubtree(w.subtrees.at({1, 0, 0})));
    CHECK(tree.unfetched({1, 1, 0}) != nullptr && tree.unfetched({1, 0, 0}) == nullptr);
}

void testTileIdParents() {
    const TileId id{1, -3, 5};
    CHECK(id.parent() == TileId({2, -2, 2}));
    CHECK(id.parent().child(id.quadrantInParent()) == id);
    CHECK(id.isWithin({3, -1, 1}));
    CHECK(!id.isWithin({3, 0, 0}));
}

void testMemorySource() {
    MemoryTileSource source(2);
    source.put(Blob::Tile, "ab0123456789abcdef0123456789abcd", std::string("tile bytes"));
    std::vector<char> bytes;
    std::string error;
    CHECK(source.request(Blob::Tile, "ab0123456789abcdef0123456789abcd", bytes) == Fetch::Pending);
    CHECK(source.request(Blob::Tile, "ab0123456789abcdef0123456789abcd", bytes) == Fetch::Pending);
    CHECK(source.request(Blob::Tile, "ab0123456789abcdef0123456789abcd", bytes) == Fetch::Ready);
    CHECK(std::string(bytes.begin(), bytes.end()) == "tile bytes");
    CHECK(source.request(Blob::Subtree, "ab0123456789abcdef0123456789abcd", bytes, &error) == Fetch::Failed && !error.empty());
}

void testDirectorySource() {
    namespace fs = std::filesystem;
    const fs::path root = fs::temp_directory_path() / "streetkit-test-lod-source";
    fs::remove_all(root);
    const std::string hash = "ab0123456789abcdef0123456789abcd";
    DirectoryTileSource source(root);
    fs::create_directories(source.pathOf(Blob::Tile, hash).parent_path());
    fs::create_directories(source.pathOf(Blob::Subtree, hash).parent_path());
    std::ofstream(source.pathOf(Blob::Tile, hash), std::ios::binary) << "tile bytes";
    std::ofstream(source.pathOf(Blob::Subtree, hash), std::ios::binary) << "manifest";

    CHECK(source.pathOf(Blob::Tile, hash) == root / "t" / "ab" / (hash + ".tile"));
    std::vector<char> bytes;
    std::string error;
    CHECK(source.request(Blob::Tile, hash, bytes) == Fetch::Ready && std::string(bytes.begin(), bytes.end()) == "tile bytes");
    CHECK(source.request(Blob::Subtree, hash, bytes) == Fetch::Ready && std::string(bytes.begin(), bytes.end()) == "manifest");
    CHECK(source.request(Blob::Tile, "cd0123456789abcdef0123456789abcd", bytes, &error) == Fetch::Failed && !error.empty());
    CHECK(source.request(Blob::Tile, "../../etc/passwd", bytes, &error) == Fetch::Failed);
    fs::remove_all(root);
}

}  // namespace

int main() {
    testManifestRoundTrip();
    testMalformedRootManifest();
    testMalformedSubtree();
    testChildMissingFromSubtreeIsRejected();
    testRootSubtreeIsFetchedFirst();
    testCameraInCornerRefinesThereOnly();
    testFlyingUpCoarsens();
    testFrustumExcludesBoxesOutsideTheSides();
    testLookingAwayDoesNotRefineBehind();
    testTurningKeepsTheViewCovered();
    testLookingStraightDownIsSeenAllAround();
    testMissingChildKeepsParent();
    testHolesAppearOnlyWhereNothingCoarserIsReady();
    testFlyingUpKeepsTheFineTilesUntilTheCoarseOneIsIn();
    testUnfetchedSubtreeKeepsParentAndAsksForIt();
    testChildWithNoSubtreeKeepsParent();
    testBudgetCoarsensFarthestFirst();
    testLoadsAreRankedNearestFirst();
    testSubtreeMustBeNamedBeforeItIsAdded();
    testTileIdParents();
    testMemorySource();
    testDirectorySource();
    if (failures) {
        std::fprintf(stderr, "%d check(s) failed\n", failures);
        return 1;
    }
    std::puts("lod: all checks passed");
    return 0;
}

// Reads a format v2 tile set that streetkit's Python writer made (tests/make_fixture.py, then `python -m streetkit.tiles_v2`):
// the manifests parse, every file is where its hash says and hashes to it, the tree is complete, every tile and the world
// file parse, and a camera over the middle gets a plan that covers the area, fine near it and coarse far away. Run on a
// second set, written with `--compression zstd` from the same tiles, it also checks that both read the same.
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <set>
#include <string>
#include <vector>

#include "directory_tile_source.h"
#include "lod.h"
#include "manifest_v2.h"
#include "tile.h"
#include "zstd_frame.h"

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

constexpr double kPi = 3.14159265358979323846;

// SHA-256, only to check what the writer hashed: a tile's name is the first 32 hex digits of this.
std::string sha256Prefix(const std::vector<char>& data) {
    static const uint32_t k[64] = {
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be,
        0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa,
        0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85,
        0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3,
        0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f,
        0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};
    uint32_t h[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    std::vector<uint8_t> m(data.begin(), data.end());
    const uint64_t bits = static_cast<uint64_t>(m.size()) * 8;
    m.push_back(0x80);
    while (m.size() % 64 != 56) m.push_back(0);
    for (int i = 7; i >= 0; --i) m.push_back(static_cast<uint8_t>(bits >> (8 * i)));
    auto rotr = [](uint32_t x, int n) { return (x >> n) | (x << (32 - n)); };
    for (size_t at = 0; at < m.size(); at += 64) {
        uint32_t w[64];
        for (int i = 0; i < 16; ++i) w[i] = uint32_t(m[at + 4 * i]) << 24 | uint32_t(m[at + 4 * i + 1]) << 16 | uint32_t(m[at + 4 * i + 2]) << 8 | m[at + 4 * i + 3];
        for (int i = 16; i < 64; ++i) {
            const uint32_t s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
            const uint32_t s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16] + s0 + w[i - 7] + s1;
        }
        uint32_t v[8];
        std::memcpy(v, h, sizeof v);
        for (int i = 0; i < 64; ++i) {
            const uint32_t s1 = rotr(v[4], 6) ^ rotr(v[4], 11) ^ rotr(v[4], 25);
            const uint32_t t1 = v[7] + s1 + ((v[4] & v[5]) ^ (~v[4] & v[6])) + k[i] + w[i];
            const uint32_t s0 = rotr(v[0], 2) ^ rotr(v[0], 13) ^ rotr(v[0], 22);
            const uint32_t t2 = s0 + ((v[0] & v[1]) ^ (v[0] & v[2]) ^ (v[1] & v[2]));
            std::memmove(v + 1, v, 7 * sizeof(uint32_t));
            v[4] += t1;
            v[0] = t1 + t2;
        }
        for (int i = 0; i < 8; ++i) h[i] += v[i];
    }
    char out[65];
    for (int i = 0; i < 8; ++i) std::snprintf(out + 8 * i, 9, "%08x", h[i]);
    return std::string(out).substr(0, 32);
}

std::string textOf(const std::filesystem::path& path) {
    std::ifstream in(path, std::ios::binary);
    return std::string(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
}

struct Loaded {
    RootManifest root;
    TileTree tree;
    std::vector<TileEntry> tiles;
    int subtrees = 0;
    explicit Loaded(const RootManifest& r) : root(r), tree(r) {}
};

// Every subtree manifest, fetched through the source by hash and checked against it, the way a client walks down.
void walk(DirectoryTileSource& source, const SubtreeRef& ref, Loaded& out) {
    std::vector<char> bytes;
    std::string error;
    CHECK(source.request(Blob::Subtree, ref.hash, bytes, &error) == Fetch::Ready);
    CHECK(sha256Prefix(bytes) == ref.hash);
    Subtree subtree;
    CHECK(parseSubtree(std::string(bytes.begin(), bytes.end()), subtree, &error));
    CHECK(subtree.root == ref.root);
    CHECK(out.tree.addSubtree(subtree));
    ++out.subtrees;
    out.tiles.insert(out.tiles.end(), subtree.tiles.begin(), subtree.tiles.end());
    for (const SubtreeRef& deeper : subtree.deeper) walk(source, deeper, out);
}

void testTileFilesAreWhatTheManifestsSay(DirectoryTileSource& source, const Loaded& loaded, bool compressed) {
    for (const TileEntry& t : loaded.tiles) {
        std::vector<char> bytes;
        CHECK(source.request(Blob::Tile, t.hash, bytes) == Fetch::Ready);
        CHECK(bytes.size() == t.bytes);
        CHECK(sha256Prefix(bytes) == t.hash);
        CHECK(bytes.size() > 8 && std::memcmp(bytes.data(), compressed ? "\x28\xb5\x2f\xfd" : "SKTILE02", compressed ? 4 : 8) == 0);
        CHECK(t.minHeight <= t.maxHeight);
        CHECK(t.id.level == 0 ? t.geometricError == 0 : t.geometricError > 0);
    }
}

void testTreeShape(const Loaded& loaded) {
    std::set<TileId> ids;
    for (const TileEntry& t : loaded.tiles) ids.insert(t.id);
    CHECK(ids.size() == loaded.tiles.size());
    const TileEntry* top = loaded.tree.find(loaded.root.root);
    CHECK(top != nullptr && top->id.level == loaded.root.levels - 1 && top->hash == loaded.root.rootHash);
    int atZero = 0;
    for (const TileEntry& t : loaded.tiles) {
        atZero += t.id.level == 0;
        for (int q = 0; q < 4; ++q) CHECK(!t.hasChild(q) || ids.count(t.id.child(q)));
        if (t.id.level > 0) CHECK(t.children != 0);
        if (t.id.level + 1 < loaded.root.levels) {
            const TileEntry* parent = loaded.tree.find(t.id.parent());
            CHECK(parent && parent->hasChild(t.id.quadrantInParent()));
            CHECK(parent && parent->geometricError >= t.geometricError);
        }
    }
    CHECK(atZero == 4);
}

LodView viewAt(double east, double north, double height) {
    LodView v;
    v.east = east, v.north = north, v.height = height;
    v.verticalFov = kPi / 3;
    v.viewportHeightPx = 1080;
    v.sseThresholdPx = 16;
    return v;
}

double covered(const LodPlan& plan, double tileSize) {
    double area = 0;
    for (const TileId& t : plan.draw) {
        const double size = tileSize * std::ldexp(1.0, t.level);
        area += size * size;
    }
    return area;
}

void testPlans(const Loaded& loaded) {
    std::set<TileId> ready;
    for (const TileEntry& t : loaded.tiles) ready.insert(t.id);
    // The four level 0 tiles meet at (1000, 2000), the middle of the fixture: 100 m tiles.
    const double tile = loaded.root.tileSize, whole = 4 * tile * tile;

    const LodPlan close = planLod(loaded.tree, viewAt(1000, 2000, 10), ready);
    CHECK(covered(close, tile) == whole);
    CHECK(close.draw.size() == 4);
    for (const TileId& id : close.draw) CHECK(id.level == 0);
    CHECK(close.load.empty() && close.fetchSubtrees.empty());

    const LodPlan far = planLod(loaded.tree, viewAt(1000, 2000, 200000), ready);
    CHECK(far.draw.size() == 1 && far.draw[0] == loaded.root.root);

    const LodPlan cold = planLod(loaded.tree, viewAt(1000, 2000, 10), {});
    CHECK(cold.draw.empty() && !cold.load.empty());
    int wantedAtZero = 0;   // with nothing ready the ancestors are asked for too, as the tiles to draw meanwhile
    for (const TileRequest& r : cold.load) wantedAtZero += r.id.level == 0;
    CHECK(wantedAtZero == 4);
    CHECK(cold.load.size() > 4 && cold.load[0].priority >= cold.load.back().priority);
}

streetkit::Tile readTile(DirectoryTileSource& source, const TileEntry& entry) {
    std::vector<char> bytes;
    CHECK(source.request(Blob::Tile, entry.hash, bytes) == Fetch::Ready);
    streetkit::Tile tile;
    std::string error;
    CHECK(streetkit::parseTile(reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size(), tile, &error));
    return tile;
}

// Every tile reads, and says what its manifest line says; each has the skirt as its one mesh of kind 3.
void testTilesRead(DirectoryTileSource& source, const Loaded& loaded) {
    for (const TileEntry& entry : loaded.tiles) {
        const streetkit::Tile tile = readTile(source, entry);
        const double size = loaded.root.tileSize * std::ldexp(1.0, entry.id.level);
        CHECK(tile.level == entry.id.level && tile.key.ix == entry.id.ix && tile.key.iy == entry.id.iy);
        CHECK(tile.geometricError == entry.geometricError);
        CHECK(tile.size == size && tile.cell > 0 && tile.samples >= 2);
        CHECK(tile.heights.size() == static_cast<size_t>((tile.samples + 2) * (tile.samples + 2)));
        int skirts = 0;
        for (const streetkit::TileMesh& m : tile.meshes) skirts += m.kind == streetkit::kMeshSkirt;
        CHECK(skirts == 1 && tile.meshes.back().kind == streetkit::kMeshSkirt);
        CHECK(std::abs(tile.cell * static_cast<float>(tile.samples - 1) - tile.size) < 1e-3f * tile.size);   // the samples span the tile, corner to corner
    }
}

// Both sets come from the same tiles, so each tile reads the same whatever its file stores.
void testSetsAgree(DirectoryTileSource& a, DirectoryTileSource& b, const Loaded& loadedA, const Loaded& loadedB) {
    CHECK(loadedA.tiles.size() == loadedB.tiles.size());
    for (const TileEntry& entry : loadedA.tiles) {
        const TileEntry* other = loadedB.tree.find(entry.id);
        CHECK(other != nullptr);
        if (!other) continue;
        const streetkit::Tile x = readTile(a, entry), y = readTile(b, *other);
        CHECK(x.heights == y.heights && x.colors == y.colors && x.meshes.size() == y.meshes.size() && x.trees.size() == y.trees.size());
        CHECK(x.footprints.size() == y.footprints.size());
        for (size_t i = 0; i < x.meshes.size() && i < y.meshes.size(); ++i) CHECK(x.meshes[i].positions == y.meshes[i].positions && x.meshes[i].indices == y.meshes[i].indices);
    }
}

// A reader skips extension blocks it does not know: one is added by hand to a tile, after its trees.
void testExtensionsAreSkipped(DirectoryTileSource& source, const Loaded& loaded) {
    constexpr size_t kExtensionCountAt = 52;   // after the magic, version, level, ix, iy, size, cell, error, samples, meshes, footprints, trees
    std::vector<char> bytes;
    CHECK(source.request(Blob::Tile, loaded.tiles[0].hash, bytes) == Fetch::Ready);
    CHECK(loaded.root.compression == "none");
    const streetkit::Tile plain = readTile(source, loaded.tiles[0]);
    const uint32_t one = 1, tag = 0x12345678, length = 5;
    std::memcpy(bytes.data() + kExtensionCountAt, &one, 4);
    for (const uint32_t v : {tag, length}) bytes.insert(bytes.end(), reinterpret_cast<const char*>(&v), reinterpret_cast<const char*>(&v) + 4);
    bytes.insert(bytes.end(), {'h', 'e', 'l', 'l', 'o'});
    streetkit::Tile tile;
    std::string error;
    CHECK(streetkit::parseTile(reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size(), tile, &error));
    CHECK(tile.heights == plain.heights && tile.meshes.size() == plain.meshes.size());
    bytes.pop_back();   // the block says five bytes and has four
    CHECK(!streetkit::parseTile(reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size(), tile, &error));
    CHECK(error == "truncated extension");
}

// The trees' shapes are such a block: a byte a tree. A shape from a later version is a plain tree.
void testTreeShapes(DirectoryTileSource& source, const Loaded& loaded) {
    for (const TileEntry& entry : loaded.tiles) {
        const streetkit::Tile plain = readTile(source, entry);
        if (plain.trees.empty()) continue;
        for (const streetkit::Tree& t : plain.trees) CHECK(t.shape == streetkit::TreeShape::Plain);
        std::vector<char> bytes;
        CHECK(source.request(Blob::Tile, entry.hash, bytes) == Fetch::Ready);
        const uint32_t one = 1, length = static_cast<uint32_t>((plain.trees.size() + 3) / 4 * 4);
        std::memcpy(bytes.data() + 52, &one, 4);
        for (const uint32_t v : {streetkit::kTreeShapes, length}) bytes.insert(bytes.end(), reinterpret_cast<const char*>(&v), reinterpret_cast<const char*>(&v) + 4);
        const size_t at = bytes.size();
        bytes.resize(at + length);
        const streetkit::TreeShape shapes[3] = {streetkit::TreeShape::Palm, streetkit::TreeShape::Evergreen, streetkit::TreeShape::Plain};
        for (size_t i = 0; i < plain.trees.size(); ++i) bytes[at + i] = i % 3 == 2 ? 9 : static_cast<char>(i % 3 + 1);
        streetkit::Tile tile;
        std::string error;
        CHECK(streetkit::parseTile(reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size(), tile, &error));
        for (size_t i = 0; i < tile.trees.size(); ++i) CHECK(tile.trees[i].shape == shapes[i % 3]);
        CHECK(tile.trees[0].x == plain.trees[0].x && tile.trees[0].crown == plain.trees[0].crown);
        return;
    }
    CHECK(!"a tile with trees");
}

void testDamagedTilesAreRefused(DirectoryTileSource& source, const Loaded& loaded) {
    std::vector<char> bytes;
    CHECK(source.request(Blob::Tile, loaded.tiles[0].hash, bytes) == Fetch::Ready);
    streetkit::Tile tile;
    std::string error;
    for (size_t keep : {size_t{4}, size_t{40}, bytes.size() / 2, bytes.size() - 1})
        CHECK(!streetkit::parseTile(reinterpret_cast<const uint8_t*>(bytes.data()), keep, tile, &error));
    bytes[0] = 'X';
    CHECK(!streetkit::parseTile(reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size(), tile, &error));
}

void testWorld(DirectoryTileSource& source, const RootManifest& root) {
    CHECK(streetkit::v2::isContentHash(root.world));
    std::vector<char> bytes;
    CHECK(source.request(Blob::World, root.world, bytes) == Fetch::Ready);
    CHECK(sha256Prefix(bytes) == root.world);
    std::vector<uint8_t> text;
    std::string error;
    CHECK(streetkit::unpackStored(reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size(), text, 1 << 24, &error));
    streetkit::World world;
    CHECK(streetkit::parseWorld(std::string(text.begin(), text.end()), world, &error));
    CHECK(world.startEast > 0 && world.startNorth > 0 && world.latitude != 0);
    CHECK(!streetkit::parseWorld("streetkit-manifest 1\n", world, &error));
}

struct Set {
    explicit Set(const std::filesystem::path& folder) : source(folder), loaded(parse(folder)) {}
    RootManifest parse(const std::filesystem::path& folder) {
        RootManifest root;
        std::string error;
        CHECK(parseRootManifest(textOf(folder / "manifest2.txt"), root, &error));
        return root;
    }
    DirectoryTileSource source;
    Loaded loaded;
};

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) {
        std::fprintf(stderr, "usage: test_tiles_v2 <folder written by streetkit.tiles_v2> [same tiles written with --compression zstd]\n");
        return 2;
    }
    Set plain(argv[1]);
    const RootManifest& root = plain.loaded.root;
    CHECK(root.compression == "none" && root.name == "fixture" && root.tileSize == 100 && root.levels == 4 && root.subtreeLevels == 2);
    walk(plain.source, root.top, plain.loaded);
    CHECK(plain.loaded.subtrees > 1);   // four levels in subtrees of two: a deeper one hangs below the top
    testTileFilesAreWhatTheManifestsSay(plain.source, plain.loaded, false);
    testTreeShape(plain.loaded);
    testPlans(plain.loaded);
    testTilesRead(plain.source, plain.loaded);
    testExtensionsAreSkipped(plain.source, plain.loaded);
    testTreeShapes(plain.source, plain.loaded);
    testDamagedTilesAreRefused(plain.source, plain.loaded);
    testWorld(plain.source, root);

    if (argc > 2) {
        Set packed(argv[2]);
        CHECK(packed.loaded.root.compression == "zstd");
        walk(packed.source, packed.loaded.root.top, packed.loaded);
        testTileFilesAreWhatTheManifestsSay(packed.source, packed.loaded, true);
        testTilesRead(packed.source, packed.loaded);
        testSetsAgree(plain.source, packed.source, plain.loaded, packed.loaded);
        testDamagedTilesAreRefused(packed.source, packed.loaded);
        testWorld(packed.source, packed.loaded.root);
    }

    if (failures) {
        std::fprintf(stderr, "%d failures\n", failures);
        return 1;
    }
    std::puts("tiles_v2 ok");
    return 0;
}

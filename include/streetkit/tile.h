// A tile and the manifest, as written by streetkit/adapters/streetkit_tiles.py (format v1) and streetkit_tiles_v2.py
// (format v2, docs/TILES-v2.md). Little-endian. No GPU here.
#pragma once

#include <cmath>
#include <cstdint>
#include <string>
#include <vector>

#include "places.h"
#include "streets.h"

namespace streetkit {

struct TileKey {
    int ix = 0, iy = 0;
    bool operator<(const TileKey& o) const { return iy != o.iy ? iy < o.iy : ix < o.ix; }
    bool operator==(const TileKey& o) const { return ix == o.ix && iy == o.iy; }
};

struct TileMesh {
    uint32_t kind = 0;
    std::vector<float> positions;     // xyz, tile-local
    std::vector<int8_t> normals;      // xyz + pad, scaled to 127
    std::vector<uint8_t> colors;      // sRGB + pad
    std::vector<uint32_t> indices;
};

struct Footprint {
    std::vector<float> xz;  // tile-local, closed implicitly
};

// A tree's crown is a width and a shape in one number: a conifer's is stored negative, so an older reader that takes it
// for a width still draws a tree of that width, and tiles written before shapes existed are all broadleaf. The shapes that
// came later stand in a block of their own after the trees (kTreeShapes), which an older reader passes over: to it they
// are broadleaf trees.
enum class TreeShape : uint8_t { Plain = 0, Palm = 1, Evergreen = 2 };   // Evergreen: a broadleaf tree that is green all year

struct Tree {
    float x, y, z, height, crown, r, g, b;
    TreeShape shape = TreeShape::Plain;
    bool palm() const { return shape == TreeShape::Palm; }
    bool conifer() const { return crown < 0; }
    float crownRadius() const { return std::fabs(crown); }
};

// The extension block that holds the trees' shapes, a byte a tree in the trees' order: "TSHP". Format v2 counts its blocks in
// the header; in v1, which has no count, the block stands after the last tree.
constexpr uint32_t kTreeShapes = 0x50485354;

// What a tile draws as the mesh kinds the files use: 0 buildings, 1 roads, 2 paths, and in format v2 3, the skirt.
constexpr uint32_t kMeshBuildings = 0, kMeshRoads = 1, kMeshPaths = 2, kMeshSkirt = 3;

struct Tile {
    TileKey key;
    int level = 0;                    // format v2: 0 is the finest, a tile of level L is 2^L times the size of level 0
    float geometricError = 0;         // format v2: metres of error against level 0
    float size = 0, cell = 0;
    int samples = 0;                  // per side, not counting the border
    std::vector<float> heights;       // (samples + 2)^2, row by row from the north
    std::vector<uint8_t> colors;      // samples^2 * 3 sRGB
    std::vector<TileMesh> meshes;
    std::vector<Footprint> footprints;
    std::vector<Tree> trees;

    // Height at a sample; -1 and samples are the border row.
    float height(int col, int row) const {
        return heights[static_cast<size_t>(row + 1) * static_cast<size_t>(samples + 2) + static_cast<size_t>(col + 1)];
    }
    // Bilinear height at tile-local x, z.
    float heightAt(float x, float z) const;
};

// The whole area at low resolution, drawn under the tiles so flight sees land beyond them. Rows run from the north.
struct Overview {
    int cols = 0, rows = 0;
    float cell = 0;
    double east = 0, north = 0;       // UTM of the first sample
    std::vector<float> heights;       // cols * rows, metres above the manifest's datum
    std::vector<uint8_t> colors;      // cols * rows * 3 sRGB
    bool empty() const { return heights.empty(); }
    bool covers(double e, double n) const {
        return !empty() && e >= east && n <= north && e <= east + cell * (cols - 1) && n >= north - cell * (rows - 1);
    }
    float heightAt(double e, double n) const;
};

// What a map says besides its tiles: where the walk starts, the street names and signs, the places. The v1 manifest holds
// it among its lines; format v2 keeps it in a file of its own, named from the root manifest.
struct World {
    double latitude = 0, startEast = 0, startNorth = 0;
    Streets streets;
    std::vector<Place> places;
};

struct Manifest : World {
    std::string name, dir, overview;  // overview: its file's name in dir, or empty
    float tileSize = 0, cell = 0, datum = 0;
    std::vector<TileKey> tiles;
    bool has(TileKey k) const;
    std::string path(TileKey k) const;
};

bool loadManifest(const std::string& dir, Manifest& out, std::string* error);
bool loadTile(const std::string& path, Tile& out, std::string* error);
// The same from bytes already in memory: a browser downloads what a desktop reads.
bool parseManifest(const std::string& text, const std::string& dir, Manifest& out);
// Reads a format v1 or v2 tile. A tile stored as a zstd frame (format v2 with `compression zstd`) is decompressed first.
bool parseTile(const uint8_t* data, size_t size, Tile& out, std::string* error);
// The world file of format v2: "streetkit-world 1", then the v1 manifest's latitude, start, street, road, sign and place lines.
bool parseWorld(const std::string& text, World& out, std::string* error);
bool loadOverview(const std::string& path, Overview& out, std::string* error);
bool parseOverview(const uint8_t* data, size_t size, Overview& out, std::string* error);

}  // namespace streetkit

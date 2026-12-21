// The manifests of tile format v2 (docs/TILES-v2.md): the root manifest and the subtree manifests. Pure text in, structs
// out, so they are tested without a file or a GPU. Parsing is strict: a file that is not exactly what the spec describes
// is rejected with the line number, never half read.
#pragma once

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <set>
#include <sstream>
#include <string>
#include <vector>

namespace streetkit::v2 {

// A tile of the quadtree. Level 0 is the finest; a tile of level L has up to four children at level L - 1.
struct TileId {
    int level = 0, ix = 0, iy = 0;
    bool operator<(const TileId& o) const {
        if (level != o.level) return level < o.level;
        return iy != o.iy ? iy < o.iy : ix < o.ix;
    }
    bool operator==(const TileId& o) const { return level == o.level && ix == o.ix && iy == o.iy; }

    // Quadrant bit 0 is the east half, bit 1 the north half.
    TileId child(int quadrant) const { return {level - 1, ix * 2 + (quadrant & 1), iy * 2 + (quadrant >> 1)}; }
    TileId parent() const { return {level + 1, floorHalf(ix), floorHalf(iy)}; }
    int quadrantInParent() const { return (ix & 1) | ((iy & 1) << 1); }
    bool isWithin(const TileId& ancestor) const {
        TileId at = *this;
        while (at.level < ancestor.level) at = at.parent();
        return at == ancestor;
    }

private:
    static int floorHalf(int v) { return v >= 0 ? v / 2 : -((1 - v) / 2); }
};

struct TileEntry {
    TileId id;
    std::string hash;           // names the file: t/<2 hex>/<hash>.tile
    uint32_t bytes = 0;
    float geometricError = 0;   // metres against level 0
    float minHeight = 0, maxHeight = 0;   // metres above the datum, over everything the tile draws
    uint8_t children = 0;       // bit q: the child in quadrant q exists

    bool hasChild(int quadrant) const { return (children >> quadrant) & 1; }
};

// A subtree manifest, named by hash: m/<2 hex>/<hash>.manifest
struct SubtreeRef {
    TileId root;
    std::string hash;
};

struct Subtree {
    TileId root;
    std::vector<TileEntry> tiles;
    std::vector<SubtreeRef> deeper;   // roots of the subtrees below this one's bottom level
};

struct RootManifest {
    std::string name;
    int epsg = 0;
    double tileSize = 0;      // level 0, metres
    int levels = 0;
    double datum = 0;
    int subtreeLevels = 0;
    std::string compression = "none";   // how the tile files are compressed: "none", or "zstd" for whole-file zstd
    std::string world;        // hash of the world file (streets, places, start), or empty when the set has none
    TileId root;              // the top tile
    std::string rootHash;
    SubtreeRef top;           // the subtree rooted at `root`

    double sizeAt(int level) const { return tileSize * std::ldexp(1.0, level); }
};

constexpr int kMaxChildren = 15;
constexpr const char* kRootHeader = "streetkit-manifest 2";
constexpr const char* kSubtreeHeader = "streetkit-subtree 2";

namespace detail {

inline std::vector<std::string> fieldsOf(const std::string& line) {
    std::vector<std::string> fields;
    std::istringstream in(line);
    for (std::string f; in >> f;) fields.push_back(f);
    return fields;
}

inline bool toInt(const std::string& s, int& out) {
    char* end = nullptr;
    const long v = std::strtol(s.c_str(), &end, 10);
    if (s.empty() || *end != '\0' || v < -2000000000L || v > 2000000000L) return false;
    out = static_cast<int>(v);
    return true;
}

inline bool toFinite(const std::string& s, double& out) {
    char* end = nullptr;
    out = std::strtod(s.c_str(), &end);
    return !s.empty() && *end == '\0' && std::isfinite(out);
}

inline bool toBytes(const std::string& s, uint32_t& out) {
    char* end = nullptr;
    const unsigned long long v = std::strtoull(s.c_str(), &end, 10);
    if (s.empty() || s[0] == '-' || *end != '\0' || v > 0xFFFFFFFFull) return false;
    out = static_cast<uint32_t>(v);
    return true;
}

inline bool isHash(const std::string& s) {
    if (s.size() != 32) return false;
    for (char c : s)
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
    return true;
}

// `L ix iy` from three fields starting at fields[at].
inline bool toTileId(const std::vector<std::string>& f, size_t at, TileId& out) {
    return f.size() >= at + 3 && toInt(f[at], out.level) && toInt(f[at + 1], out.ix) && toInt(f[at + 2], out.iy) && out.level >= 0;
}

// Splits text into non-empty lines, remembering each one's number. The first line must be `header`.
struct Lines {
    std::vector<std::pair<int, std::string>> rows;
    bool read(const std::string& text, const char* header, std::string* error) {
        std::istringstream in(text);
        int number = 0;
        for (std::string line; std::getline(in, line);) {
            ++number;
            if (!line.empty() && line.back() == '\r') line.pop_back();
            if (!line.empty()) rows.emplace_back(number, line);
        }
        if (rows.empty() || rows[0].second != header) {
            if (error) *error = std::string("line 1: expected '") + header + "'";
            return false;
        }
        rows.erase(rows.begin());
        return true;
    }
};

inline bool failAt(std::string* error, int line, const std::string& why) {
    if (error) *error = "line " + std::to_string(line) + ": " + why;
    return false;
}

inline bool fail(std::string* error, const std::string& why) {
    if (error) *error = why;
    return false;
}

// The optional lines (compression, world) come last so that the required ones are the first kRequiredRootFields.
enum RootField { kName, kEpsg, kTileSize, kLevels, kDatum, kSubtreeLevels, kRoot, kSubtree, kCompression, kWorld, kRootFieldCount };
constexpr int kRequiredRootFields = kCompression;

inline bool readRootLine(const std::string& key, const std::string& line, const std::vector<std::string>& f, RootManifest& m) {
    if (key == "epsg") return f.size() == 2 && toInt(f[1], m.epsg) && m.epsg > 0;
    if (key == "tile_size") return f.size() == 2 && toFinite(f[1], m.tileSize) && m.tileSize > 0;
    if (key == "levels") return f.size() == 2 && toInt(f[1], m.levels) && m.levels > 0;
    if (key == "datum") return f.size() == 2 && toFinite(f[1], m.datum);
    if (key == "subtree_levels") return f.size() == 2 && toInt(f[1], m.subtreeLevels) && m.subtreeLevels > 0;
    if (key == "compression") return f.size() == 2 && (f[1] == "none" || f[1] == "zstd") && ((m.compression = f[1]), true);
    if (key == "world") return f.size() == 2 && isHash(f[1]) && ((m.world = f[1]), true);
    if (key == "root") return f.size() == 5 && toTileId(f, 1, m.root) && isHash(f[4]) && ((m.rootHash = f[4]), true);
    if (key == "subtree") return f.size() == 5 && toTileId(f, 1, m.top.root) && isHash(f[4]) && ((m.top.hash = f[4]), true);
    if (key == "name") {
        const size_t at = line.find("name") + 4;
        const size_t start = line.find_first_not_of(' ', at);
        m.name = start == std::string::npos ? "" : line.substr(start);
        return !m.name.empty();
    }
    return false;
}

inline int rootFieldIndex(const std::string& key) {
    static const char* names[] = {"name", "epsg", "tile_size", "levels", "datum", "subtree_levels", "root", "subtree", "compression", "world"};
    for (int i = 0; i < kRootFieldCount; ++i)
        if (key == names[i]) return i;
    return -1;
}

}  // namespace detail

inline bool parseRootManifest(const std::string& text, RootManifest& out, std::string* error = nullptr) {
    using namespace detail;
    Lines lines;
    if (!lines.read(text, kRootHeader, error)) return false;
    RootManifest m;
    std::set<int> seen;
    for (const auto& [number, line] : lines.rows) {
        const std::vector<std::string> f = fieldsOf(line);
        const int field = rootFieldIndex(f[0]);
        if (field < 0) return failAt(error, number, "unknown line '" + f[0] + "'");
        if (!seen.insert(field).second) return failAt(error, number, "repeated '" + f[0] + "'");
        if (!readRootLine(f[0], line, f, m)) return failAt(error, number, "bad '" + f[0] + "' line");
    }
    for (int field = 0; field < kRequiredRootFields; ++field)
        if (!seen.count(field)) return fail(error, "a required line is missing");
    if (m.root.level != m.levels - 1) return fail(error, "root is not at level levels - 1");
    if (!(m.top.root == m.root)) return fail(error, "subtree is not rooted at the root tile");
    out = m;
    return true;
}

inline std::string formatNumber(double v) {
    char buf[40];
    std::snprintf(buf, sizeof buf, "%.9g", v);
    return buf;
}

inline std::string writeRootManifest(const RootManifest& m) {
    std::ostringstream out;
    out << kRootHeader << "\nname " << m.name << "\nepsg " << m.epsg << "\ntile_size " << formatNumber(m.tileSize) << "\nlevels " << m.levels
        << "\ndatum " << formatNumber(m.datum) << "\nsubtree_levels " << m.subtreeLevels << "\ncompression " << m.compression << "\nroot " << m.root.level << ' ' << m.root.ix << ' '
        << m.root.iy << ' ' << m.rootHash << "\nsubtree " << m.top.root.level << ' ' << m.top.root.ix << ' ' << m.top.root.iy << ' ' << m.top.hash;
    if (!m.world.empty()) out << "\nworld " << m.world;
    out << '\n';
    return out.str();
}

namespace detail {

inline bool readTileLine(const std::vector<std::string>& f, TileEntry& t) {
    double error = 0, low = 0, high = 0;
    int children = 0;
    if (f.size() != 10 || !toTileId(f, 1, t.id) || !isHash(f[4]) || !toBytes(f[5], t.bytes)) return false;
    if (!toFinite(f[6], error) || !toFinite(f[7], low) || !toFinite(f[8], high) || !toInt(f[9], children)) return false;
    if (error < 0 || low > high || children < 0 || children > kMaxChildren) return false;
    if (t.id.level == 0 && children != 0) return false;
    t.hash = f[4];
    t.geometricError = static_cast<float>(error);
    t.minHeight = static_cast<float>(low);
    t.maxHeight = static_cast<float>(high);
    t.children = static_cast<uint8_t>(children);
    return true;
}

inline const TileEntry* findIn(const std::vector<TileEntry>& tiles, const TileId& id) {
    for (const TileEntry& t : tiles)
        if (t.id == id) return &t;
    return nullptr;
}

inline bool isDeeperRoot(const std::vector<SubtreeRef>& deeper, const TileId& id) {
    for (const SubtreeRef& r : deeper)
        if (r.root == id) return true;
    return false;
}

// Every tile but the root is the existing child of a listed tile, and every child a tile announces is listed or the
// root of a deeper subtree.
inline bool checkSubtreeLinks(const Subtree& s, std::string* error) {
    for (const TileEntry& t : s.tiles) {
        if (!t.id.isWithin(s.root)) return fail(error, "a tile lies outside the subtree root");
        if (!(t.id == s.root)) {
            const TileEntry* parent = findIn(s.tiles, t.id.parent());
            if (!parent || !parent->hasChild(t.id.quadrantInParent())) return fail(error, "a tile is not the child of a listed tile");
        }
        for (int q = 0; q < 4; ++q) {
            if (!t.hasChild(q)) continue;
            const TileId child = t.id.child(q);
            if (!findIn(s.tiles, child) && !isDeeperRoot(s.deeper, child)) return fail(error, "a child is neither listed nor a deeper subtree");
        }
    }
    for (const SubtreeRef& r : s.deeper) {
        const TileEntry* parent = findIn(s.tiles, r.root.parent());
        if (!parent || !parent->hasChild(r.root.quadrantInParent())) return fail(error, "a deeper subtree hangs off no tile");
    }
    return true;
}

}  // namespace detail

inline bool parseSubtree(const std::string& text, Subtree& out, std::string* error = nullptr) {
    using namespace detail;
    Lines lines;
    if (!lines.read(text, kSubtreeHeader, error)) return false;
    Subtree s;
    bool haveRoot = false;
    std::set<TileId> ids;
    for (const auto& [number, line] : lines.rows) {
        const std::vector<std::string> f = fieldsOf(line);
        if (f[0] == "root") {
            if (haveRoot || f.size() != 4 || !toTileId(f, 1, s.root)) return failAt(error, number, "bad 'root' line");
            haveRoot = true;
        } else if (f[0] == "tile") {
            TileEntry t;
            if (!readTileLine(f, t)) return failAt(error, number, "bad 'tile' line");
            if (!ids.insert(t.id).second) return failAt(error, number, "repeated tile");
            s.tiles.push_back(t);
        } else if (f[0] == "subtree") {
            SubtreeRef r;
            if (f.size() != 5 || !toTileId(f, 1, r.root) || !isHash(f[4])) return failAt(error, number, "bad 'subtree' line");
            r.hash = f[4];
            if (isDeeperRoot(s.deeper, r.root)) return failAt(error, number, "repeated subtree");
            s.deeper.push_back(r);
        } else {
            return failAt(error, number, "unknown line '" + f[0] + "'");
        }
    }
    if (!haveRoot) return fail(error, "no 'root' line");
    if (!findIn(s.tiles, s.root)) return fail(error, "the root tile is not listed");
    if (!checkSubtreeLinks(s, error)) return false;
    out = s;
    return true;
}

inline std::string writeSubtree(const Subtree& s) {
    std::ostringstream out;
    out << kSubtreeHeader << "\nroot " << s.root.level << ' ' << s.root.ix << ' ' << s.root.iy << '\n';
    for (const TileEntry& t : s.tiles)
        out << "tile " << t.id.level << ' ' << t.id.ix << ' ' << t.id.iy << ' ' << t.hash << ' ' << t.bytes << ' ' << formatNumber(t.geometricError)
            << ' ' << formatNumber(t.minHeight) << ' ' << formatNumber(t.maxHeight) << ' ' << static_cast<int>(t.children) << '\n';
    for (const SubtreeRef& r : s.deeper) out << "subtree " << r.root.level << ' ' << r.root.ix << ' ' << r.root.iy << ' ' << r.hash << '\n';
    return out.str();
}

}  // namespace streetkit::v2

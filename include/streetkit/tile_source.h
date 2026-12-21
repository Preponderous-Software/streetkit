// Where the files of tile format v2 come from: a directory on the desktop, a download in a browser. The port the client
// asks, one request at a time and by content hash. Pending means not yet: the caller asks again on a later update.
//
// Adapters: DirectoryTileSource (directory_tile_source.h), HttpTileSource (http_tile_source.h, over an HttpTransport: the
// browser's fetch, or any other) and MemoryTileSource (memory_tile_source.h, a fake for tests). Files named by a hash never
// change, so a cache may keep them for good; only the root manifest is looked up again (docs/TILES-v2.md, Serving).
#pragma once

#include <string>
#include <vector>

namespace streetkit::v2 {

enum class Fetch { Ready, Pending, Failed };

// The kinds of file a set has. A hash names a tile (t/<2 hex>/<hash>.tile), a subtree manifest (m/<2 hex>/<hash>.manifest)
// or the world file (w/<2 hex>/<hash>.world); the root manifest (manifest2.txt) is the one file with a fixed name.
enum class Blob { Tile, Subtree, World, Root };

inline const char* rootManifestName() { return "manifest2.txt"; }

// Where a file is, relative to the set's folder or base URL, with `/` separators. `hash` is ignored for the root.
inline std::string pathOf(Blob kind, const std::string& hash) {
    static const char* const kDirectory[] = {"t", "m", "w"};
    static const char* const kExtension[] = {".tile", ".manifest", ".world"};
    if (kind == Blob::Root) return rootManifestName();
    const int at = static_cast<int>(kind);
    return std::string(kDirectory[at]) + "/" + hash.substr(0, 2) + "/" + hash + kExtension[at];
}

// What a hashed file's name must look like: 32 lowercase hex digits.
inline bool isContentHash(const std::string& hash) {
    if (hash.size() != 32) return false;
    for (char c : hash)
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
    return true;
}

class TileSource {
public:
    virtual ~TileSource() = default;

    // Ready fills `bytes`. Failed fills `error` when given; it is final, a later request is not expected to differ.
    virtual Fetch request(Blob kind, const std::string& hash, std::vector<char>& bytes, std::string* error = nullptr) = 0;
};

}  // namespace streetkit::v2

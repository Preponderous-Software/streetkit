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
// or the world file (w/<2 hex>/<hash>.world); the root manifest (manifest2.txt) has a fixed name. A set built from several
// lidar surveys (docs/ERAS.md) also has eras.txt, changes.txt, and a root manifest an era (manifest2-<era>.txt), all in
// the same store, so a tile that did not change between eras is one file.
enum class Blob { Tile, Subtree, World, Root, Eras, Changes, Era };

inline const char* rootManifestName() { return "manifest2.txt"; }

// Whether a file's name is fixed: it is asked for with no hash.
inline bool hasFixedName(Blob kind) { return kind == Blob::Root || kind == Blob::Eras || kind == Blob::Changes; }

// An era's name, as the build allows it: letters, digits, - and _, not starting with a symbol. It goes into a path.
inline bool isEraName(const std::string& name) {
    if (name.empty() || name.size() > 64) return false;
    for (size_t i = 0; i < name.size(); ++i) {
        const char c = name[i];
        const bool alnum = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');
        if (!(alnum || (i > 0 && (c == '-' || c == '_')))) return false;
    }
    return true;
}

// Where a file is, relative to the set's folder or base URL, with `/` separators. `hash` is ignored for the files with fixed
// names, and is an era's name for Blob::Era.
inline std::string pathOf(Blob kind, const std::string& hash) {
    static const char* const kDirectory[] = {"t", "m", "w"};
    static const char* const kExtension[] = {".tile", ".manifest", ".world"};
    if (kind == Blob::Root) return rootManifestName();
    if (kind == Blob::Eras) return "eras.txt";
    if (kind == Blob::Changes) return "changes.txt";
    if (kind == Blob::Era) return "manifest2-" + hash + ".txt";   // `hash` is the era's name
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

// Whether `name` may go into a path for a file of this kind: a content hash, an era's name, or anything when it is not used.
inline bool isSafeName(Blob kind, const std::string& name) {
    if (hasFixedName(kind)) return true;
    return kind == Blob::Era ? isEraName(name) : isContentHash(name);
}

class TileSource {
public:
    virtual ~TileSource() = default;

    // Ready fills `bytes`. Failed fills `error` when given; it is final, a later request is not expected to differ.
    virtual Fetch request(Blob kind, const std::string& hash, std::vector<char>& bytes, std::string* error = nullptr) = 0;
};

}  // namespace streetkit::v2

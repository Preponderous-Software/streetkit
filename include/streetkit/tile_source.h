// Where the files of tile format v2 come from: a directory on the desktop, a download in a browser. The port the client
// asks, one request at a time and by content hash. Pending means not yet: the caller asks again on a later update.
//
// Adapters: DirectoryTileSource (directory_tile_source.h) and MemoryTileSource (memory_tile_source.h, a fake for tests).
// An HTTP adapter is the extension point for the browser build: it would GET `<base>/t/<2 hex>/<hash>.tile` (and
// `m/...manifest`), which are immutable, and answer Pending until the response arrives.
#pragma once

#include <string>
#include <vector>

namespace streetkit::v2 {

enum class Fetch { Ready, Pending, Failed };

// The two kinds of file a hash names: a tile (t/<2 hex>/<hash>.tile) or a subtree manifest (m/<2 hex>/<hash>.manifest).
enum class Blob { Tile, Subtree };

inline const char* directoryOf(Blob kind) { return kind == Blob::Tile ? "t" : "m"; }
inline const char* extensionOf(Blob kind) { return kind == Blob::Tile ? ".tile" : ".manifest"; }

class TileSource {
public:
    virtual ~TileSource() = default;

    // Ready fills `bytes`. Failed fills `error` when given; it is final, a later request is not expected to differ.
    virtual Fetch request(Blob kind, const std::string& hash, std::vector<char>& bytes, std::string* error = nullptr) = 0;
};

}  // namespace streetkit::v2

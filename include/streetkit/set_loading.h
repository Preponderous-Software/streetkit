// The two files of a format v2 set that are read once, before streaming starts: the root manifest and the world file
// (streets, places, start position). Each call asks the source again until the file is in, so a game calls it every frame
// of its loading screen, in the browser as on the desktop.
#pragma once

#include <string>
#include <vector>

#include "manifest_v2.h"
#include "tile.h"
#include "tile_source.h"
#include "zstd_frame.h"

namespace streetkit::v2 {

inline Fetch fetchRootManifest(TileSource& source, RootManifest& out, std::string* error = nullptr) {
    std::vector<char> bytes;
    const Fetch got = source.request(Blob::Root, "", bytes, error);
    if (got != Fetch::Ready) return got;
    return parseRootManifest(std::string(bytes.begin(), bytes.end()), out, error) ? Fetch::Ready : Fetch::Failed;
}

// A set without a world file (`root.world` empty) is Ready with `out` left empty.
inline Fetch fetchWorld(TileSource& source, const RootManifest& root, World& out, std::string* error = nullptr) {
    if (root.world.empty()) return out = World{}, Fetch::Ready;
    std::vector<char> bytes;
    const Fetch got = source.request(Blob::World, root.world, bytes, error);
    if (got != Fetch::Ready) return got;
    std::vector<uint8_t> text;
    constexpr size_t kMaxWorldBytes = size_t{1} << 26;
    if (!unpackStored(reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size(), text, kMaxWorldBytes, error)) return Fetch::Failed;
    return parseWorld(std::string(text.begin(), text.end()), out, error) ? Fetch::Ready : Fetch::Failed;
}

}  // namespace streetkit::v2

// TileSource over a directory laid out as docs/TILES-v2.md says: <root>/manifest2.txt, <root>/t/<2 hex>/<hash>.tile,
// <root>/m/.../<hash>.manifest and <root>/w/.../<hash>.world. Reads are immediate, so a request is never Pending.
#pragma once

#include <filesystem>
#include <fstream>
#include <iterator>

#include "tile_source.h"

namespace streetkit::v2 {

class DirectoryTileSource : public TileSource {
public:
    explicit DirectoryTileSource(std::filesystem::path root) : root_(std::move(root)) {}

    std::filesystem::path pathOf(Blob kind, const std::string& hash) const { return root_ / streetkit::v2::pathOf(kind, hash); }

    Fetch request(Blob kind, const std::string& hash, std::vector<char>& bytes, std::string* error = nullptr) override {
        if (kind != Blob::Root && !isContentHash(hash)) return fail(error, "not a content hash: " + hash);
        const std::filesystem::path path = pathOf(kind, hash);
        std::ifstream in(path, std::ios::binary);
        if (!in) return fail(error, "cannot open " + path.string());
        bytes.assign(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
        return Fetch::Ready;
    }

private:
    static Fetch fail(std::string* error, const std::string& why) {
        if (error) *error = why;
        return Fetch::Failed;
    }

    std::filesystem::path root_;
};

}  // namespace streetkit::v2

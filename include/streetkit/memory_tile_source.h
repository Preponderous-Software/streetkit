// TileSource over files held in memory, for tests. `delay` makes every file answer Pending that many times first, as a
// download would.
#pragma once

#include <map>
#include <utility>

#include "tile_source.h"

namespace streetkit::v2 {

class MemoryTileSource : public TileSource {
public:
    explicit MemoryTileSource(int delay = 0) : delay_(delay) {}

    void put(Blob kind, const std::string& hash, std::vector<char> bytes) { files_[{kind, hash}] = std::move(bytes); }
    void put(Blob kind, const std::string& hash, const std::string& text) { put(kind, hash, std::vector<char>(text.begin(), text.end())); }

    Fetch request(Blob kind, const std::string& hash, std::vector<char>& bytes, std::string* error = nullptr) override {
        const auto key = std::make_pair(kind, hash);
        auto file = files_.find(key);
        if (file == files_.end()) {
            if (error) *error = "no such file: " + hash;
            return Fetch::Failed;
        }
        if (asked_[key]++ < delay_) return Fetch::Pending;
        bytes = file->second;
        return Fetch::Ready;
    }

private:
    int delay_;
    std::map<std::pair<Blob, std::string>, std::vector<char>> files_;
    std::map<std::pair<Blob, std::string>, int> asked_;
};

}  // namespace streetkit::v2

// TileSource over HTTP: `<base>/manifest2.txt`, `<base>/t/<2 hex>/<hash>.tile`, `<base>/m/...`, `<base>/w/...`. What carries
// the bytes is an HttpTransport, so this file is the same on the desktop and in the browser.
//
// Serve every file under t/, m/ and w/ with `Cache-Control: public, max-age=31536000, immutable`: the name is the hash of
// the bytes, so the file never changes. Serve manifest2.txt with a short lifetime (say `max-age=60`), as it is the one
// file that changes on a rebuild; a stale copy still works, for the files it names stay on the server until they are
// pruned. Gzip or brotli on top of zstd gains nothing and costs time. See docs/TILES-v2.md, Serving.
#pragma once

#include <string>

#include "http_transport.h"
#include "tile_source.h"

namespace streetkit::v2 {

class HttpTileSource : public TileSource {
public:
    // `baseUrl` is the folder that holds manifest2.txt, with or without a trailing slash.
    HttpTileSource(HttpTransport& transport, std::string baseUrl) : transport_(transport), base_(std::move(baseUrl)) {
        while (!base_.empty() && base_.back() == '/') base_.pop_back();
    }

    std::string urlOf(Blob kind, const std::string& hash) const { return base_ + "/" + pathOf(kind, hash); }

    Fetch request(Blob kind, const std::string& hash, std::vector<char>& bytes, std::string* error = nullptr) override {
        if (kind != Blob::Root && !isContentHash(hash)) {
            if (error) *error = "not a content hash: " + hash;
            return Fetch::Failed;
        }
        return transport_.get(urlOf(kind, hash), bytes, error);
    }

private:
    HttpTransport& transport_;
    std::string base_;
};

}  // namespace streetkit::v2

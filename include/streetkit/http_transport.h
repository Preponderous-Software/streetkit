// How bytes are fetched from a URL: the port under HttpTileSource. It has the shape of TileSource, so a transport can be
// anything that downloads asynchronously: the browser's fetch (emscripten_fetch_transport.h), a test's fake, or libcurl on
// a desktop later.
//
// A request is started by the first call for a URL and answers Pending until the response is complete. The call that
// answers Ready hands over the body and forgets the request; asking again starts it again. Failed is final for that
// request (a network error, or any status but 200) and also forgets it.
#pragma once

#include <string>
#include <vector>

#include "tile_source.h"

namespace streetkit::v2 {

class HttpTransport {
public:
    virtual ~HttpTransport() = default;
    virtual Fetch get(const std::string& url, std::vector<char>& body, std::string* error = nullptr) = 0;
};

}  // namespace streetkit::v2

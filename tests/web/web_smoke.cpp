// What the browser build must do that the desktop tests cannot show: the library and the fetch transport build under
// Emscripten, and the zstd decoder works in wasm. Run with node: `node web_smoke.js <a zstd tile file>`.
#include <cstdio>
#include <fstream>
#include <iterator>
#include <string>

#include "emscripten_fetch_transport.h"
#include "http_tile_source.h"
#include "tile.h"

int main(int argc, char** argv) {
    if (argc < 2) {
        std::fprintf(stderr, "usage: web_smoke <tile file>\n");
        return 2;
    }
    std::ifstream in(argv[1], std::ios::binary);
    const std::string bytes((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    streetkit::Tile tile;
    std::string error;
    if (!streetkit::parseTile(reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size(), tile, &error)) {
        std::fprintf(stderr, "web_smoke: %s\n", error.c_str());
        return 1;
    }
    streetkit::v2::EmscriptenFetchTransport transport;   // built, not run: node has no browser fetch
    streetkit::v2::HttpTileSource source(transport, "http://localhost");
    std::printf("web_smoke ok: level %d tile, %zu meshes\n", tile.level, tile.meshes.size());
    return 0;
}

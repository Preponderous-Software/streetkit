// HttpTileSource: the URLs it asks for, Pending while the transport is, and what it refuses.
#include <cstdio>
#include <string>
#include <vector>

#include "http_tile_source.h"

using namespace streetkit::v2;

static int failures = 0;
#define CHECK(c)                                                                \
    do {                                                                        \
        if (!(c)) {                                                             \
            std::fprintf(stderr, "%s:%d: CHECK(%s)\n", __FILE__, __LINE__, #c); \
            ++failures;                                                         \
        }                                                                       \
    } while (0)

namespace {

// Records every URL and answers as told.
class ScriptedTransport : public HttpTransport {
public:
    Fetch answer = Fetch::Ready;
    std::vector<std::string> urls;
    Fetch get(const std::string& url, std::vector<char>& body, std::string* error) override {
        urls.push_back(url);
        if (answer == Fetch::Ready) body = {'o', 'k'};
        if (answer == Fetch::Failed && error) *error = url + ": HTTP 404";
        return answer;
    }
};

const std::string kHash = "0123456789abcdef0123456789abcdef";

void testUrls() {
    ScriptedTransport transport;
    HttpTileSource source(transport, "https://tiles.example/city/");   // a trailing slash is not doubled
    std::vector<char> bytes;
    CHECK(source.request(Blob::Tile, kHash, bytes) == Fetch::Ready && bytes == std::vector<char>({'o', 'k'}));
    CHECK(source.request(Blob::Subtree, kHash, bytes) == Fetch::Ready);
    CHECK(source.request(Blob::World, kHash, bytes) == Fetch::Ready);
    CHECK(source.request(Blob::Root, "", bytes) == Fetch::Ready);
    CHECK(transport.urls.size() == 4);
    CHECK(transport.urls[0] == "https://tiles.example/city/t/01/" + kHash + ".tile");
    CHECK(transport.urls[1] == "https://tiles.example/city/m/01/" + kHash + ".manifest");
    CHECK(transport.urls[2] == "https://tiles.example/city/w/01/" + kHash + ".world");
    CHECK(transport.urls[3] == "https://tiles.example/city/manifest2.txt");
}

void testPendingAndFailedPassThrough() {
    ScriptedTransport transport;
    HttpTileSource source(transport, "http://localhost:8000");
    std::vector<char> bytes;
    std::string error;
    transport.answer = Fetch::Pending;
    CHECK(source.request(Blob::Tile, kHash, bytes, &error) == Fetch::Pending);
    transport.answer = Fetch::Failed;
    CHECK(source.request(Blob::Tile, kHash, bytes, &error) == Fetch::Failed && error.find("404") != std::string::npos);
}

// A name that is not a hash is never turned into a URL: it could climb out of the folder, or ask for another file.
void testNamesThatAreNotHashesAreRefused() {
    ScriptedTransport transport;
    HttpTileSource source(transport, "http://localhost");
    std::vector<char> bytes;
    std::string error;
    for (const char* bad : {"", "../../etc/passwd", "0123456789ABCDEF0123456789ABCDEF", "0123456789abcdef"})
        CHECK(source.request(Blob::Tile, bad, bytes, &error) == Fetch::Failed);
    CHECK(transport.urls.empty());
}

}  // namespace

int main() {
    testUrls();
    testPendingAndFailedPassThrough();
    testNamesThatAreNotHashesAreRefused();
    if (failures) {
        std::fprintf(stderr, "%d failures\n", failures);
        return 1;
    }
    std::puts("http_tile_source ok");
    return 0;
}

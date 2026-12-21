#include "streetkit/zstd_frame.h"

#include <cstring>

#ifdef STREETKIT_WITH_ZSTD
#include <zstd.h>
#endif

namespace streetkit {

bool isZstdFrame(const uint8_t* data, size_t size) {
    static const uint8_t kMagic[4] = {0x28, 0xb5, 0x2f, 0xfd};
    return size >= 4 && std::memcmp(data, kMagic, 4) == 0;
}

bool unpackStored(const uint8_t* data, size_t size, std::vector<uint8_t>& out, size_t maxBytes, std::string* error) {
    if (isZstdFrame(data, size)) return decompressZstd(data, size, out, maxBytes, error);
    out.assign(data, data + size);
    return true;
}

#ifdef STREETKIT_WITH_ZSTD

bool decompressZstd(const uint8_t* data, size_t size, std::vector<uint8_t>& out, size_t maxBytes, std::string* error) {
    auto fail = [&](const std::string& why) {
        if (error) *error = why;
        return false;
    };
    const unsigned long long expected = ZSTD_getFrameContentSize(data, size);
    if (expected == ZSTD_CONTENTSIZE_ERROR) return fail("not a zstd frame");
    if (expected == ZSTD_CONTENTSIZE_UNKNOWN) return fail("zstd frame without a content size");
    if (expected > maxBytes) return fail("zstd frame is too large");
    out.resize(static_cast<size_t>(expected));
    const size_t got = ZSTD_decompress(out.data(), out.size(), data, size);
    if (ZSTD_isError(got)) return fail(std::string("zstd: ") + ZSTD_getErrorName(got));
    if (got != out.size()) return fail("zstd frame is shorter than it says");
    return true;
}

#else

bool decompressZstd(const uint8_t*, size_t, std::vector<uint8_t>&, size_t, std::string* error) {
    if (error) *error = "this build of streetkit has no zstd (STREETKIT_WITH_ZSTD is off)";
    return false;
}

#endif

}  // namespace streetkit

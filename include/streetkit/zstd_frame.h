// Whole-file zstd, as format v2 stores its tiles and world file when the root manifest says `compression zstd`. The one
// place the decoder is used, so a build without it (STREETKIT_WITH_ZSTD off) still reads uncompressed sets.
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace streetkit {

// True when the bytes start with the zstd frame magic (a format v2 tile starts with "SKTILE02" instead).
bool isZstdFrame(const uint8_t* data, size_t size);

// Decompresses one frame whose header records the content size, as the Python writer's does. False, with the reason in
// `error`, for a frame that is damaged, has no size, or would be larger than `maxBytes`.
bool decompressZstd(const uint8_t* data, size_t size, std::vector<uint8_t>& out, size_t maxBytes, std::string* error);

// The bytes of a stored file: decompressed when it is a zstd frame, else copied as they are. The reader of every file a set
// may compress (tiles, the world file) starts here, so the manifest's `compression` line needs no consulting.
bool unpackStored(const uint8_t* data, size_t size, std::vector<uint8_t>& out, size_t maxBytes, std::string* error);

}  // namespace streetkit

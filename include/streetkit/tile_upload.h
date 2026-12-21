// One tile on its way into Strata, a piece at a time: its ground in bands of rows (terrain_mesh.h), then each of its
// meshes (buildings, roads, paths, and in format v2 the skirt). A piece is a few milliseconds, so a frame can stop between
// two of them and go on in the next. Used by StreamV2.
#pragma once

#include <cstring>
#include <vector>

#include "strata/strata.h"
#include "terrain_mesh.h"
#include "tile.h"

namespace streetkit {

// Strata says so in its last error when its meshes are all used (the host may have some the stream does not count).
inline bool strataMeshLimitReached() { return std::strstr(strata_last_error(), "STRATA_MAX_MESHES") != nullptr; }

class TileUpload {
public:
    enum class Step { More, Done, Full, Failed };   // Full: Strata has no mesh left; nothing is wrong with the tile

    // `ox`, `oz`: where the tile's north-west corner is in the world. `linear` maps an sRGB byte to linear light.
    TileUpload(Tile tile, float ox, float oz, int terrainBands, const float* linear)
        : tile_(std::move(tile)), ox_(ox), oz_(oz), rows_(terrainBandRows(tile_.samples, terrainBands)), linear_(linear) {}

    // Meshes the whole tile takes in Strata.
    int meshesNeeded() const { return static_cast<int>(rows_.size()) - 1 + static_cast<int>(tile_.meshes.size()); }
    const Tile& tile() const { return tile_; }
    Tile takeTile() { return std::move(tile_); }
    // Strata's ids for what is uploaded so far, in the order uploaded.
    const std::vector<uint32_t>& ids() const { return ids_; }

    // Uploads the next piece.
    Step step(StrataEngine* engine) {
        if (band_ + 1 < rows_.size()) {
            const TerrainData d = buildTerrainBand(tile_, linear_, ox_, oz_, rows_[band_], rows_[band_ + 1]);
            ++band_;
            return upload(engine, d.pos, d.nrm, d.col, d.idx);
        }
        if (mesh_ < tile_.meshes.size()) return uploadMesh(engine, tile_.meshes[mesh_++]);
        return Step::Done;
    }

    bool done() const { return band_ + 1 >= rows_.size() && mesh_ >= tile_.meshes.size(); }

private:
    Step uploadMesh(StrataEngine* engine, const TileMesh& m) {
        const size_t count = m.positions.size() / 3;
        pos_.assign(m.positions.begin(), m.positions.end());
        nrm_.resize(count * 3);
        col_.resize(count * 3);
        for (size_t i = 0; i < count; ++i) {
            pos_[i * 3] += ox_;
            pos_[i * 3 + 2] += oz_;
            for (size_t c = 0; c < 3; ++c) {
                nrm_[i * 3 + c] = static_cast<float>(m.normals[i * 4 + c]) / 127.0f;
                col_[i * 3 + c] = linear_[m.colors[i * 4 + c]];
            }
        }
        return upload(engine, pos_, nrm_, col_, m.indices);
    }

    Step upload(StrataEngine* engine, const std::vector<float>& pos, const std::vector<float>& nrm, const std::vector<float>& col,
                const std::vector<uint32_t>& idx) {
        StrataMesh mesh{};
        mesh.positions = pos.data();
        mesh.normals = nrm.data();
        mesh.colors = col.data();
        mesh.indices = idx.data();
        mesh.vertex_count = static_cast<int32_t>(pos.size() / 3);
        mesh.index_count = static_cast<int32_t>(idx.size());
        uint32_t id = 0;
        const StrataStatus status = strata_add_mesh(engine, &mesh, &id);
        if (status != STRATA_OK) return strataMeshLimitReached() ? Step::Full : Step::Failed;
        ids_.push_back(id);
        return done() ? Step::Done : Step::More;
    }

    Tile tile_;
    float ox_, oz_;
    std::vector<int> rows_;
    const float* linear_;
    size_t band_ = 0, mesh_ = 0;
    std::vector<uint32_t> ids_;
    std::vector<float> pos_, nrm_, col_;
};

}  // namespace streetkit

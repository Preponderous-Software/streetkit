// The tiles in memory and on the GPU, shared by the desktop viewer and the browser page.
#pragma once

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <functional>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "mesh_budget.h"
#include "night.h"
#include "streaming.h"
#include "strata/strata.h"
#include "terrain_mesh.h"
#include "tile.h"
#include "walker.h"

namespace streetkit {

using Clock = std::chrono::steady_clock;
inline double msSince(Clock::time_point from) { return std::chrono::duration<double, std::milli>(Clock::now() - from).count(); }

// Where a tile comes from: a file on the desktop, a download in a browser. Pending means not yet: the
// stream asks again on a later update.
enum class TileFetch { Ready, Pending, Failed };
using TileSource = std::function<TileFetch(TileKey, Tile&, std::string*)>;

inline bool check(StrataStatus s, const char* what) {
    if (s == STRATA_OK) return true;
    std::fprintf(stderr, "streetkit: %s: %s (%s)\n", what, strata_status_string(s), strata_last_error());
    return false;
}

inline float linearOf(uint8_t srgb) { return std::pow(static_cast<float>(srgb) / 255.0f, 2.2f); }

// The tiles in memory and on the GPU. World x, z are metres from the north-west corner of the start tile.
class Stream {
public:
    Stream(StrataEngine* engine, const Manifest& m, TileKey origin, StreamConfig c, TileSource source)
        : engine_(engine), m_(m), origin_(origin), config_(c), source_(std::move(source)) {
        for (int i = 0; i < 256; ++i) linear_[i] = linearOf(static_cast<uint8_t>(i));
        planView();
        for (const Lamp& l : placeLamps(m_.streets)) {  // roads run on past the map's edge
            const double tile = m_.tileSize;
            if (m_.has({static_cast<int>(std::floor(l.east / tile)), static_cast<int>(std::floor(l.north / tile))})) lamps_.push_back(l);
        }
    }

    float offsetX(TileKey k) const { return static_cast<float>(k.ix - origin_.ix) * m_.tileSize; }
    float offsetZ(TileKey k) const { return static_cast<float>(origin_.iy - k.iy) * m_.tileSize; }
    double east(float x) const { return origin_.ix * static_cast<double>(m_.tileSize) + x; }
    double north(float z) const { return (origin_.iy + 1) * static_cast<double>(m_.tileSize) - z; }
    TileKey keyAt(float x, float z) const {
        return {static_cast<int>(std::floor(east(x) / m_.tileSize)), static_cast<int>(std::floor(north(z) / m_.tileSize))};
    }

    // Applies the plan for a position, starting at most maxLoads tiles. A tile is uploaded in steps (the terrain, each
    // building, the night meshes), and an update stops starting steps once it has spent `budgetMs` (negative: the
    // config's uploadBudgetMs; 0: no limit, so a tile is whole when update returns). The tile in progress is not in
    // the stream until its last step: nothing walks on, collides with or draws half of it, and waiting() still counts it.
    bool update(float x, float z, int maxLoads, double budgetMs = -1) {
        if (budgetMs < 0) budgetMs = config_.uploadBudgetMs;
        const auto begun = Clock::now();
        std::set<TileKey> loaded;
        for (const auto& t : tiles_) loaded.insert(t.first);
        const StreamPlan plan =
            planStreaming(m_.tiles, loaded, east(x), north(z), m_.tileSize, config_);
        for (const TileKey& k : plan.unload) drop(k);
        if (pending_ && std::find(plan.load.begin(), plan.load.end(), pending_->key) == plan.load.end()) abandon();
        int count = 0;
        waiting_ = static_cast<int>(plan.load.size());
        auto spent = [&] { return budgetMs > 0 && msSince(begun) >= budgetMs; };
        bool stopped = false, worked = false;   // worked: a step ran in this update, so the budget may end it
        auto work = [&](const TileKey& k) {
            worked = true;
            const TileFetch got = load(k, [&] { return spent(); });
            if (got == TileFetch::Failed) return false;
            if (got == TileFetch::Ready) {
                ++count;
                --waiting_;
            } else if (pending_) {
                stopped = true;   // out of time part way through a tile
            }
            return true;
        };
        if (pending_ && !work(pending_->key)) return false;   // finish what was started first, whatever maxLoads (it only limits new ones)
        for (const TileKey& k : plan.load) {
            if (count >= maxLoads || stopped || blocked_) break;   // blocked: no room for the next tile until one unloads
            if (tiles_.count(k) != 0) continue;   // the one just finished
            if (worked && spent()) break;   // planning and unloading may use the whole budget: a tile still gets its first step
            if (!work(k)) return false;
        }
        return true;
    }

    // After the GPU was lost: everything on it is gone, so the tiles are fetched and uploaded again.
    void restart(StrataEngine* engine) {
        engine_ = engine;
        tiles_.clear();
        pending_.reset();
        solids_ = Solids{};
        trees_.clear();
        meshCount_ = 0;
        blocked_ = refused_ = false;
        poolTexture_ = windowTexture_ = 0;
        if (overview_) showOverview(*overview_);   // nothing survives a lost context, the terrain included
    }

    // Draws an area's overview under the tiles as Strata's terrain, and lets ground and flight reach over it.
    // The overview must outlive the stream. Returns false when Strata refuses it.
    bool showOverview(const Overview& o) {
        overview_ = &o;
        if (o.empty()) return true;
        // Strata lays samples along +x then +z, which is how the file runs: from the north-west, rows to the south.
        std::vector<float> colors(o.colors.size());
        for (size_t i = 0; i < colors.size(); ++i) colors[i] = linear_[o.colors[i]];
        StrataTerrainTile tile{};
        tile.origin[0] = static_cast<float>(o.east - origin_.ix * static_cast<double>(m_.tileSize));
        tile.origin[2] = static_cast<float>((origin_.iy + 1) * static_cast<double>(m_.tileSize) - o.north);
        tile.cell_size = o.cell;
        tile.samples_x = o.cols;
        tile.samples_z = o.rows;
        tile.heights = o.heights.data();
        tile.colors = colors.data();
        return check(strata_set_terrain(engine_, &tile), "overview");
    }
    // Flight goes wherever there is land to see, which with an overview is further than the tiles in memory.
    bool flyable(float x, float z) const { return walkable(x, z) || (overview_ && overview_->covers(east(x), north(z))); }
    void setLoadRadius(float radius) {
        config_.loadRadius = radius;
        config_.unloadRadius = radius + 200;
        planView();
        blocked_ = false;   // a shorter view may have room again
    }

    bool walkable(float x, float z) const { return tiles_.count(keyAt(x, z)) != 0; }
    float groundAt(float x, float z) const {
        const TileKey k = keyAt(x, z);
        const auto t = tiles_.find(k);
        if (t == tiles_.end()) return overview_ && !overview_->empty() ? overview_->heightAt(east(x), north(z)) : 0;
        return t->second.tile.heightAt(x - offsetX(k), z - offsetZ(k));
    }
    const Solids& solids() const { return solids_; }
    const std::vector<StrataRenderItem>& trees() const { return trees_; }
    // The trees within `reach` metres of (x, z): all of them is tens of thousands, and far ones are a few pixels.
    const std::vector<StrataRenderItem>& treesNear(float x, float z, float reach) {
        nearItems(trees_, x, z, kTreesFull, reach, near_);
        return near_;
    }
    const std::vector<Lamp>& lamps() const { return lamps_; }

    // How far the lamps' pools and the windows have come on, 0 by day to 1. They are meshes kept with the tile and
    // the alpha of their textures fades them, so this is a small upload through the dusk and nothing otherwise. By day
    // they are moved out of sight as well: invisible pixels are still paid for.
    bool setNightLevel(float level) {
        const int step = static_cast<int>(std::lround(std::clamp(level, 0.0f, 1.0f) * kNightSteps));
        if (step == nightStep_) return true;
        const bool turned = (step > 0) != (nightStep_ > 0);
        nightStep_ = step;
        if (turned)
            for (const auto& entry : tiles_)
                for (uint32_t id : entry.second.night) moveNight(id);
        return !poolTexture_ || writeNightTextures(false);
    }
    int meshes() const { return meshCount_; }
    int tileMeshes(TileKey k) const { const auto t = tiles_.find(k); return t == tiles_.end() ? 0 : static_cast<int>(t->second.ids.size()); }
    // The pieces each new tile's ground is cut into: as many as were asked for (StreamConfig::terrainBands) that the tiles
    // of the view leave room for. It depends on the view alone, so it is the same for every tile and does not change as
    // the walker moves; it changes only with the view radius, and tiles already in keep the cut they came in with.
    int bandsInView() const { return viewBands_; }
    int tilesInViewMax() const { return viewTiles_; }
    // True while a tile is waiting for room: Strata's meshes are used up (or nearly) by the tiles held, whatever the plan
    // allowed for. Loading goes on when a tile unloads. What is held keeps drawing.
    bool meshLimitReached() const { return blocked_; }
    int peakMeshes() const { return peakMeshes_; }
    int tileCount() const { return static_cast<int>(tiles_.size()); }
    int waiting() const { return waiting_; }
    float viewRadius() const { return config_.loadRadius; }
    bool overTile(float x, float z) const { const TileKey k = keyAt(x, z); return std::find(m_.tiles.begin(), m_.tiles.end(), k) != m_.tiles.end(); }
    int loads() const { return loads_; }
    int unloads() const { return unloads_; }
    double readMs() const { return readMs_; }
    double uploadMs() const { return uploadMs_; }
    // The most one update spent on tile work (the read and every step it ran): what a frame can be made to wait.
    double worstLoadMs() const { return worstLoadMs_; }
    double worstStepMs() const { return worstStepMs_; }   // the longest single step: the least a budget can promise
    bool loading() const { return pending_.has_value(); }
    // Where uploading time went, summed over every tile, in milliseconds.
    struct StageTimes { double terrain = 0, meshes = 0, solids = 0, night = 0, trees = 0, finish = 0; };
    const StageTimes& stageTimes() const { return times_; }

private:
    struct Loaded {
        Tile tile;
        std::vector<uint32_t> ids, night;  // every mesh, and those that are only for the dark
        size_t treeBegin = 0, treeCount = 0;   // its range of Stream::trees_
    };

    // Strata says so when its meshes are all used (the host may have some the stream does not count).
    static bool isMeshLimit() { return std::strstr(strata_last_error(), "STRATA_MAX_MESHES") != nullptr; }

    bool add(const StrataMesh& mesh, Loaded& l) {
        uint32_t id = 0;
        const StrataStatus st = strata_add_mesh(engine_, &mesh, &id);
        if (st != STRATA_OK) {
            refused_ = isMeshLimit();
            if (!refused_) check(st, "mesh");
            return false;
        }
        l.ids.push_back(id);
        ++meshCount_;
        peakMeshes_ = std::max(peakMeshes_, meshCount_);
        return true;
    }

    bool addTerrain(const TerrainData& d, Loaded& l) {
        StrataMesh mesh{};
        mesh.positions = d.pos.data();
        mesh.normals = d.nrm.data();
        mesh.colors = d.col.data();
        mesh.indices = d.idx.data();
        mesh.vertex_count = static_cast<int32_t>(d.pos.size() / 3);
        mesh.index_count = static_cast<int32_t>(d.idx.size());
        return add(mesh, l);
    }

    static constexpr int kNightSteps = 64, kPoolTexels = 32;
    static constexpr float kPoolStrength = 0.5f;

    // Both textures are alpha over white, and the meshes' colours supply the warmth.
    bool writeNightTextures(bool create) {
        const float level = static_cast<float>(nightStep_) / kNightSteps;
        std::vector<uint8_t> pool(kPoolTexels * kPoolTexels * 4, 255), windows(kWindowStages * 4, 255);
        for (int y = 0; y < kPoolTexels; ++y) {
            for (int x = 0; x < kPoolTexels; ++x) {
                const float u = (static_cast<float>(x) + 0.5f) / kPoolTexels * 2 - 1, v = (static_cast<float>(y) + 0.5f) / kPoolTexels * 2 - 1;
                pool[static_cast<size_t>(y * kPoolTexels + x) * 4 + 3] = static_cast<uint8_t>(255 * poolShape(std::hypot(u, v)) * kPoolStrength * level);
            }
        }
        for (int i = 0; i < kWindowStages; ++i) windows[static_cast<size_t>(i) * 4 + 3] = static_cast<uint8_t>(255 * windowStageLevel(i, level));
        if (create)
            return check(strata_create_texture_rgba8(engine_, kPoolTexels, kPoolTexels, pool.data(), STRATA_TEXTURE_CLAMP_U | STRATA_TEXTURE_CLAMP_V, &poolTexture_), "pool texture") &&
                   check(strata_create_texture_rgba8(engine_, kWindowStages, 1, windows.data(), STRATA_TEXTURE_NEAREST, &windowTexture_), "window texture");
        return check(strata_update_texture_rgba8(engine_, poolTexture_, 0, 0, kPoolTexels, kPoolTexels, pool.data()), "pool texture") &&
               check(strata_update_texture_rgba8(engine_, windowTexture_, 0, 0, kWindowStages, 1, windows.data()), "window texture");
    }

    void moveNight(uint32_t id) {
        const float away[16] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, -100000, 0, 1};
        check(strata_set_mesh_transform(engine_, id, nightStep_ > 0 ? nullptr : away), "night mesh");
    }

    bool addGlow(const GlowMesh& g, uint32_t texture, Loaded& l) {
        if (g.empty()) return true;
        StrataTexturedMesh mesh{};
        mesh.mesh.positions = g.positions.data();
        mesh.mesh.normals = g.normals.data();
        mesh.mesh.colors = g.colors.data();
        mesh.mesh.indices = g.indices.data();
        mesh.mesh.vertex_count = static_cast<int32_t>(g.vertices());
        mesh.mesh.index_count = static_cast<int32_t>(g.indices.size());
        mesh.mesh.color[0] = mesh.mesh.color[1] = mesh.mesh.color[2] = mesh.mesh.color[3] = 1;
        mesh.uvs = g.uvs.data();
        mesh.texture = texture;
        mesh.flags = STRATA_MESH_UNLIT | STRATA_MESH_TRANSLUCENT;
        uint32_t id = 0;
        const StrataStatus st = strata_add_textured_mesh(engine_, &mesh, &id);
        if (st != STRATA_OK) {
            refused_ = isMeshLimit();
            if (!refused_) check(st, "night mesh");
            return false;
        }
        l.ids.push_back(id);
        l.night.push_back(id);
        if (nightStep_ == 0) moveNight(id);
        ++meshCount_;
        peakMeshes_ = std::max(peakMeshes_, meshCount_);
        return true;
    }

    // A tile's lit windows and lamp pools, while its buildings are still in memory. The four meshes of every tile still
    // to come fit Strata's limit first, so on a map too big to hold in six meshes a tile, the nearest tiles get these.
    void planView() {
        viewTiles_ = tilesInView(config_.loadRadius, config_.unloadRadius, m_.tileSize, static_cast<int>(m_.tiles.size()), config_.maxTiles);
        viewBands_ = terrainBandsFor(config_.terrainBands, viewTiles_, STRATA_MAX_MESHES, config_.reservedMeshes);
    }

    // The meshes the tiles of the view still to come will take, each with the ground cut as planned.
    int meshesToCome() const { return std::max(0, viewTiles_ - tileCount() - 1) * (kBudgetOtherMeshes + viewBands_); }

    bool nightFits() const {
        return meshCount_ + kBudgetNightMeshes + meshesToCome() + config_.reservedMeshes <= STRATA_MAX_MESHES;
    }

    bool addPools(Loaded& l, TileKey k, float ox, float oz) {
        GlowMesh pools;
        const float size = m_.tileSize;
        auto ground = [&](float x, float z) { return l.tile.heightAt(std::clamp(x - ox, 0.0f, size), std::clamp(z - oz, 0.0f, size)); };
        for (const Lamp& lamp : lamps_) {
            const float x = static_cast<float>(lamp.east - east(0)), z = static_cast<float>(north(0) - lamp.north);
            if (keyAt(x, z) == k && !solids_.inside(x, z)) addPool(pools, x, z, ground);
        }
        return addGlow(pools, poolTexture_, l);
    }

    // One tile on its way in. Its steps run in order: the terrain, each building mesh, the solids, each building's lit
    // windows, the lamp pools, and then it is let in.
    struct Pending {
        TileKey key;
        Loaded l;
        float ox = 0, oz = 0;
        enum Stage { Terrain, TerrainUpload, Meshes, Solids, Windows, Pools, Finish } stage = Terrain;
        size_t next = 0;
        bool night = false;
        TerrainData terrain;   // between its two steps
        std::vector<int> rows; // the vertex rows the terrain bands are cut at
        size_t band = 0;       // the band in progress
        size_t tri = 0;        // the next triangle of a big building mesh sent in pieces
    };

    // The terrain in Strata's layout, a band of rows at a time (terrain_mesh.h): building a band and handing it over
    // are separate steps, each a few milliseconds.
    TerrainData buildTerrain(const Pending& p) const {
        return buildTerrainBand(p.l.tile, linear_, p.ox, p.oz, p.rows[p.band], p.rows[p.band + 1]);
    }

    // Converts one building mesh to Strata's layout and uploads it.
    bool addBuilding(const TileMesh& m, float ox, float oz, Loaded& l) {
        const size_t count = m.positions.size() / 3;
        std::vector<float>& pos = scratchPos_;
        std::vector<float>& nrm = scratchNrm_;
        std::vector<float>& col = scratchCol_;
        pos.assign(m.positions.begin(), m.positions.end());
        nrm.resize(count * 3);
        col.resize(count * 3);
        for (size_t i = 0; i < count; ++i) {
            pos[i * 3] += ox;
            pos[i * 3 + 2] += oz;
            for (size_t c = 0; c < 3; ++c) {
                nrm[i * 3 + c] = static_cast<float>(m.normals[i * 4 + c]) / 127.0f;
                col[i * 3 + c] = linear_[m.colors[i * 4 + c]];
            }
        }
        StrataMesh mesh{};
        mesh.positions = pos.data();
        mesh.normals = nrm.data();
        mesh.colors = col.data();
        mesh.indices = m.indices.data();
        mesh.vertex_count = static_cast<int32_t>(count);
        mesh.index_count = static_cast<int32_t>(m.indices.size());
        return add(mesh, l);
    }

    // Uploads the next mesh of the tile, or the next piece of it when it is big and there are meshes to spare.
    bool addBuildingPiece(Pending& p) {
        const TileMesh& m = p.l.tile.meshes[p.next];
        const size_t triangles = m.indices.size() / 3, piece = static_cast<size_t>(std::max(0, config_.meshChunkTriangles));
        if (p.tri == 0 && (piece == 0 || triangles <= piece || !roomFor(static_cast<int>((triangles + piece - 1) / piece) - 1))) {
            ++p.next;
            return addBuilding(m, p.ox, p.oz, p.l);   // whole
        }
        const TileMesh part = meshChunk(m, p.tri, piece, remap_);
        p.tri += piece;
        if (p.tri >= triangles) ++p.next, p.tri = 0;
        return addBuilding(part, p.ox, p.oz, p.l);
    }

    // Whether `extra` more meshes than a tile usually has fit, with every tile still to come given its share.
    bool roomFor(int extra) const {
        const int night = kBudgetNightMeshes * std::max(1, kBudgetNightTiles - tileCount());   // the nearest tiles' lights come before spare pieces
        return meshCount_ + extra + night + meshesToCome() + config_.reservedMeshes <= STRATA_MAX_MESHES;
    }

    // Does the next step of the tile in progress. Returns false when Strata refuses something.
    bool step(Pending& p) {
        const auto t0 = Clock::now();
        double* spent = &times_.meshes;
        bool ok = true;
        switch (p.stage) {
        case Pending::Terrain:
            spent = &times_.terrain;
            p.terrain = buildTerrain(p);
            p.stage = Pending::TerrainUpload;
            break;
        case Pending::TerrainUpload:
            spent = &times_.terrain;
            ok = addTerrain(p.terrain, p.l);
            p.terrain = TerrainData{};
            if (++p.band + 1 < p.rows.size()) p.stage = Pending::Terrain;   // the next band
            else p.stage = p.l.tile.meshes.empty() ? Pending::Solids : Pending::Meshes;
            break;
        case Pending::Meshes:
            ok = addBuildingPiece(p);
            if (p.next >= p.l.tile.meshes.size()) p.stage = Pending::Solids, p.next = 0;
            break;
        case Pending::Solids:
            spent = &times_.solids;
            solids_.add(p.l.tile, p.ox, p.oz);
            p.night = nightFits();
            p.stage = p.night ? Pending::Windows : Pending::Finish;
            if (p.night && !poolTexture_) ok = writeNightTextures(true);
            break;
        case Pending::Windows: {
            spent = &times_.night;
            while (p.next < p.l.tile.meshes.size() && p.l.tile.meshes[p.next].kind != 0) ++p.next;   // the next building
            if (p.next < p.l.tile.meshes.size()) {
                const TileMesh& m = p.l.tile.meshes[p.next++];
                ok = addGlow(litWindows(m, p.ox, p.oz), windowTexture_, p.l);
            }
            if (p.next >= p.l.tile.meshes.size()) p.stage = Pending::Pools;
            break;
        }
        case Pending::Pools:
            spent = &times_.night;
            ok = addPools(p.l, p.key, p.ox, p.oz);
            p.stage = Pending::Finish;
            break;
        case Pending::Finish:
            finish(p);
            spent = &times_.finish;
            break;
        }
        *spent += msSince(t0);
        return ok;
    }

    void finish(Pending& p) {
        // The GPU has these now; heights, outlines and trees are what stays useful.
        std::vector<TileMesh>().swap(p.l.tile.meshes);
        std::vector<uint8_t>().swap(p.l.tile.colors);
        std::vector<Footprint>().swap(p.l.tile.footprints);
        for (uint32_t id : p.l.night) moveNight(id);   // the dusk may have come while it was on its way
        const TileKey k = p.key;
        Loaded& in = tiles_[k] = std::move(p.l);
        addTrees(k, in);
    }

    // Undoes a tile that was left part way, because the walker turned away from it.
    void abandon() {
        for (uint32_t id : pending_->l.ids) {
            check(strata_remove_mesh(engine_, id), "remove mesh");
            --meshCount_;
        }
        if (pending_->stage > Pending::Solids) solids_.remove(pending_->key);
        pending_.reset();
        blocked_ = false;
    }

    // Reads a tile (or carries on with the one begun) and runs its steps until it is in or `spent` says to stop.
    TileFetch load(TileKey k, const std::function<bool()>& spent) {
        if (!pending_) {
            const auto t0 = Clock::now();
            Pending p;
            p.key = k;
            std::string err;
            const TileFetch got = source_(k, p.l.tile, &err);
            if (got == TileFetch::Failed) std::fprintf(stderr, "streetkit: %s\n", err.c_str());
            if (got != TileFetch::Ready) return got;
            readMs_ += msSince(t0);
            sliceMs_ += msSince(t0);
            // The ground is cut as the view plans, or coarser if the tiles held already take more than planned; when not even
            // one piece and the buildings fit, the tile waits for a tile to unload rather than fail half way.
            const int room = STRATA_MAX_MESHES - config_.reservedMeshes - meshCount_ - static_cast<int>(p.l.tile.meshes.size());
            if (room < 1) {
                blocked_ = true;
                return TileFetch::Pending;
            }
            p.rows = terrainBandRows(p.l.tile.samples, std::min(viewBands_, room));
            p.ox = offsetX(k);
            p.oz = offsetZ(k);
            pending_ = std::move(p);
        }
        for (;;) {
            const auto t0 = Clock::now();
            const bool last = pending_->stage == Pending::Finish;
            if (!step(*pending_)) {
                if (refused_) {   // no mesh left, the host's own taking some: undo the tile and wait for room
                    refused_ = false;
                    abandon();
                    blocked_ = true;
                    return TileFetch::Pending;
                }
                pending_.reset();   // what it uploaded stays counted; a refused mesh ends the run anyway
                return TileFetch::Failed;
            }
            const double ms = msSince(t0);
            uploadMs_ += ms;
            sliceMs_ += ms;
            worstStepMs_ = std::max(worstStepMs_, ms);
            if (last) {
                pending_.reset();
                ++loads_;
                worstLoadMs_ = std::max(worstLoadMs_, sliceMs_);
                sliceMs_ = 0;
                return TileFetch::Ready;
            }
            if (spent()) {
                worstLoadMs_ = std::max(worstLoadMs_, sliceMs_);
                sliceMs_ = 0;
                return TileFetch::Pending;
            }
        }
    }

    void drop(TileKey k) {
        const auto t = tiles_.find(k);
        if (t == tiles_.end()) return;
        for (uint32_t id : t->second.ids) {
            check(strata_remove_mesh(engine_, id), "remove mesh");
            --meshCount_;
        }
        solids_.remove(k);
        removeTrees(t->second);
        tiles_.erase(t);
        ++unloads_;
        blocked_ = false;   // there is room again
    }

    // A tile's trees are kept as the items they draw as, one range of trees_ a tile, in the order the tiles came in.
    void addTrees(TileKey k, Loaded& l) {
        const auto t0 = Clock::now();
        const float ox = offsetX(k), oz = offsetZ(k);
        l.treeBegin = trees_.size();
        trees_.reserve(trees_.size() + l.tile.trees.size() * 2);
        for (const Tree& t : l.tile.trees) {
            const float trunk = t.height * 0.45f, crown = t.height * 0.7f;
            trees_.push_back({STRATA_PRIMITIVE_CYLINDER, {t.x + ox, t.y + trunk * 0.5f, t.z + oz},
                              {kTrunkRadius, trunk * 0.5f, kTrunkRadius}, {0.105f, 0.065f, 0.034f, 1}});
            trees_.push_back({STRATA_PRIMITIVE_SPHERE, {t.x + ox, t.y + t.height - crown * 0.5f, t.z + oz},
                              {t.crown * 2, crown, t.crown * 2}, {t.r, t.g, t.b, 1}});   // a sphere is 1 across
        }
        l.treeCount = trees_.size() - l.treeBegin;
        times_.trees += msSince(t0);
    }

    void removeTrees(const Loaded& l) {
        const auto t0 = Clock::now();
        trees_.erase(trees_.begin() + static_cast<std::ptrdiff_t>(l.treeBegin), trees_.begin() + static_cast<std::ptrdiff_t>(l.treeBegin + l.treeCount));
        for (auto& entry : tiles_)
            if (entry.second.treeBegin > l.treeBegin) entry.second.treeBegin -= l.treeCount;
        times_.trees += msSince(t0);
    }

    StrataEngine* engine_;
    const Manifest& m_;
    TileKey origin_;
    StreamConfig config_;
    TileSource source_;
    float linear_[256];
    std::map<TileKey, Loaded> tiles_;
    Solids solids_;
    std::vector<StrataRenderItem> trees_, near_;
    std::vector<Lamp> lamps_;
    uint32_t poolTexture_ = 0, windowTexture_ = 0;
    const Overview* overview_ = nullptr;
    int nightStep_ = 0;
    int viewBands_ = 1, viewTiles_ = 1;   // the plan for the view (see planView)
    bool blocked_ = false, refused_ = false;   // a tile waits for room; Strata just refused a mesh for want of room
    int waiting_ = 0, meshCount_ = 0, peakMeshes_ = 0, loads_ = 0, unloads_ = 0;
    double readMs_ = 0, uploadMs_ = 0, worstLoadMs_ = 0, worstStepMs_ = 0, sliceMs_ = 0;
    StageTimes times_;
    std::optional<Pending> pending_;
    std::vector<uint32_t> remap_;
    std::vector<float> scratchPos_, scratchNrm_, scratchCol_;
};


}  // namespace streetkit

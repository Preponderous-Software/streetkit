// The tiles of a format v2 set (docs/TILES-v2.md) in memory and on the GPU, coarse to fine: the sibling of Stream
// (tile_stream.h, format v1) for a whole city or more. Where Stream loads the tiles within a radius, this draws what
// planLod (lod.h) says the camera needs: the top tile first, then finer ones as the camera comes near, the coarse tile
// staying drawn until all of its children are in, so a view has no holes.
//
// A game calls update() every frame with the camera. It fetches what the plan asks for through a TileSource (a directory,
// or HTTP in the browser), parses and uploads one tile at a time inside a time budget, shows the tiles the plan draws and
// hides or drops the rest. World x, z are metres from the north-west corner of the origin tile, as in Stream.
//
// Not yet here: the night meshes (lit windows, lamp pools), which Stream makes for the nearest tiles.
#pragma once

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "lod.h"
#include "manifest_v2.h"
#include "mesh_budget.h"
#include "strata/strata.h"
#include "tile.h"
#include "tile_source.h"
#include "tile_upload.h"
#include "walker.h"

namespace streetkit {

struct LodStreamConfig {
    double sseThresholdPx = 16;        // a tile is refined while its error would show as more than this many pixels
    double verticalFov = 1.0471975512; // radians; setLens() follows the window
    double viewportHeightPx = 1080;
    int maxTiles = 256;                // drawn at once, at most; Strata's meshes usually allow fewer (see mesh_budget.h)
    int terrainBands = 1;              // meshes a tile's ground is cut into
    int reservedMeshes = 8;            // of Strata's, kept for the host
    int maxRequests = 8;               // tiles being downloaded or waiting to be uploaded, at most
    double uploadBudgetMs = 0;         // milliseconds of upload one update() may spend, in steps of one mesh; 0 = no limit
};

class StreamV2 {
public:
    // The tiles that may be in flight beyond the drawn ones: when a tile is replaced by its four children, both are in
    // Strata at once. Room for this many tiles is kept out of what the plan may draw.
    static constexpr int kTransitionTiles = 8;

    StreamV2(StrataEngine* engine, const v2::RootManifest& root, TileKey origin, LodStreamConfig config, v2::TileSource& source)
        : engine_(engine), root_(root), tree_(root), origin_(origin), config_(config), source_(source) {
        for (int i = 0; i < 256; ++i) linear_[i] = std::pow(static_cast<float>(i) / 255.0f, 2.2f);
    }

    double east(float x) const { return origin_.ix * root_.tileSize + x; }
    double north(float z) const { return (origin_.iy + 1) * root_.tileSize - z; }
    float offsetX(const v2::TileId& id) const { return static_cast<float>(id.ix * sizeAt(id.level) - origin_.ix * root_.tileSize); }
    float offsetZ(const v2::TileId& id) const {
        return static_cast<float>((origin_.iy + 1) * root_.tileSize - (id.iy + 1) * sizeAt(id.level));
    }

    void setLens(double verticalFov, double viewportHeightPx) {
        config_.verticalFov = verticalFov;
        config_.viewportHeightPx = viewportHeightPx;
    }

    // One frame of streaming for a camera at (x, y, z): y is metres above the datum. A negative budget means the config's.
    // Returns false when something went wrong that will not mend (Strata refused a mesh for another reason than room).
    bool update(float x, float y, float z, double budgetMs = -1) {
        if (budgetMs < 0) budgetMs = config_.uploadBudgetMs;
        const auto begun = std::chrono::steady_clock::now();
        view_ = viewAt(x, y, z);
        v2::LodPlan plan = v2::planLod(tree_, view_, readySet());
        fetchSubtrees(plan);
        apply(plan);
        requestTiles(plan);
        const int finished = uploadTiles(plan, begun, budgetMs);
        if (finished > 0) apply(v2::planLod(tree_, view_, readySet()));   // the new tiles may complete a cut at once
        return !failed_;
    }

    // Everything GPU-side is gone (the context was lost): resident tiles are uploaded again as the plan asks.
    void restart(StrataEngine* engine) {
        engine_ = engine;
        resident_.clear();
        pending_.reset();
        solids_ = Solids{};
        trees_.clear();
        drawn_.clear();
        arrived_.clear();
        requested_.clear();
        meshCount_ = 0;
        blocked_ = false;
    }

    // The tiles drawn now, and how many of Strata's meshes the stream holds (hidden tiles' included).
    const std::vector<v2::TileId>& drawn() const { return drawn_; }
    int meshes() const { return meshCount_; }
    int peakMeshes() const { return peakMeshes_; }
    int tileCount() const { return static_cast<int>(resident_.size()); }
    // The mesh budget the plan works to; the stream never holds more than Strata's limit less the host's.
    int drawCapacity() const { return v2::drawCapacity(view_); }
    bool meshLimitReached() const { return blocked_; }
    // Tiles asked for and not yet drawn, including the one being uploaded.
    int waiting() const { return waiting_; }
    int subtreesLoaded() const { return subtreesLoaded_; }
    // Bytes the source delivered, tiles and subtree manifests, as stored.
    size_t bytesFetched() const { return bytesFetched_; }
    int tilesFetched() const { return tilesFetched_; }
    const Solids& solids() const { return solids_; }
    const std::vector<StrataRenderItem>& trees() const { return trees_; }

    // Whether the tile is in memory, drawn or not.
    bool resident(const v2::TileId& id) const { return resident_.count(id) != 0; }
    // True when a tile is in memory over (x, z), at any level.
    bool walkable(float x, float z) const { return finestAt(x, z) != nullptr; }
    // The ground there, from the finest tile in memory over it; 0 where there is none.
    float groundAt(float x, float z) const {
        const Resident* r = finestAt(x, z);
        return r ? r->tile.heightAt(x - offsetX(r->id), z - offsetZ(r->id)) : 0.0f;
    }
    // The level of that tile, or -1.
    int levelAt(float x, float z) const {
        const Resident* r = finestAt(x, z);
        return r ? r->id.level : -1;
    }

private:
    struct Resident {
        v2::TileId id;
        Tile tile;                         // its heights and sizes: the meshes are on the GPU
        std::vector<uint32_t> ids;
        std::vector<StrataRenderItem> trees;
        bool visible = true;
    };

    double sizeAt(int level) const { return root_.tileSize * std::ldexp(1.0, level); }

    v2::LodView viewAt(float x, float y, float z) const {
        v2::LodView v;
        v.east = east(x), v.north = north(z), v.height = y;
        v.verticalFov = config_.verticalFov;
        v.viewportHeightPx = config_.viewportHeightPx;
        v.sseThresholdPx = config_.sseThresholdPx;
        v.maxTiles = config_.maxTiles;
        v.budget.meshLimit = STRATA_MAX_MESHES;
        v.budget.terrainBands = config_.terrainBands;
        v.budget.reserved = config_.reservedMeshes + kTransitionTiles * (config_.terrainBands + kBudgetOtherMeshes + kBudgetSkirtMeshes);
        return v;
    }

    std::set<v2::TileId> readySet() const {
        std::set<v2::TileId> ready;
        for (const auto& entry : resident_) ready.insert(entry.first);
        return ready;
    }

    const Resident* finestAt(float x, float z) const {
        const double e = east(x), n = north(z);
        for (int level = 0; level < root_.levels; ++level) {
            const double size = sizeAt(level);
            const auto found = resident_.find({level, static_cast<int>(std::floor(e / size)), static_cast<int>(std::floor(n / size))});
            if (found != resident_.end()) return &found->second;
        }
        return nullptr;
    }

    void fetchSubtrees(const v2::LodPlan& plan) {
        for (const v2::SubtreeRequest& request : plan.fetchSubtrees) {
            if (failedSubtrees_.count(request.ref.root)) continue;
            std::vector<char> bytes;
            std::string error;
            const v2::Fetch got = source_.request(v2::Blob::Subtree, request.ref.hash, bytes, &error);
            if (got == v2::Fetch::Pending) continue;
            v2::Subtree subtree;
            if (got == v2::Fetch::Failed || !v2::parseSubtree(std::string(bytes.begin(), bytes.end()), subtree, &error) ||
                !tree_.addSubtree(subtree)) {
                std::fprintf(stderr, "streetkit: subtree manifest: %s\n", error.c_str());
                failedSubtrees_.insert(request.ref.root);
                continue;
            }
            bytesFetched_ += bytes.size();
            ++subtreesLoaded_;
        }
    }

    // Shows the tiles the plan draws, hides the ones it wants but cannot draw yet, drops the rest, and gives up on a tile
    // being uploaded that nothing wants any more.
    void apply(const v2::LodPlan& plan) {
        const std::set<v2::TileId> draw(plan.draw.begin(), plan.draw.end()), keep = keepSet(plan);
        bool treesChanged = false;
        for (auto it = resident_.begin(); it != resident_.end();) {
            Resident& r = it->second;
            if (!keep.count(r.id)) {
                treesChanged |= !r.trees.empty() && r.visible;
                release(r);
                it = resident_.erase(it);
                continue;
            }
            const bool shown = draw.count(r.id) != 0;
            if (shown != r.visible) {
                setVisible(r, shown);
                treesChanged |= !r.trees.empty();
            }
            ++it;
        }
        if (pending_ && !keep.count(pending_->id) && !wantsLoad(plan, pending_->id)) abandon();
        drawn_ = plan.draw;
        waiting_ = static_cast<int>(plan.load.size());
        if (treesChanged) gatherTrees();
        blocked_ = false;
    }

    // What stays in memory: the tiles drawn, the cut, and the tiles between a drawn tile and the cut below it. Those last are
    // the finer ones that arrived before their siblings: dropped, they would be fetched again as soon as the plan drew them.
    std::set<v2::TileId> keepSet(const v2::LodPlan& plan) const {
        const std::set<v2::TileId> draw(plan.draw.begin(), plan.draw.end());
        std::set<v2::TileId> keep(plan.cut.begin(), plan.cut.end());
        keep.insert(draw.begin(), draw.end());
        for (const v2::TileId& leaf : plan.cut) {
            for (v2::TileId at = leaf; at.level + 1 < root_.levels;) {
                at = at.parent();
                if (resident_.count(at) && hasDrawnAncestorOrSelf(at, draw)) keep.insert(at);
            }
        }
        return keep;
    }

    bool hasDrawnAncestorOrSelf(v2::TileId at, const std::set<v2::TileId>& draw) const {
        for (;; at = at.parent()) {
            if (draw.count(at)) return true;
            if (at.level + 1 >= root_.levels) return false;
        }
    }

    static bool wantsLoad(const v2::LodPlan& plan, const v2::TileId& id) {
        return std::any_of(plan.load.begin(), plan.load.end(), [&](const v2::TileRequest& r) { return r.id == id; });
    }

    void setVisible(Resident& r, bool visible) {
        const float away[16] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, -100000, 0, 1};
        for (uint32_t id : r.ids) check(strata_set_mesh_transform(engine_, id, visible ? nullptr : away), "mesh transform");
        r.visible = visible;
    }

    void release(Resident& r) {
        for (uint32_t id : r.ids) {
            check(strata_remove_mesh(engine_, id), "remove mesh");
            --meshCount_;
        }
        if (r.id.level == 0) solids_.remove({r.id.ix, r.id.iy});
    }

    // The plan's loads, coarsest level first and then as the plan ranks them: a view fills in from the top tile down, so the
    // first picture is small and every later one has something under it.
    static std::vector<v2::TileRequest> loadOrder(const v2::LodPlan& plan) {
        std::vector<v2::TileRequest> order = plan.load;
        std::stable_sort(order.begin(), order.end(), [](const v2::TileRequest& a, const v2::TileRequest& b) { return a.id.level > b.id.level; });
        return order;
    }

    // Asks the source for the tiles the plan wants and collects what has arrived.
    void requestTiles(const v2::LodPlan& plan) {
        for (auto it = requested_.begin(); it != requested_.end();) {
            std::vector<char> bytes;
            std::string error;
            const v2::Fetch got = source_.request(v2::Blob::Tile, it->second, bytes, &error);
            if (got == v2::Fetch::Pending) {
                ++it;
                continue;
            }
            if (got == v2::Fetch::Failed) fail(it->first, error);
            else if (wantsLoad(plan, it->first)) arrive(it->first, std::move(bytes));
            it = requested_.erase(it);
        }
        for (const v2::TileRequest& want : loadOrder(plan)) {
            if (requested_.size() + arrived_.size() >= static_cast<size_t>(config_.maxRequests)) break;
            if (isLoading(want.id) || failedTiles_.count(want.id)) continue;
            requested_[want.id] = want.hash;
        }
    }

    bool isLoading(const v2::TileId& id) const {
        return resident_.count(id) || requested_.count(id) || arrived_.count(id) || (pending_ && pending_->id == id);
    }

    void arrive(const v2::TileId& id, std::vector<char> bytes) {
        bytesFetched_ += bytes.size();
        ++tilesFetched_;
        arrived_[id] = std::move(bytes);
    }

    void fail(const v2::TileId& id, const std::string& why) {
        std::fprintf(stderr, "streetkit: tile %d/%d/%d: %s\n", id.level, id.ix, id.iy, why.c_str());
        failedTiles_.insert(id);
    }

    // The tile being uploaded, with where it stands.
    struct Pending {
        v2::TileId id;
        TileUpload upload;
    };

    // Uploads pieces of the tile in progress, starting the most wanted one that has arrived when there is none, until the
    // budget is spent. Returns the tiles finished.
    int uploadTiles(const v2::LodPlan& plan, std::chrono::steady_clock::time_point begun, double budgetMs) {
        int finished = 0;
        auto spent = [&] {
            return budgetMs > 0 && std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - begun).count() >= budgetMs;
        };
        while (!failed_ && !blocked_) {
            if (!pending_ && !startNext(plan)) break;
            const size_t before = pending_->upload.ids().size();
            const TileUpload::Step step = pending_->upload.step(engine_);
            meshCount_ += static_cast<int>(pending_->upload.ids().size() - before);
            peakMeshes_ = std::max(peakMeshes_, meshCount_);
            if (step == TileUpload::Step::Failed) failed_ = true;
            else if (step == TileUpload::Step::Full) blocked_ = true, abandon();   // the host's own meshes took the room
            else if (step == TileUpload::Step::Done) finish(), ++finished;
            if (spent()) break;
        }
        return finished;
    }

    // Parses the first tile of the plan's loads that has arrived and begins its upload, if Strata has room for all of it.
    bool startNext(const v2::LodPlan& plan) {
        for (const v2::TileRequest& want : loadOrder(plan)) {
            const auto bytes = arrived_.find(want.id);
            if (bytes == arrived_.end()) continue;
            Tile tile;
            std::string error;
            if (!parseTile(reinterpret_cast<const uint8_t*>(bytes->second.data()), bytes->second.size(), tile, &error)) {
                fail(want.id, error);
                arrived_.erase(bytes);
                continue;
            }
            TileUpload upload(std::move(tile), offsetX(want.id), offsetZ(want.id), config_.terrainBands, linear_);
            if (!makeRoom(upload.meshesNeeded())) return blocked_ = true, false;
            pending_.emplace(Pending{want.id, std::move(upload)});
            return true;
        }
        return false;
    }

    // Frees meshes for a tile of `needed` by dropping tiles that are held but not drawn, the finest first (they are the
    // cheapest to fetch again). False when even all of those would not make room.
    bool makeRoom(int needed) {
        auto fits = [&] { return meshCount_ + needed + config_.reservedMeshes <= STRATA_MAX_MESHES; };
        const std::set<v2::TileId> shown(drawn_.begin(), drawn_.end());
        std::vector<v2::TileId> hidden;
        for (const auto& entry : resident_)
            if (!shown.count(entry.first)) hidden.push_back(entry.first);
        std::sort(hidden.begin(), hidden.end());   // by level, so the finest come first
        for (const v2::TileId& id : hidden) {
            if (fits()) break;
            release(resident_.at(id));
            resident_.erase(id);
        }
        return fits();
    }

    // The GPU has the tile's meshes; what stays is its heights, its trees as render items and its outlines for walking.
    void finish() {
        Resident r;
        r.id = pending_->id;
        r.ids = pending_->upload.ids();
        r.tile = pending_->upload.takeTile();
        arrived_.erase(r.id);
        pending_.reset();
        if (r.id.level == 0) solids_.add(r.tile, offsetX(r.id), offsetZ(r.id));
        addTreeItems(r);
        std::vector<TileMesh>().swap(r.tile.meshes);
        std::vector<uint8_t>().swap(r.tile.colors);
        std::vector<Footprint>().swap(r.tile.footprints);
        std::vector<Tree>().swap(r.tile.trees);
        resident_[r.id] = std::move(r);
        gatherTrees();
    }

    // Undoes a tile left part way: its meshes go and it is asked for again if it is still wanted.
    void abandon() {
        for (uint32_t id : pending_->upload.ids()) {
            check(strata_remove_mesh(engine_, id), "remove mesh");
            --meshCount_;
        }
        pending_.reset();
    }

    void addTreeItems(Resident& r) const {
        const float ox = offsetX(r.id), oz = offsetZ(r.id);
        for (const Tree& t : r.tile.trees) {
            const float trunk = t.height * 0.45f, crown = t.height * 0.7f;
            r.trees.push_back({STRATA_PRIMITIVE_CYLINDER, {t.x + ox, t.y + trunk * 0.5f, t.z + oz},
                               {kTrunkRadius, trunk * 0.5f, kTrunkRadius}, {0.105f, 0.065f, 0.034f, 1}});
            r.trees.push_back({STRATA_PRIMITIVE_SPHERE, {t.x + ox, t.y + t.height - crown * 0.5f, t.z + oz},
                               {t.crown * 2, crown, t.crown * 2}, {t.r, t.g, t.b, 1}});
        }
    }

    void gatherTrees() {
        trees_.clear();
        for (const auto& entry : resident_)
            if (entry.second.visible) trees_.insert(trees_.end(), entry.second.trees.begin(), entry.second.trees.end());
    }

    static bool check(StrataStatus s, const char* what) {
        if (s == STRATA_OK) return true;
        std::fprintf(stderr, "streetkit: %s: %s (%s)\n", what, strata_status_string(s), strata_last_error());
        return false;
    }

    StrataEngine* engine_;
    const v2::RootManifest& root_;
    v2::TileTree tree_;
    TileKey origin_;
    LodStreamConfig config_;
    v2::TileSource& source_;
    v2::LodView view_;
    float linear_[256];
    std::map<v2::TileId, Resident> resident_;
    std::map<v2::TileId, std::string> requested_;          // asked of the source, with the hash asked for
    std::map<v2::TileId, std::vector<char>> arrived_;      // downloaded, not uploaded yet
    std::set<v2::TileId> failedTiles_, failedSubtrees_;
    std::optional<Pending> pending_;
    std::vector<v2::TileId> drawn_;
    Solids solids_;
    std::vector<StrataRenderItem> trees_;
    bool blocked_ = false, failed_ = false;
    int waiting_ = 0, meshCount_ = 0, peakMeshes_ = 0, subtreesLoaded_ = 0, tilesFetched_ = 0;
    size_t bytesFetched_ = 0;
};

}  // namespace streetkit

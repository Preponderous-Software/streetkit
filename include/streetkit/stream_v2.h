// The tiles of a format v2 set (docs/TILES-v2.md) in memory and on the GPU, coarse to fine: the sibling of Stream
// (tile_stream.h, format v1) for a whole city or more. Where Stream loads the tiles within a radius, this draws what
// planLod (lod.h) says the camera needs: the top tile first, then finer ones as the camera comes near, the coarse tile
// staying drawn until all of its children are in, so a view has no holes.
//
// A game calls update() every frame with the camera. It fetches what the plan asks for through a TileSource (a directory,
// or HTTP in the browser), parses and uploads one tile at a time inside a time budget, shows the tiles the plan draws and
// hides or drops the rest. World x, z are metres from the north-west corner of the origin tile, as in Stream.
//
// Night: as Stream does, the nearest level 0 tiles (kBudgetNightTiles of them) get a mesh of lit windows and one of lamp
// pools, kept with the tile and faded in by the alpha of two small textures as the night level rises (setNightLevel). The
// lamps of a tile are placed along the world file's streets (setWorld) when the tile gets its night meshes. When all the
// slots are taken, a nearer tile arriving takes the one of the farthest tile. Coarser tiles have no windows and no lamps.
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
#include "night.h"
#include "night_glass.h"
#include "night_textures.h"
#include "broad_trees.h"
#include "palms.h"
#include "strata/strata.h"
#include "tile.h"
#include "tile_source.h"
#include "tile_upload.h"
#include "tree_items.h"
#include "walker.h"

namespace streetkit {

// The order tiles are asked for in. CoarsestFirst fills in a view from the top tile down, so the first picture is small and
// never has a hole. NearestFirst asks for the plan's highest-ranked tiles first, which is the nearest ones: a camera at street
// level gets its own street in full before the coarse ancestors that would have covered it, and the ancestors whose children
// all arrive first are never fetched. The cost is that the far view has holes until the coarse tiles arrive, so a game uses
// it while a loading screen is up.
enum class LoadOrder { CoarsestFirst, NearestFirst };

struct LodStreamConfig {
    double sseThresholdPx = 16;        // a tile is refined while its error would show as more than this many pixels
    double verticalFov = 1.0471975512; // radians; setLens() follows the window
    double viewportHeightPx = 1080;
    double aspect = 16.0 / 9.0;        // viewport width / height, for the frustum
    int maxTiles = 256;                // drawn at once, at most; Strata's meshes usually allow fewer (see mesh_budget.h)
    int terrainBands = 1;              // meshes a tile's ground is cut into
    bool litGlass = false;              // at night the buildings' own panes and the garden lamps light (night_glass.h), not windows put on plain walls
    int nightTiles = kBudgetNightTiles; // level 0 tiles with night meshes, at most; the plan keeps room for kBudgetNightTiles
    int reservedMeshes = 8;            // of Strata's, kept for the host
    int maxRequests = 8;               // tiles being downloaded or waiting to be uploaded, at most
    double uploadBudgetMs = 0;         // milliseconds of upload one update() may spend, in steps of one mesh; 0 = no limit
    LoadOrder loadOrder = LoadOrder::CoarsestFirst;
    int maxTileRetries = 3;            // a tile that fails to download or parse is asked for again this many times, then given up
    int retryFrames = 120;             // update() calls before the first retry; each one after waits twice as long
};

class StreamV2 {
public:
    // The tiles that may be in flight beyond the drawn ones: when a tile is replaced by its four children, both are in
    // Strata at once. Room for this many tiles is kept out of what the plan may draw.
    static constexpr int kTransitionTiles = 8;
    static constexpr float kPlantReachV2 = 900;   // metres: the coarse tiles beyond draw their palms and broad trees as clusters, and further out none

    StreamV2(StrataEngine* engine, const v2::RootManifest& root, TileKey origin, LodStreamConfig config, v2::TileSource& source)
        : engine_(engine), root_(&root), tree_(root), origin_(origin), config_(config), source_(source) {
        for (int i = 0; i < 256; ++i) linear_[i] = std::pow(static_cast<float>(i) / 255.0f, 2.2f);
    }

    double east(float x) const { return origin_.ix * root_->tileSize + x; }
    double north(float z) const { return (origin_.iy + 1) * root_->tileSize - z; }
    float offsetX(const v2::TileId& id) const { return static_cast<float>(id.ix * sizeAt(id.level) - origin_.ix * root_->tileSize); }
    float offsetZ(const v2::TileId& id) const {
        return static_cast<float>((origin_.iy + 1) * root_->tileSize - (id.iy + 1) * sizeAt(id.level));
    }

    // How fine the view is: the screen-space error in pixels a tile may show before it is refined. Takes effect on the next update().
    void setSseThreshold(double pixels) { config_.sseThresholdPx = pixels; }
    double sseThreshold() const { return config_.sseThresholdPx; }

    void setLoadOrder(LoadOrder order) { config_.loadOrder = order; }

    void setLens(double verticalFov, double viewportHeightPx, double aspect = 16.0 / 9.0) {
        config_.verticalFov = verticalFov;
        config_.viewportHeightPx = viewportHeightPx;
        config_.aspect = aspect;
    }

    // Where the camera points, in world axes (x east, y up, z south) as given to update(). Tiles outside the view's frustum
    // are not refined (see lod.h). `up` is the screen's up and must not be parallel to `forward`. Until this is called
    // every direction counts as seen and nothing is culled.
    void setLook(const float forward[3], const float up[3]) {
        v2::LodLook look;
        look.forward[0] = forward[0], look.forward[1] = -forward[2], look.forward[2] = forward[1];   // east, north, up
        look.up[0] = up[0], look.up[1] = -up[2], look.up[2] = up[1];
        look_ = look;
    }

    // The world's streets give the lamps whose pools light at night. Call it once, before the first update.
    void setWorld(const World& world) { streets_ = world.streets; }

    // How far the windows and lamp pools have come on, 0 by day to 1 (night.h, nightLevel). Cheap when it does not change
    // a step of kNightSteps: a small texture write through the dusk, and by day the night meshes are moved out of sight.
    bool setNightLevel(float level) {
        const int step = nightStepOf(level);
        if (step == nightStep_) return true;
        const bool turned = (step > 0) != (nightStep_ > 0);
        nightStep_ = step;
        if (turned)
            for (auto& entry : resident_) placeNight(entry.second);
        return !textures_.created() || writeNightTextures();
    }

    // One frame of streaming for a camera at (x, y, z): y is metres above the datum. A negative budget means the config's.
    // Returns false when something went wrong that will not mend (Strata refused a mesh for another reason than room).
    bool update(float x, float y, float z, double budgetMs = -1) {
        if (budgetMs < 0) budgetMs = config_.uploadBudgetMs;
        const auto begun = std::chrono::steady_clock::now();
        view_ = viewAt(x, y, z);
        ageFailures();
        v2::LodPlan plan = v2::planLod(tree_, view_, readySet());
        fetchSubtrees(plan);
        apply(plan);
        requestTiles(plan);
        const int finished = uploadTiles(plan, begun, budgetMs);
        if (finished > 0) apply(v2::planLod(tree_, view_, readySet()));   // the new tiles may complete a cut at once
        showPlants(x, z);
        return !failed_;
    }

    // Shows another era of the same set (eras.h, docs/ERAS.md): `root` is that era's root manifest, which must outlive the stream and
    // describe the same grid. Every tile held is dropped and the plan starts again from the top tile. A tile that did not change is
    // the same file in both eras, so a source that caches by hash (the browser's cache, a CDN) serves it again without a download.
    void switchEra(const v2::RootManifest& root) {
        if (pending_) abandon();
        for (auto& entry : resident_) release(entry.second);
        resident_.clear();
        requested_.clear();
        arrived_.clear();
        failedTiles_.clear();
        failedSubtrees_.clear();
        drawn_.clear();
        trees_.clear();
        palms_.invalidate();
        waiting_ = 0;
        root_ = &root;
        tree_ = v2::TileTree(root);
    }

    // Everything GPU-side is gone (the context was lost): resident tiles are uploaded again as the plan asks.
    void restart(StrataEngine* engine) {
        engine_ = engine;
        resident_.clear();
        pending_.reset();
        solids_ = Solids{};
        trees_.clear();
        palms_.forget();
        broad_.forget();
        drawn_.clear();
        arrived_.clear();
        requested_.clear();
        textures_ = NightTextures{};
        meshCount_ = 0;
        blocked_ = false;
    }

    // The tiles drawn now, and how many of Strata's meshes the stream holds (hidden tiles' included).
    const std::vector<v2::TileId>& drawn() const { return drawn_; }
    int meshes() const { return meshCount_; }
    // Whether the tile has lit windows or lamp pools.
    bool hasNight(const v2::TileId& id) const {
        const auto found = resident_.find(id);
        return found != resident_.end() && !found->second.night.empty();
    }
    // How many of those are lit windows and lamp pools.
    int nightMeshes() const {
        int n = 0;
        for (const auto& entry : resident_) n += static_cast<int>(entry.second.night.size());
        return n;
    }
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
    // The lamps along the streets of the tiles that have night meshes (what NightView puts posts and lights on). The list
    // changes when a nearer tile takes the night slot of a farther one.
    const std::vector<Lamp>& lamps() const {
        if (lampsStale_) {
            lamps_.clear();
            for (const auto& entry : resident_) lamps_.insert(lamps_.end(), entry.second.lamps.begin(), entry.second.lamps.end());
            lampsStale_ = false;
        }
        return lamps_;
    }
    // Tiles given up on after their retries, and tiles waiting for one.
    int failedTiles() const { return static_cast<int>(std::count_if(failedTiles_.begin(), failedTiles_.end(), [&](const auto& e) { return e.second.attempts > config_.maxTileRetries; })); }
    int retrying() const { return static_cast<int>(failedTiles_.size()) - failedTiles(); }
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
        std::vector<uint32_t> ids, night;   // every mesh, and those that are only for the dark
        std::vector<Lamp> lamps;            // the lamps whose pools are in `night`
        std::vector<StrataRenderItem> trees;
        std::vector<Palm> palms;
        std::vector<BroadTree> broad;
        bool planted() const { return !trees.empty() || !palms.empty() || !broad.empty(); }
        bool visible = true;
    };

    double sizeAt(int level) const { return root_->tileSize * std::ldexp(1.0, level); }

    v2::LodView viewAt(float x, float y, float z) const {
        v2::LodView v;
        v.east = east(x), v.north = north(z), v.height = y;
        v.verticalFov = config_.verticalFov;
        v.viewportHeightPx = config_.viewportHeightPx;
        v.look = look_;
        if (v.look) v.look->aspect = config_.aspect;
        v.sseThresholdPx = config_.sseThresholdPx;
        v.maxTiles = config_.maxTiles;
        v.budget.meshLimit = STRATA_MAX_MESHES;
        v.budget.terrainBands = config_.terrainBands;
        v.budget.reserved = config_.reservedMeshes + palms_.meshes() + broad_.meshes() + kTransitionTiles * (config_.terrainBands + kBudgetOtherMeshes + kBudgetSkirtMeshes);
        return v;
    }

    std::set<v2::TileId> readySet() const {
        std::set<v2::TileId> ready;
        for (const auto& entry : resident_) ready.insert(entry.first);
        return ready;
    }

    const Resident* finestAt(float x, float z) const {
        const double e = east(x), n = north(z);
        for (int level = 0; level < root_->levels; ++level) {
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
                treesChanged |= r.planted() && r.visible;
                release(r);
                it = resident_.erase(it);
                continue;
            }
            const bool shown = draw.count(r.id) != 0;
            if (shown != r.visible) {
                setVisible(r, shown);
                treesChanged |= r.planted();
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
            for (v2::TileId at = leaf; at.level + 1 < root_->levels;) {
                at = at.parent();
                if (resident_.count(at) && hasDrawnAncestorOrSelf(at, draw)) keep.insert(at);
            }
        }
        return keep;
    }

    bool hasDrawnAncestorOrSelf(v2::TileId at, const std::set<v2::TileId>& draw) const {
        for (;; at = at.parent()) {
            if (draw.count(at)) return true;
            if (at.level + 1 >= root_->levels) return false;
        }
    }

    static bool wantsLoad(const v2::LodPlan& plan, const v2::TileId& id) {
        return std::any_of(plan.load.begin(), plan.load.end(), [&](const v2::TileRequest& r) { return r.id == id; });
    }

    // Moves a mesh in sight (the identity) or far out of it: an invisible mesh is still paid for.
    void show(uint32_t id, bool shown) {
        const float away[16] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, -100000, 0, 1};
        check(strata_set_mesh_transform(engine_, id, shown ? nullptr : away), "mesh transform");
    }

    void setVisible(Resident& r, bool visible) {
        for (uint32_t id : r.ids) show(id, visible);
        r.visible = visible;
        placeNight(r);
    }

    // The night meshes are in sight when the tile is and it is dark.
    void placeNight(const Resident& r) {
        for (uint32_t id : r.night) show(id, r.visible && nightStep_ > 0);
    }

    void release(Resident& r) {
        for (uint32_t id : r.ids) {
            check(strata_remove_mesh(engine_, id), "remove mesh");
            --meshCount_;
        }
        if (!r.lamps.empty()) lampsStale_ = true;
        if (r.id.level == 0) solids_.remove({r.id.ix, r.id.iy});
    }

    // The plan's loads in the configured order (see LoadOrder): by default coarsest level first and then as the plan ranks them,
    // so that the first picture is small and every later one has something under it.
    std::vector<v2::TileRequest> loadOrder(const v2::LodPlan& plan) const {
        std::vector<v2::TileRequest> order = plan.load;
        if (config_.loadOrder == LoadOrder::CoarsestFirst)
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
            if (isLoading(want.id) || failureBlocks(want.id)) continue;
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
        Failure& failure = failedTiles_[id];
        ++failure.attempts;
        failure.framesLeft = config_.retryFrames << std::min(failure.attempts - 1, 8);
    }

    // A failed tile is asked for again after a wait that doubles, up to maxTileRetries times.
    bool failureBlocks(const v2::TileId& id) const {
        const auto found = failedTiles_.find(id);
        return found != failedTiles_.end() && (found->second.attempts > config_.maxTileRetries || found->second.framesLeft > 0);
    }

    void ageFailures() {
        for (auto& entry : failedTiles_)
            if (entry.second.framesLeft > 0) --entry.second.framesLeft;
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
        failedTiles_.erase(r.id);   // a retry that worked
        pending_.reset();
        if (r.id.level == 0) {
            solids_.add(r.tile, offsetX(r.id), offsetZ(r.id));
            giveNight(r);
        }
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

    int nightTiles() const {
        return static_cast<int>(std::count_if(resident_.begin(), resident_.end(), [](const auto& e) { return !e.second.night.empty(); }));
    }

    double distanceSquaredTo(const v2::TileId& id) const {
        const double size = sizeAt(id.level);
        const double dx = std::max({id.ix * size - view_.east, 0.0, view_.east - (id.ix + 1) * size});
        const double dy = std::max({id.iy * size - view_.north, 0.0, view_.north - (id.iy + 1) * size});
        return dx * dx + dy * dy;
    }

    Resident* farthestNightTile() {
        Resident* farthest = nullptr;
        for (auto& entry : resident_)
            if (!entry.second.night.empty() && (!farthest || distanceSquaredTo(entry.first) > distanceSquaredTo(farthest->id))) farthest = &entry.second;
        return farthest;
    }

    // Takes the night meshes off a tile (it may get them again when it is one of the nearest).
    void releaseNight(Resident& r) {
        for (uint32_t id : r.night) {
            check(strata_remove_mesh(engine_, id), "remove mesh");
            r.ids.erase(std::find(r.ids.begin(), r.ids.end(), id));
            --meshCount_;
        }
        r.night.clear();
        r.lamps.clear();
        lampsStale_ = true;
    }

    // Gives a new level 0 tile its lit windows and lamp pools if it is among the nearest: when the slots are taken, the
    // farthest tile's make way for a nearer one. Strata must also have the meshes.
    void giveNight(Resident& r) {
        if (nightTiles() >= std::min(config_.nightTiles, kBudgetNightTiles)) {
            Resident* farthest = farthestNightTile();
            if (!farthest || distanceSquaredTo(farthest->id) <= distanceSquaredTo(r.id)) return;
            releaseNight(*farthest);
        }
        if (meshCount_ + kBudgetNightMeshes + config_.reservedMeshes <= STRATA_MAX_MESHES) addNightMeshes(r);
    }

    bool writeNightTextures() {
        if (textures_.write(engine_, nightStep_)) return true;
        std::fprintf(stderr, "streetkit: night textures: %s\n", strata_last_error());
        return false;
    }

    // A level 0 tile's lit windows (one mesh a building mesh) and lamp pools, while its buildings are still in memory.
    void addNightMeshes(Resident& r) {
        if (!textures_.created() && !writeNightTextures()) return;
        const float ox = offsetX(r.id), oz = offsetZ(r.id);
        for (const TileMesh& m : r.tile.meshes)
            if (m.kind == 0 && !addNight(r, config_.litGlass ? litGlass(m, ox, oz) : litWindows(m, ox, oz), textures_.windows)) return;
        r.lamps = lampsOf(r);
        lampsStale_ = true;
        addNight(r, poolsOf(r), textures_.pool);
    }

    // The lamps along the streets within the tile, not on a building.
    std::vector<Lamp> lampsOf(const Resident& r) const {
        const double size = root_->tileSize;
        const LampArea area{r.id.ix * size, r.id.iy * size, (r.id.ix + 1) * size, (r.id.iy + 1) * size};
        std::vector<Lamp> out = placeLamps(streets_, area, kMostLampsPerTile);
        out.erase(std::remove_if(out.begin(), out.end(), [&](const Lamp& l) {
            return solids_.inside(static_cast<float>(l.east - east(0)), static_cast<float>(north(0) - l.north));
        }), out.end());
        return out;
    }

    // The pools of those lamps, and of the garden lamps among the buildings.
    GlowMesh poolsOf(const Resident& r) const {
        GlowMesh pools;
        const double size = root_->tileSize;
        const float ox = offsetX(r.id), oz = offsetZ(r.id);
        const auto ground = [&](float x, float z) { return r.tile.heightAt(std::clamp(x - ox, 0.0f, static_cast<float>(size)), std::clamp(z - oz, 0.0f, static_cast<float>(size))); };
        for (const Lamp& lamp : r.lamps) addPool(pools, static_cast<float>(lamp.east - east(0)), static_cast<float>(north(0) - lamp.north), ground);
        if (config_.litGlass)
            for (const TileMesh& m : r.tile.meshes)
                if (m.kind == 0) addGlobePools(pools, m, ox, oz, ground);
        return pools;
    }

    // Adds one glow mesh to the tile. False when Strata is full or refuses; the tile is then left with the night it has.
    bool addNight(Resident& r, const GlowMesh& glow, uint32_t texture) {
        if (glow.empty()) return true;
        uint32_t id = 0;
        const StrataStatus status = addGlowMesh(engine_, glow, texture, &id);
        if (status != STRATA_OK) {
            if (!strataMeshLimitReached()) check(status, "night mesh");
            return false;
        }
        r.ids.push_back(id);
        r.night.push_back(id);
        ++meshCount_;
        peakMeshes_ = std::max(peakMeshes_, meshCount_);
        show(id, nightStep_ > 0);
        return true;
    }

    void addTreeItems(Resident& r) const {
        const float ox = offsetX(r.id), oz = offsetZ(r.id);
        for (const Tree& t : r.tile.trees) {
            if (t.palm() && plantMeshes_) r.palms.push_back(palmOf(t, ox, oz));
            else if (t.shape == TreeShape::Evergreen && plantMeshes_) r.broad.push_back(broadTreeOf(t, ox, oz));
            else appendTreeItems(t, ox, oz, r.trees);
        }
    }

    void gatherTrees() {
        palms_.invalidate();
        broad_.invalidate();
        trees_.clear();
        for (const auto& entry : resident_)
            if (entry.second.visible) trees_.insert(trees_.end(), entry.second.trees.begin(), entry.second.trees.end());
    }

    // Places the palms and the broad trees of the drawn tiles around the viewer (palms.h, broad_trees.h).
    void showPlants(float x, float z) {
        if (!plantMeshes_) return;
        showField(palms_, &Resident::palms, x, z);
        showField(broad_, &Resident::broad, x, z);
    }
    template <typename Field, typename Plant>
    void showField(Field& field, std::vector<Plant> Resident::*plants, float x, float z) {
        if (!field.due(x, z, kPlantReachV2)) return;
        const int before = field.meshes();
        field.show(engine_, x, z, kPlantReachV2, [&](const auto& visit) {
            for (const auto& entry : resident_)
                if (entry.second.visible)
                    for (const Plant& p : entry.second.*plants) visit(p);
        });
        meshCount_ += field.meshes() - before;
        peakMeshes_ = std::max(peakMeshes_, meshCount_);
    }

    static bool check(StrataStatus s, const char* what) {
        if (s == STRATA_OK) return true;
        std::fprintf(stderr, "streetkit: %s: %s (%s)\n", what, strata_status_string(s), strata_last_error());
        return false;
    }

    StrataEngine* engine_;
    const v2::RootManifest* root_;
    v2::TileTree tree_;
    TileKey origin_;
    LodStreamConfig config_;
    v2::TileSource& source_;
    v2::LodView view_;
    std::optional<v2::LodLook> look_;
    Streets streets_;
    NightTextures textures_;
    int nightStep_ = 0;
    float linear_[256];
    std::map<v2::TileId, Resident> resident_;
    std::map<v2::TileId, std::string> requested_;          // asked of the source, with the hash asked for
    std::map<v2::TileId, std::vector<char>> arrived_;      // downloaded, not uploaded yet
    struct Failure {
        int attempts = 0, framesLeft = 0;
    };
    std::map<v2::TileId, Failure> failedTiles_;
    std::set<v2::TileId> failedSubtrees_;
    mutable std::vector<Lamp> lamps_;
    mutable bool lampsStale_ = false;
    std::optional<Pending> pending_;
    std::vector<v2::TileId> drawn_;
    Solids solids_;
    std::vector<StrataRenderItem> trees_;
    PalmField palms_;
    BroadField broad_;
    const bool plantMeshes_ = plantMeshesSupported();
    bool blocked_ = false, failed_ = false;
    int waiting_ = 0, meshCount_ = 0, peakMeshes_ = 0, subtreesLoaded_ = 0, tilesFetched_ = 0;
    size_t bytesFetched_ = 0;
};

}  // namespace streetkit

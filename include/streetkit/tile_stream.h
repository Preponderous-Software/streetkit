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

#include "atmosphere.h"
#include "bare_tree.h"
#include "holiday_lights.h"
#include "mesh_budget.h"
#include "night.h"
#include "night_glass.h"
#include "night_textures.h"
#include "broad_trees.h"
#include "palms.h"
#include "streaming.h"
#include "strata/strata.h"
#include "surface_grain.h"
#include "terrain_mesh.h"
#include "tile.h"
#include "tree_items.h"
#include "walker.h"
#include "weather.h"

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
        StreamPlan plan =
            planStreaming(m_.tiles, loaded, east(x), north(z), m_.tileSize, config_);
        for (const TileKey& k : plan.unload) drop(k);
        queueRepaints(plan, x, z);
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
            if (tiles_.count(k) != 0 && stale_.count(k) == 0) continue;   // the one just finished
            if (worked && spent()) break;   // planning and unloading may use the whole budget: a tile still gets its first step
            if (!work(k)) return false;
        }
        chooseGround(x, z);
        return true;
    }

    // The palms and the broad evergreens last placed by treesNear.
    const PalmField& palms() const { return palms_; }
    const BroadField& broadTrees() const { return broad_; }

    // After the GPU was lost: everything on it is gone, so the tiles are fetched and uploaded again.
    void restart(StrataEngine* engine) {
        engine_ = engine;
        tiles_.clear();
        stale_.clear();
        pending_.reset();
        solids_ = Solids{};
        trees_.clear();
        palms_.forget();
        broad_.forget();
        meshCount_ = 0;
        blocked_ = refused_ = false;
        textures_ = NightTextures{};
        grain_ = SurfaceGrain{};
        holidayTexture_ = 0;
        treeTile_.reset();
        standBigTree();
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
    // Palms and broad evergreens are not among them: they are meshes of the engine's own, placed here for the same view.
    const std::vector<StrataRenderItem>& treesNear(float x, float z, float reach) {
        showPlants(x, z, reach * kPalmReach);
        nearItems(trees_, x, z, kTreesFull, reach, near_);
        nearX_ = x;
        nearZ_ = z;
        if (!conditions_) return near_;
        dressTrees();
        return dressed_;
    }

    // Which way the viewer looks (plantLook), before treesNear: the far palms and broad evergreens that are out of view are then not
    // drawn. An app that never calls this has them all round.
    void lookTowards(const PlantLook& look) {
        palms_.look(look);
        broad_.look(look);
    }

    // The season and the weather as they paint the world. The trees are dressed as they are handed out (treesNear), so a new
    // date shows at once. The ground is painted as a tile is uploaded, so when the snow or the grass changes, the tiles in
    // memory are uploaded again over the next updates, nearest first, each swapped in as it is ready: nothing goes missing
    // meanwhile. The tile source is asked for them again.
    void setConditions(const Conditions& c) {
        conditions_ = c;
        const GroundLook next = groundLookFor(c);
        if (next == look_) return;
        look_ = next;
        for (const auto& entry : tiles_) stale_.insert(entry.first);
    }
    // The branches of the bare trees last handed out, as wide-line segments (pairs of vertices) for strata_submit_wide_lines with
    // STRATA_LINES_ROUND_CAPS: a game that has dressed trees in winter draws these with them. Empty in leaf.
    const std::vector<StrataWideLineVertex>& branches() const { return branches_; }
    const GroundLook& groundLook() const { return look_; }
    int repainting() const { return static_cast<int>(stale_.size()); }   // tiles still painted for an older look
    const std::vector<Lamp>& lamps() const { return lamps_; }

    // How far the lamps' pools and the windows have come on, 0 by day to 1. They are meshes kept with the tile and
    // the alpha of their textures fades them, so this is a small upload through the dusk and nothing otherwise. By day
    // they are moved out of sight as well: invisible pixels are still paid for.
    bool setNightLevel(float level) {
        const int step = nightStepOf(level);
        if (step == nightStep_) return true;
        const bool turned = (step > 0) != (nightStep_ > 0);
        nightStep_ = step;
        if (turned)
            for (const auto& entry : tiles_)
                for (uint32_t id : entry.second.night) moveNight(id);
        return (!holidayTexture_ || writeHolidayTexture(false)) && (!textures_.created() || writeNightTextures());
    }
    // Hangs a game's Christmas lights (holiday_lights.h), or takes them down (plan.on false). They are meshes kept with
    // each tile and lit with the night meshes, so a change uploads the tiles in memory again over the next updates, as a
    // change of ground does. A tile with no room for them in Strata's mesh limit goes without.
    void setHoliday(const HolidayPlan& plan) {
        if (plan == holiday_) return;
        holiday_ = plan;
        ++holidayVersion_;
        for (const auto& entry : tiles_) stale_.insert(entry.first);
        standBigTree();
    }
    const HolidayPlan& holiday() const { return holiday_; }
    // Every frame while the lights are up: the twinkle, a small texture upload ten times a second after dark.
    bool tickHoliday(float dt, bool twinkle = true) {
        holidaySeconds_ += dt;
        if (!holiday_.on || !holidayTexture_ || nightStep_ == 0) return true;
        if (twinkle == twinkling_ && (!twinkle || holidaySeconds_ - holidayDrawn_ < 0.1f)) return true;
        twinkling_ = twinkle;
        return writeHolidayTexture(false);
    }
    // The warm light the big tree throws around it, after dark, for the game to add to its point lights.
    bool holidayLight(StrataPointLight& out) const {
        if (!holiday_.on || !holiday_.bigTree || !treeTile_ || nightStep_ == 0) return false;
        const float x = static_cast<float>(holiday_.treeEast - east(0)), z = static_cast<float>(north(0) - holiday_.treeNorth);
        out = StrataPointLight{};
        out.position[0] = x + 4.5f;
        out.position[1] = groundAt(x, z) + 6.0f;
        out.position[2] = z - 4.5f;
        out.range = 24;
        out.color[0] = 1.0f;
        out.color[1] = 0.70f;
        out.color[2] = 0.45f;
        out.intensity = 0.9f * static_cast<float>(nightStep_) / kNightSteps;
        return true;
    }
    size_t holidayBulbs() const {
        size_t n = 0;
        for (const auto& entry : tiles_) n += entry.second.bulbs;
        return n;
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
    int coarseTiles() const { return static_cast<int>(std::count_if(tiles_.begin(), tiles_.end(), [](const auto& t) { return t.second.far; })); }   // drawn with their coarse ground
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
        std::vector<uint32_t> ground;      // the meshes of its ground, when it has a coarse one too
        uint32_t coarse = 0;               // that one, or 0
        bool far = false;                  // which of the two is drawn
        size_t treeBegin = 0, treeCount = 0;   // its range of Stream::trees_
        std::vector<Palm> palms;
        std::vector<BroadTree> broad;
        size_t bulbs = 0;
        bool bigTree = false;
    };

    // Strata says so when its meshes are all used (the host may have some the stream does not count).
    static bool isMeshLimit() { return std::strstr(strata_last_error(), "STRATA_MAX_MESHES") != nullptr; }

    // `picture`: a texture laid over the mesh by `uvs`, or 0.
    bool add(const StrataMesh& mesh, Loaded& l, uint32_t picture = 0, const std::vector<float>* uvs = nullptr) {
        uint32_t id = 0;
        StrataTexturedMesh textured{};
        textured.mesh = mesh;
        textured.texture = picture;
        if (picture) textured.uvs = uvs->data();
        const StrataStatus st = picture ? strata_add_textured_mesh(engine_, &textured, &id) : strata_add_mesh(engine_, &mesh, &id);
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

    // Whether this tile's surfaces get grain. Without its pictures the ground is drawn plain.
    bool grained() {
        if (!config_.surfaceGrain) return false;
        if (!grain_.created()) grain_.create(engine_);
        return grain_.created();
    }

    bool addTerrain(TerrainData d, Loaded& l, float ox, float oz, bool grain) {
        std::vector<float> uvs;
        if (grain) uvs = layGrain(kGroundGrain, d.pos, d.col, ox, oz);
        StrataMesh mesh{};
        mesh.positions = d.pos.data();
        mesh.normals = d.nrm.data();
        mesh.colors = d.col.data();
        mesh.indices = d.idx.data();
        mesh.vertex_count = static_cast<int32_t>(d.pos.size() / 3);
        mesh.index_count = static_cast<int32_t>(d.idx.size());
        return add(mesh, l, grain ? grain_.ground : 0, &uvs);
    }

    // A second, coarser ground for a tile, where the config asks for one and there is a mesh to spare.
    bool wantsCoarse(const Tile& t) const {
        return config_.coarseGroundFrom > 0 && coarseTerrainFits(t) && meshCount_ + 1 + kBudgetNightMeshes + meshesToCome() + config_.reservedMeshes <= STRATA_MAX_MESHES;
    }

    // Draws a tile's coarse ground or its full one.
    void showGround(Loaded& l, bool far) {
        if (l.coarse == 0 || l.far == far) return;
        l.far = far;
        for (uint32_t id : l.ground) check(strata_set_mesh_visible(engine_, id, far ? 0 : 1), "ground");
        check(strata_set_mesh_visible(engine_, l.coarse, far ? 1 : 0), "ground");
    }
    // Every tile's ground for a viewer at (x, z). A tile changes back a little nearer than it changed, so that standing at the
    // distance does not make it flicker.
    void chooseGround(float x, float z) {
        if (config_.coarseGroundFrom <= 0) return;
        for (auto& entry : tiles_) {
            const double away = tileDistance(entry.first, east(x), north(z), m_.tileSize);
            showGround(entry.second, away > static_cast<double>(config_.coarseGroundFrom) * (entry.second.far ? 0.85 : 1.0));
        }
    }

    bool writeNightTextures() {
        if (textures_.write(engine_, nightStep_)) return true;
        std::fprintf(stderr, "streetkit: night textures: %s\n", strata_last_error());
        return false;
    }

    void moveNight(uint32_t id) {
        const float away[16] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, -100000, 0, 1};
        check(strata_set_mesh_transform(engine_, id, nightStep_ > 0 ? nullptr : away), "night mesh");
    }

    bool addGlow(const GlowMesh& g, uint32_t texture, Loaded& l) {
        if (g.empty()) return true;
        uint32_t id = 0;
        const StrataStatus st = addGlowMesh(engine_, g, texture, &id);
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
        if (config_.litGlass)   // the garden lamps among the buildings
            for (const TileMesh& m : l.tile.meshes)
                if (m.kind == 0) addGlobePools(pools, m, ox, oz, ground);
        if (holiday_.on && holiday_.bigTree) {   // the big tree's own pool of light
            const float x = static_cast<float>(holiday_.treeEast - east(0)), z = static_cast<float>(north(0) - holiday_.treeNorth);
            if (keyAt(x, z) == k) addPool(pools, x, z, ground);
        }
        return addGlow(pools, textures_.pool, l);
    }

    // One tile on its way in. Its steps run in order: the terrain, each building mesh, the solids, each building's lit
    // windows, the lamp pools, and then it is let in.
    struct Pending {
        TileKey key;
        Loaded l;
        float ox = 0, oz = 0;
        enum Stage { Terrain, TerrainUpload, CoarseTerrain, Meshes, Solids, Windows, Pools, Holiday, Finish } stage = Terrain;
        size_t next = 0;
        bool night = false;
        TerrainData terrain;   // between its two steps
        std::vector<int> rows; // the vertex rows the terrain bands are cut at
        size_t band = 0;       // the band in progress
        size_t tri = 0;        // the next triangle of a big building mesh sent in pieces
        GroundLook look;       // the paint it is uploaded with
        uint32_t holidayVersion = 0;   // and the lights
        bool repaint = false;  // a tile already in memory, being uploaded again: its solids and the old meshes stay until it is in
    };

    bool writeHolidayTexture(bool create) {
        holidaySheet(static_cast<float>(nightStep_) / kNightSteps, holidaySeconds_, twinkling_, sheet_);
        holidayDrawn_ = holidaySeconds_;
        if (create)
            return check(strata_create_texture_rgba8(engine_, kGlowWidth, kGlowCell, sheet_.data(), STRATA_TEXTURE_CLAMP_U | STRATA_TEXTURE_CLAMP_V, &holidayTexture_), "holiday texture");
        return check(strata_update_texture_rgba8(engine_, holidayTexture_, 0, 0, kGlowWidth, kGlowCell, sheet_.data()), "holiday texture");
    }

    // A tile's Christmas lights, while its buildings and trees are still in memory: the big tree (a mesh of its own, seen
    // by day too) and one mesh of bulbs for the eaves, the street trees and it.
    bool addHoliday(Pending& p) {
        if (!holiday_.on) return true;
        const float cx = static_cast<float>(holiday_.east - east(0)), cz = static_cast<float>(north(0) - holiday_.north);
        const float tx = static_cast<float>(holiday_.treeEast - east(0)), tz = static_cast<float>(north(0) - holiday_.treeNorth);
        const bool treeHere = holiday_.bigTree && keyAt(tx, tz) == p.key;
        auto room = [&](int meshes) { return meshCount_ + meshes + meshesToCome() + config_.reservedMeshes <= STRATA_MAX_MESHES; };
        HolidayMesh bulbs;
        if (treeHere && room(2)) {
            const float ground = p.l.tile.heightAt(std::clamp(tx - p.ox, 0.0f, m_.tileSize), std::clamp(tz - p.oz, 0.0f, m_.tileSize));
            const SolidMesh fir = bigTreeSolid(tx, ground, tz, holiday_.treeHeight);
            StrataMesh mesh{};
            mesh.positions = fir.positions.data();
            mesh.normals = fir.normals.data();
            mesh.colors = fir.colors.data();
            mesh.indices = fir.indices.data();
            mesh.vertex_count = static_cast<int32_t>(fir.positions.size() / 3);
            mesh.index_count = static_cast<int32_t>(fir.indices.size());
            if (!add(mesh, p.l)) return false;
            p.l.bigTree = true;
            bigTreeLights(tx, ground, tz, holiday_.treeHeight, bulbs);
        }
        // The eaves first, then the trees nearest the middle first, so that a full mesh loses only the outermost trees.
        auto inside = [&](float x, float z) { return solids_.inside(x, z); };
        for (const TileMesh& m : p.l.tile.meshes)
            if (m.kind == kMeshBuildings) eaveLights(m, p.ox, p.oz, cx, cz, holiday_.eaveRadius, inside, bulbs);
        std::vector<std::pair<float, size_t>> near;
        for (size_t i = 0; i < p.l.tile.trees.size(); ++i) {
            const float x = p.l.tile.trees[i].x + p.ox, z = p.l.tile.trees[i].z + p.oz, d = std::hypot(x - cx, z - cz);
            if (d <= holiday_.treeRadius && !underBigTree(x, z)) near.push_back({d, i});
        }
        std::sort(near.begin(), near.end());
        for (const auto& n : near) {
            const Tree& t = p.l.tile.trees[n.second];
            treeLights(t, t.x + p.ox, t.z + p.oz, kTrunkRadius, bulbs);
        }
        if (bulbs.glow.empty() || !room(1)) return true;
        if (!holidayTexture_ && !writeHolidayTexture(true)) return false;
        p.l.bulbs = bulbs.bulbs;
        return addGlow(bulbs.glow, holidayTexture_, p.l);
    }

    // The big tree is as solid as a building: an eight-sided outline under its boughs, under a key no tile has.
    void standBigTree() {
        constexpr TileKey kBigTreeKey{-2147483647, -2147483647};
        solids_.remove(kBigTreeKey);
        if (!holiday_.on || !holiday_.bigTree) return;
        const float x = static_cast<float>(holiday_.treeEast - east(0)), z = static_cast<float>(north(0) - holiday_.treeNorth);
        Tile tree;
        tree.key = kBigTreeKey;
        Footprint f;
        for (int i = 0; i < 8; ++i) {
            const float angle = 6.2831853f * static_cast<float>(i) / 8, r = holiday_.treeHeight * kBigTreeSpread * 0.9f;
            f.xz.insert(f.xz.end(), {std::cos(angle) * r, std::sin(angle) * r});
        }
        tree.footprints.push_back(std::move(f));
        solids_.add(tree, x, z);
    }

    // No street tree stands inside the big one.
    bool underBigTree(float x, float z) const {
        if (!holiday_.on || !holiday_.bigTree) return false;
        return std::hypot(x - static_cast<float>(holiday_.treeEast - east(0)), z - static_cast<float>(north(0) - holiday_.treeNorth)) <
               holiday_.treeHeight * kBigTreeSpread + 0.6f;
    }

    // The terrain in Strata's layout, a band of rows at a time (terrain_mesh.h): building a band and handing it over
    // are separate steps, each a few milliseconds.
    TerrainData buildTerrain(const Pending& p) const {
        return buildTerrainBand(p.l.tile, linear_, p.ox, p.oz, p.rows[p.band], p.rows[p.band + 1], p.look);
    }

    // Converts one building mesh to Strata's layout and uploads it.
    bool addBuilding(const TileMesh& m, float ox, float oz, const GroundLook& look, Loaded& l) {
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
            if (m.kind != kMeshSkirt) paintGround(&col[i * 3], surfaceOf(m.kind), pos[i * 3], pos[i * 3 + 2], nrm[i * 3 + 1], look);
        }
        const bool grain = (m.kind == kMeshRoads || m.kind == kMeshPaths) && grained();
        std::vector<float> uvs;
        if (grain) uvs = layGrain(kRoadGrain, pos, col, ox, oz);
        StrataMesh mesh{};
        mesh.positions = pos.data();
        mesh.normals = nrm.data();
        mesh.colors = col.data();
        mesh.indices = m.indices.data();
        mesh.vertex_count = static_cast<int32_t>(count);
        mesh.index_count = static_cast<int32_t>(m.indices.size());
        return add(mesh, l, grain ? grain_.road : 0, &uvs);
    }

    // Uploads the next mesh of the tile, or the next piece of it when it is big and there are meshes to spare.
    bool addBuildingPiece(Pending& p) {
        const TileMesh& m = p.l.tile.meshes[p.next];
        const size_t triangles = m.indices.size() / 3, piece = static_cast<size_t>(std::max(0, config_.meshChunkTriangles));
        if (p.tri == 0 && (piece == 0 || triangles <= piece || !roomFor(static_cast<int>((triangles + piece - 1) / piece) - 1))) {
            ++p.next;
            return addBuilding(m, p.ox, p.oz, p.look, p.l);   // whole
        }
        const TileMesh part = meshChunk(m, p.tri, piece, remap_);
        p.tri += piece;
        if (p.tri >= triangles) ++p.next, p.tri = 0;
        return addBuilding(part, p.ox, p.oz, p.look, p.l);
    }

    // Whether `extra` more meshes than a tile usually has fit, with every tile still to come given its share.
    bool roomFor(int extra) const {
        const int night = kBudgetNightMeshes * std::max(1, kBudgetNightTiles - tileCount());   // the nearest tiles' lights come before spare pieces
        return meshCount_ + extra + night + meshesToCome() + config_.reservedMeshes <= STRATA_MAX_MESHES;
    }

    static Pending::Stage afterTerrain(const Pending& p) { return p.l.tile.meshes.empty() ? Pending::Solids : Pending::Meshes; }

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
            ok = addTerrain(std::move(p.terrain), p.l, p.ox, p.oz, grained());
            p.terrain = TerrainData{};
            if (++p.band + 1 < p.rows.size()) p.stage = Pending::Terrain;   // the next band
            else p.stage = wantsCoarse(p.l.tile) ? Pending::CoarseTerrain : afterTerrain(p);
            break;
        case Pending::CoarseTerrain: {
            spent = &times_.terrain;
            std::vector<uint32_t> ground = p.l.ids;
            ok = addTerrain(buildCoarseTerrain(p.l.tile, linear_, p.ox, p.oz, p.look), p.l, p.ox, p.oz, false);   // too far off to show any
            if (ok) p.l.ground = std::move(ground), p.l.coarse = p.l.ids.back(), p.l.far = true, showGround(p.l, false);
            p.stage = afterTerrain(p);
            break;
        }
        case Pending::Meshes:
            ok = addBuildingPiece(p);
            if (p.next >= p.l.tile.meshes.size()) p.stage = Pending::Solids, p.next = 0;
            break;
        case Pending::Solids:
            spent = &times_.solids;
            if (!p.repaint) solids_.add(p.l.tile, p.ox, p.oz);
            p.night = p.repaint || nightFits();   // room for its night meshes was made when it began
            p.stage = p.night ? Pending::Windows : Pending::Holiday;
            if (p.night && !textures_.created()) ok = writeNightTextures();
            break;
        case Pending::Windows: {
            spent = &times_.night;
            while (p.next < p.l.tile.meshes.size() && p.l.tile.meshes[p.next].kind != 0) ++p.next;   // the next building
            if (p.next < p.l.tile.meshes.size()) {
                const TileMesh& m = p.l.tile.meshes[p.next++];
                ok = addGlow(config_.litGlass ? litGlass(m, p.ox, p.oz) : litWindows(m, p.ox, p.oz), textures_.windows, p.l);
            }
            if (p.next >= p.l.tile.meshes.size()) p.stage = Pending::Pools;
            break;
        }
        case Pending::Pools:
            spent = &times_.night;
            ok = addPools(p.l, p.key, p.ox, p.oz);
            p.stage = Pending::Holiday;
            break;
        case Pending::Holiday:
            spent = &times_.night;
            p.holidayVersion = holidayVersion_;
            ok = addHoliday(p);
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
        const auto old = tiles_.find(k);
        if (old != tiles_.end()) retire(old->second);
        Loaded& in = tiles_[k] = std::move(p.l);
        if (p.look != look_ || p.holidayVersion != holidayVersion_) stale_.insert(k);   // changed while it was on its way
        else stale_.erase(k);
        if (in.bigTree) treeTile_ = k;
        else if (treeTile_ && *treeTile_ == k) treeTile_.reset();
        addTrees(k, in);
    }

    // Undoes a tile that was left part way, because the walker turned away from it.
    void abandon() {
        for (uint32_t id : pending_->l.ids) {
            check(strata_remove_mesh(engine_, id), "remove mesh");
            --meshCount_;
        }
        if (pending_->stage > Pending::Solids && !pending_->repaint) solids_.remove(pending_->key);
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
            p.look = look_;
            if (tiles_.count(k) != 0) {
                // The old tile's meshes stay until the new one is in, so the two must fit together; if they cannot, it goes first.
                const int needed = static_cast<int>(p.l.tile.meshes.size()) + viewBands_ + kBudgetNightMeshes;
                if (meshCount_ + needed + config_.reservedMeshes > STRATA_MAX_MESHES) drop(k);
                else p.repaint = true;
            }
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
        if (treeTile_ && *treeTile_ == k) treeTile_.reset();
        stale_.erase(k);
        ++unloads_;
        blocked_ = false;   // there is room again
    }

    // Takes out what a tile put on the GPU and in the tree list, when a newer upload of it takes its place.
    void retire(Loaded& l) {
        for (uint32_t id : l.ids) {
            check(strata_remove_mesh(engine_, id), "remove mesh");
            --meshCount_;
        }
        removeTrees(l);
    }

    // Adds the tiles painted for an older look to the plan's loads, nearest first, after the ones still missing. Those beyond
    // the unload radius are already gone (drop forgets them).
    void queueRepaints(StreamPlan& plan, float x, float z) const {
        std::vector<std::pair<double, TileKey>> nearest;
        for (const TileKey& k : stale_) nearest.push_back({tileDistance(k, east(x), north(z), m_.tileSize), k});
        std::sort(nearest.begin(), nearest.end());
        for (const auto& n : nearest) plan.load.push_back(n.second);
    }

    static Surface surfaceOf(uint32_t meshKind) {
        return meshKind == kMeshRoads ? Surface::Road : meshKind == kMeshPaths ? Surface::Path : Surface::Roof;
    }

    // A tree is a trunk then its crown, in that order. A tree's number is made from where it stands, as nearItems picks by.
    void dressTrees() {
        dressed_.clear();
        branches_.clear();
        dressed_.reserve(near_.size());
        for (const StrataRenderItem& item : near_) {
            if (item.kind != STRATA_PRIMITIVE_SPHERE || isEvergreen(item)) {   // trunks, and conifers all year
                dressed_.push_back(item);
                continue;
            }
            const uint32_t tree = treeNumber(item.position[0], item.position[2]);
            const TreeLook look = treeLook(conditions_->day, tree, item.color);
            if (look.bare) {   // the trunk stays in the list; the crown is branches, drawn as lines
                const float dx = item.position[0] - nearX_, dz = item.position[2] - nearZ_;
                bareTreeLines(item.position, item.scale[0] * 0.5f, item.scale[1], tree, dx * dx + dz * dz < kTwigReach * kTwigReach, look.color, branches_);
                continue;
            }
            StrataRenderItem crown = item;
            for (int c = 0; c < 3; ++c) {
                crown.scale[c] *= look.crownScale;
                crown.color[c] = look.color[c];
            }
            dressed_.push_back(crown);
        }
    }

    // Places the palms and the broad evergreens around the viewer. When there is no mesh left for them they wait: the next move or
    // tile tries again.
    void showPlants(float x, float z, float reach) {
        if (!plantMeshes_) return;
        showField(palms_, &Loaded::palms, x, z, reach);
        showField(broad_, &Loaded::broad, x, z, reach);
    }
    template <typename Field, typename Plant>
    void showField(Field& field, std::vector<Plant> Loaded::*plants, float x, float z, float reach) {
        if (!field.due(x, z, reach)) return;
        const int before = field.meshes();
        field.show(engine_, x, z, reach, [&](const auto& visit) {
            for (const auto& entry : tiles_)
                for (const Plant& p : entry.second.*plants) visit(p);
        });
        meshCount_ += field.meshes() - before;
        peakMeshes_ = std::max(peakMeshes_, meshCount_);
    }

    // A tile's trees are kept as the items they draw as, one range of trees_ a tile, in the order the tiles came in.
    void addTrees(TileKey k, Loaded& l) {
        const auto t0 = Clock::now();
        const float ox = offsetX(k), oz = offsetZ(k);
        l.treeBegin = trees_.size();
        trees_.reserve(trees_.size() + l.tile.trees.size() * 2);
        for (const Tree& t : l.tile.trees) {
            if (underBigTree(t.x + ox, t.z + oz)) continue;
            if (t.palm() && plantMeshes_) {
                l.palms.push_back(palmOf(t, ox, oz));
                continue;
            }
            if (t.shape == TreeShape::Evergreen && plantMeshes_) {
                l.broad.push_back(broadTreeOf(t, ox, oz));
                continue;
            }
            appendTreeItems(t, ox, oz, trees_);
        }
        l.treeCount = trees_.size() - l.treeBegin;
        if (!l.palms.empty()) palms_.invalidate();
        if (!l.broad.empty()) broad_.invalidate();
        times_.trees += msSince(t0);
    }

    void removeTrees(const Loaded& l) {
        const auto t0 = Clock::now();
        trees_.erase(trees_.begin() + static_cast<std::ptrdiff_t>(l.treeBegin), trees_.begin() + static_cast<std::ptrdiff_t>(l.treeBegin + l.treeCount));
        for (auto& entry : tiles_)
            if (entry.second.treeBegin > l.treeBegin) entry.second.treeBegin -= l.treeCount;
        if (!l.palms.empty()) palms_.invalidate();
        if (!l.broad.empty()) broad_.invalidate();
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
    std::vector<StrataRenderItem> trees_, near_, dressed_;
    std::vector<StrataWideLineVertex> branches_;
    float nearX_ = 0, nearZ_ = 0;
    PalmField palms_;
    BroadField broad_;
    const bool plantMeshes_ = plantMeshesSupported();
    std::optional<Conditions> conditions_;   // none until a game sets them: trees are then drawn as the tiles have them
    GroundLook look_;
    std::set<TileKey> stale_;   // loaded tiles painted for an older look
    std::vector<Lamp> lamps_;
    NightTextures textures_;
    SurfaceGrain grain_;
    uint32_t holidayTexture_ = 0;
    HolidayPlan holiday_;
    uint32_t holidayVersion_ = 0;
    std::optional<TileKey> treeTile_;   // the loaded tile the big tree stands on
    float holidaySeconds_ = 0, holidayDrawn_ = 0;
    bool twinkling_ = false;
    std::vector<uint8_t> sheet_;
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

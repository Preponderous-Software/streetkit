// Which tiles of a format v2 quadtree (docs/TILES-v2.md) to draw, load and fetch for a camera. Pure: tested without a
// GPU or any I/O. The caller keeps the tiles in memory, says which are ready, and acts on the plan.
//
// A tile is refined into its children while its screen-space error is above the threshold. Where the children are not
// ready the parent stays drawn, so a view has no holes. The mesh budget (mesh_budget.h) caps how many tiles are drawn:
// the farthest ones are merged into coarser tiles first. A tile outside the camera's frustum is not refined (it stays as
// coarse as the view first meets it), so turning the camera never shows a hole and looking one way costs no fine tiles
// in the other directions.
#pragma once

#include <algorithm>
#include <cmath>
#include <limits>
#include <map>
#include <optional>
#include <set>
#include <vector>

#include "manifest_v2.h"
#include "mesh_budget.h"

namespace streetkit::v2 {

// The subtree manifests fetched so far, with the tiles they list. Subtrees hang off one another: a subtree's root must
// be the top one or be named by a loaded subtree.
class TileTree {
public:
    explicit TileTree(const RootManifest& m) : root_(m.root), tileSize_(m.tileSize) { refs_[m.top.root] = m.top; }

    // False when nothing names `s.root` yet, or it is loaded already.
    bool addSubtree(const Subtree& s) {
        if (!refs_.count(s.root) || loaded_.count(s.root)) return false;
        loaded_.insert(s.root);
        for (const TileEntry& t : s.tiles) tiles_[t.id] = t;
        for (const SubtreeRef& r : s.deeper) refs_[r.root] = r;
        return true;
    }

    const TileId& root() const { return root_; }
    double tileSize() const { return tileSize_; }
    const TileEntry* find(const TileId& id) const {
        auto it = tiles_.find(id);
        return it == tiles_.end() ? nullptr : &it->second;
    }
    // The manifest to fetch to learn about the tile `id`, when its parent's subtree names it and it is not loaded.
    const SubtreeRef* unfetched(const TileId& id) const {
        auto it = refs_.find(id);
        return it == refs_.end() || loaded_.count(id) ? nullptr : &it->second;
    }

private:
    TileId root_;
    double tileSize_;
    std::map<TileId, TileEntry> tiles_;
    std::map<TileId, SubtreeRef> refs_;
    std::set<TileId> loaded_;
};

struct LodBudget {
    int meshLimit = 256;    // Strata's meshes
    int reserved = 0;       // kept for the host
    int terrainBands = 1;   // meshes the ground of one tile is cut into (see terrainBandsFor)
};

// Where the camera points, in grid axes (east, north, up). The vectors need not be unit length, but `forward` and `up`
// must not be parallel; `up` is the screen's up (looking straight down it is the direction that is up on the screen).
struct LodLook {
    double forward[3] = {0, 1, 0};
    double up[3] = {0, 0, 1};
    double aspect = 16.0 / 9.0;   // width / height of the viewport
};

struct LodView {
    double east = 0, north = 0, height = 0;   // the camera, grid metres and metres above the datum
    double verticalFov = 1.0;                 // radians
    std::optional<LodLook> look;              // when absent nothing is culled: every direction counts as seen
    double viewportHeightPx = 1080;
    double sseThresholdPx = 16;
    int maxTiles = 256;
    LodBudget budget;
};

struct TileRequest {
    TileId id;
    std::string hash;
    double priority = 0;   // screen-space error that asked for it, pixels
};

struct SubtreeRequest {
    SubtreeRef ref;
    double priority = 0;
};

struct LodPlan {
    std::vector<TileId> cut;                     // the tiles the view wants once everything is loaded: what to keep resident
    std::vector<TileId> draw;                    // together they cover the view exactly once
    std::vector<TileRequest> load;               // not ready, highest priority first
    std::vector<SubtreeRequest> fetchSubtrees;   // manifests to fetch, highest priority first
};

// The most tiles a view may draw: those that fit the mesh budget (a terrain, the buildings, roads, paths and the skirt
// each), never more than maxTiles.
inline int drawCapacity(const LodView& v) {
    const int night = kBudgetNightMeshes * kBudgetNightTiles;
    const int perTile = v.budget.terrainBands + kBudgetOtherMeshes + kBudgetSkirtMeshes;
    const int fit = (v.budget.meshLimit - v.budget.reserved - night) / perTile;
    return std::max(1, std::min(fit, v.maxTiles));
}

namespace detail {

constexpr double kThresholdStep = 1.25;   // how much coarser each try is while the budget is exceeded

struct Vec3 {
    double x = 0, y = 0, z = 0;
};
inline Vec3 operator+(Vec3 a, Vec3 b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
inline Vec3 operator*(Vec3 a, double k) { return {a.x * k, a.y * k, a.z * k}; }
inline double dot(Vec3 a, Vec3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline Vec3 cross(Vec3 a, Vec3 b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
inline Vec3 unit(Vec3 a) { return a * (1.0 / std::max(std::sqrt(dot(a, a)), 1e-12)); }

// The four side planes of the view frustum, each with its normal pointing inwards and passing through the camera.
class Frustum {
public:
    Frustum(const LodLook& look, double verticalFov) {
        const Vec3 f = unit({look.forward[0], look.forward[1], look.forward[2]});
        const Vec3 r = unit(cross(f, {look.up[0], look.up[1], look.up[2]}));
        const Vec3 u = cross(r, f);
        const double v = verticalFov / 2, h = std::atan(std::tan(v) * look.aspect);
        normals_[0] = r * std::cos(h) + f * std::sin(h);
        normals_[1] = r * -std::cos(h) + f * std::sin(h);
        normals_[2] = u * std::cos(v) + f * std::sin(v);
        normals_[3] = u * -std::cos(v) + f * std::sin(v);
    }

    // Whether the box [low, high] seen from `eye` lies wholly outside one of the planes.
    bool excludes(Vec3 eye, Vec3 low, Vec3 high) const {
        for (const Vec3& n : normals_) {
            const Vec3 far{n.x >= 0 ? high.x : low.x, n.y >= 0 ? high.y : low.y, n.z >= 0 ? high.z : low.z};   // the corner most inside
            if (dot(n, far + eye * -1.0) < 0) return true;
        }
        return false;
    }

private:
    Vec3 normals_[4];
};

class LodPlanner {
public:
    LodPlanner(const TileTree& tree, const LodView& view, const std::set<TileId>& ready) : tree_(tree), view_(view), ready_(ready) {
        if (view.look) frustum_.emplace(*view.look, view.verticalFov);
    }

    LodPlan plan() {
        const TileEntry* top = tree_.find(tree_.root());
        if (!top) {
            wantSubtree(tree_.root(), std::numeric_limits<double>::infinity());
            return finish();
        }
        const std::vector<TileId> cut = idealCut(*top);
        idealCut_ = cut;
        cut_.insert(cut.begin(), cut.end());
        for (const TileId& id : cut)
            for (TileId at = id; at.level < top->id.level;) refined_.insert(at = at.parent());
        cover(top->id, draw_);
        return finish();
    }

private:
    // Metres from the camera to the tile's box: its footprint on the grid and its height range.
    double distanceTo(const TileEntry& t) const {
        const double size = unitSize(t.id.level);
        const double dx = outside(view_.east, t.id.ix * size, (t.id.ix + 1) * size);
        const double dy = outside(view_.north, t.id.iy * size, (t.id.iy + 1) * size);
        const double dz = outside(view_.height, t.minHeight, t.maxHeight);
        return std::sqrt(dx * dx + dy * dy + dz * dz);
    }

    // Whether the tile's box is out of the camera's sight.
    bool unseen(const TileEntry& t) const {
        if (!frustum_) return false;
        const double size = unitSize(t.id.level);
        return frustum_->excludes({view_.east, view_.north, view_.height}, {t.id.ix * size, t.id.iy * size, t.minHeight},
                                  {(t.id.ix + 1) * size, (t.id.iy + 1) * size, t.maxHeight});
    }

    static double outside(double v, double low, double high) { return std::max({low - v, 0.0, v - high}); }

    double unitSize(int level) const { return tree_.tileSize() * std::ldexp(1.0, level); }

    // Pixels: how far the tile's simplification would be off on screen.
    double screenError(const TileEntry& t) const {
        const double distance = std::max(distanceTo(t), 1e-3);
        return t.geometricError * view_.viewportHeightPx / (2.0 * distance * std::tan(view_.verticalFov / 2.0));
    }

    enum class Children { Known, Unfetched, Missing };

    Children childrenOf(const TileEntry& t, std::vector<const TileEntry*>& out) {
        Children state = Children::Known;
        for (int q = 0; q < 4; ++q) {
            if (!t.hasChild(q)) continue;
            const TileId child = t.id.child(q);
            if (const TileEntry* e = tree_.find(child)) {
                out.push_back(e);
            } else if (tree_.unfetched(child)) {
                wantSubtree(child, screenError(t));
                state = Children::Unfetched;
            } else if (state == Children::Known) {
                state = Children::Missing;
            }
        }
        return state;
    }

    void refine(const TileEntry& t, double threshold, std::vector<TileId>& cut) {
        std::vector<const TileEntry*> children;
        const bool wanted = t.children != 0 && screenError(t) > threshold && !unseen(t);
        if (wanted && childrenOf(t, children) == Children::Known) {
            for (const TileEntry* c : children) refine(*c, threshold, cut);
        } else {
            cut.push_back(t.id);
        }
    }

    // The tiles to draw if all were ready. When there are more than the budget allows, the threshold is raised until
    // they fit: error falls with distance, so the farthest tiles are the first to be coarsened.
    std::vector<TileId> idealCut(const TileEntry& top) {
        const size_t capacity = static_cast<size_t>(drawCapacity(view_));
        for (double threshold = view_.sseThresholdPx;; threshold *= kThresholdStep) {
            std::vector<TileId> cut;
            subtrees_.clear();
            refine(top, threshold, cut);
            if (cut.size() <= capacity) return cut;
        }
    }

    // Draws what is ready under `id`: the tile itself where it is in the cut, else its children, falling back to the tile
    // when a child's area is not complete. False when a hole is left (no ancestor to fall back to is ready either).
    bool cover(const TileId& id, std::vector<TileId>& draw) {
        if (cut_.count(id)) {
            if (ready_.count(id)) return draw.push_back(id), true;
            want(id);
            return coverFromBelow(id, draw);
        }
        const size_t mark = draw.size();
        bool complete = true;
        const TileEntry* t = tree_.find(id);
        for (int q = 0; q < 4; ++q)
            if (t->hasChild(q) && refined_.count(id.child(q)) + cut_.count(id.child(q)) > 0) complete = cover(id.child(q), draw) && complete;
        if (complete) return true;
        if (!ready_.count(id)) return want(id), false;
        draw.resize(mark);
        draw.push_back(id);
        return true;
    }

    // Draws what is ready below a tile that is not, so that a camera moving away keeps the fine tiles on screen until the
    // coarse one is in. False, with nothing added, when they leave a part of the tile bare.
    bool coverFromBelow(const TileId& id, std::vector<TileId>& draw) {
        const TileEntry* t = tree_.find(id);
        if (!t || t->children == 0) return false;
        const size_t mark = draw.size();
        for (int q = 0; q < 4; ++q) {
            if (!t->hasChild(q)) continue;
            const TileId child = id.child(q);
            if (ready_.count(child)) draw.push_back(child);
            else if (!coverFromBelow(child, draw)) return draw.resize(mark), false;
        }
        return true;
    }

    void want(const TileId& id) { wanted_.insert(id); }

    void wantSubtree(const TileId& id, double priority) {
        double& p = subtrees_[id];
        p = std::max(p, priority);
    }

    // Ranked by the parent's error: a level 0 tile has none of its own, but it is what the parent's error asks for.
    double priorityOf(const TileEntry& t) const {
        const TileEntry* parent = tree_.find(t.id.parent());
        return screenError(parent ? *parent : t);
    }

    LodPlan finish() {
        LodPlan plan;
        plan.cut = idealCut_;
        std::sort(plan.cut.begin(), plan.cut.end());
        plan.draw = draw_;
        std::sort(plan.draw.begin(), plan.draw.end());
        for (const TileId& id : wanted_) {
            const TileEntry* t = tree_.find(id);
            plan.load.push_back({id, t->hash, priorityOf(*t)});
        }
        std::sort(plan.load.begin(), plan.load.end(), [](const TileRequest& a, const TileRequest& b) {
            return a.priority != b.priority ? a.priority > b.priority : a.id < b.id;
        });
        for (const auto& [id, priority] : subtrees_) plan.fetchSubtrees.push_back({*tree_.unfetched(id), priority});
        std::sort(plan.fetchSubtrees.begin(), plan.fetchSubtrees.end(), [](const SubtreeRequest& a, const SubtreeRequest& b) {
            return a.priority != b.priority ? a.priority > b.priority : a.ref.root < b.ref.root;
        });
        return plan;
    }

    const TileTree& tree_;
    const LodView& view_;
    const std::set<TileId>& ready_;
    std::optional<Frustum> frustum_;
    std::set<TileId> cut_, refined_, wanted_;
    std::map<TileId, double> subtrees_;
    std::vector<TileId> draw_, idealCut_;
};

}  // namespace detail

// `ready` is the set of tiles whose content is in memory.
inline LodPlan planLod(const TileTree& tree, const LodView& view, const std::set<TileId>& ready) {
    return detail::LodPlanner(tree, view, ready).plan();
}

}  // namespace streetkit::v2

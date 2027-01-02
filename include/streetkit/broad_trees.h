// Broad trees that are green all year (TreeShape::Evergreen), drawn as instanced meshes: a trunk that forks into limbs and a lumpy
// crown with leaves standing out of it. Three meshes serve them all: the whole tree for the ones near the viewer, a plain one for
// the rest, and the blossoms of those in flower. A tree much wider than usual has two meshes of its own (spreading_trees.h). A Strata
// older than ABI 1.22 draws balls instead (tree_items.h). Shared by the tile streams of format v1 and v2.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <vector>

#include "strata/strata.h"

#include "plant_mesh.h"
#include "spreading_trees.h"
#include "tile.h"
#include "tree_items.h"

namespace streetkit {

constexpr float kBroadDetail = 45.0f;      // metres: nearer trees have leaves and limbs
constexpr float kBlossomReach = 150.0f;    // and nearer ones that flower show their blossoms
constexpr float kBroadFoot = 0.40f;        // where the crown begins, as a share of the height
constexpr float kBroadMiddle = 0.42f;      // the height inside the crown that its surface is measured from
constexpr float kFlowering = 0.34f;        // the share of the lower trees that are in flower
constexpr float kFloweringHeight = 8.0f;   // metres: a taller one is a shade tree
constexpr int kBroadLeaves = 360, kBroadBlossoms = 84, kBroadClumps = 30;

// Where one broad tree stands and how it differs from the next, all from its place, so that a tile reloads the same.
struct BroadTree {
    float x, y, z, height, radius, r, g, b;
    float turn;                            // radians about its trunk
    int flower;                            // which of kFlowers it bears, or -1
    bool spreading() const { return radius >= kSpreadRadius && radius >= kSpreadShare * height; }
};

// The colours of what flowers in a tropical garden, linear: plumeria, bougainvillea, pink shower, royal poinciana, golden shower.
constexpr std::array<std::array<float, 3>, 5> kFlowers = {{{0.86f, 0.80f, 0.58f}, {0.62f, 0.05f, 0.26f}, {0.80f, 0.32f, 0.38f}, {0.72f, 0.07f, 0.03f}, {0.82f, 0.55f, 0.06f}}};

inline BroadTree broadTreeOf(const Tree& t, float offsetX, float offsetZ) {
    const float first = treeHash(t.x, t.z), second = treeHash(t.z + 5.0f, t.x), third = treeHash(t.x + 9.0f, t.z), tone = 0.88f + 0.24f * first;
    const bool flowers = t.height < kFloweringHeight && second < kFlowering;
    const int kind = std::min(static_cast<int>(third * static_cast<float>(kFlowers.size())), static_cast<int>(kFlowers.size()) - 1);
    return {t.x + offsetX, t.y, t.z + offsetZ, t.height, t.crownRadius(), t.r * tone, t.g * tone, t.b * tone, 6.2832f * first, flowers ? kind : -1};
}

// How far the crown reaches from its middle in the direction (x, y, z), a unit vector: the outside of a dozen overlapping clumps.
// The crown is 1 in radius and 1 from its foot to its top.
inline float broadReach(float x, float y, float z) {
    struct Clump {
        float turn, out, up, wide;
    };
    static constexpr Clump clumps[] = {{0.0f, 0.00f, 0.50f, 0.56f}, {0.2f, 0.56f, 0.40f, 0.42f}, {1.2f, 0.52f, 0.50f, 0.44f}, {2.1f, 0.60f, 0.38f, 0.38f}, {3.1f, 0.54f, 0.46f, 0.44f},
                                       {4.0f, 0.58f, 0.36f, 0.40f}, {5.1f, 0.55f, 0.48f, 0.43f}, {0.7f, 0.30f, 0.66f, 0.36f}, {2.6f, 0.32f, 0.70f, 0.34f}, {4.6f, 0.30f, 0.64f, 0.37f}};
    float reach = 0.1f;
    for (const Clump& c : clumps) {
        const float flat = 1.45f;   // a clump is lower than it is wide
        const float px = c.out * std::cos(c.turn), py = (c.up - kBroadMiddle) * flat, pz = c.out * std::sin(c.turn), dy = y * flat;
        const float a = x * x + dy * dy + z * z, half = x * px + dy * py + z * pz, rest = px * px + py * py + pz * pz - c.wide * c.wide;
        const float under = half * half - a * rest;
        if (under > 0) reach = std::max(reach, (half + std::sqrt(under)) / a);
    }
    return reach;
}

// A steady 0..1 number for a part of the mesh.
inline float broadChance(int part, uint32_t salt) {
    uint32_t h = static_cast<uint32_t>(part) * 2654435761u ^ salt * 40503u;
    h = (h ^ (h >> 15)) * 2246822519u;
    h = (h ^ (h >> 13)) * 3266489917u;
    return static_cast<float>((h ^ (h >> 16)) & 0xFFFFu) / 65536.0f;
}

// A point of the crown in the mesh, which is one metre tall, at `share` of its reach that way.
inline std::array<float, 3> broadPoint(const std::array<float, 3>& way, float share) {
    const float reach = broadReach(way[0], way[1], way[2]) * share;
    return {way[0] * reach, kBroadFoot + (1 - kBroadFoot) * std::max(kBroadMiddle + way[1] * reach, 0.0f), way[2] * reach};
}
// The light that gets to it: little underneath and between the clumps.
inline float broadShade(const std::array<float, 3>& way) {
    const float reach = broadReach(way[0], way[1], way[2]), around = broadReach(way[0], 0, way[2]);
    return (0.72f + 0.42f * (0.5f + 0.5f * way[1])) * std::clamp(0.55f + 0.5f * reach / std::max(0.3f, 0.5f * (around + 0.62f)), 0.6f, 1.12f);
}

// The crown's surface, `around` by `rows` pieces, at `share` of its reach.
inline void addBroadCrown(PlantMesh& m, int around, int rows, float share) {
    const uint32_t first = static_cast<uint32_t>(m.positions.size() / 3);
    for (int i = 0; i <= rows; ++i)
        for (int k = 0; k < around; ++k) {
            const float down = 3.1415927f * static_cast<float>(i) / static_cast<float>(rows), a = 6.2831853f * (static_cast<float>(k) + 0.5f * static_cast<float>(i % 2)) / static_cast<float>(around);
            const std::array<float, 3> way = {std::sin(down) * std::cos(a), std::cos(down), std::sin(down) * std::sin(a)};
            const float light = broadShade(way) * (0.9f + 0.2f * broadChance(i * around + k, 1));
            m.vertex(broadPoint(way, share), {way[0], way[1] + 0.25f, way[2]}, {light, light, light});
        }
    for (int i = 0; i < rows; ++i)
        for (int k = 0; k < around; ++k) {
            const uint32_t a = first + static_cast<uint32_t>(i * around + k), b = first + static_cast<uint32_t>(i * around + (k + 1) % around);
            m.quad(a, b, b + static_cast<uint32_t>(around), a + static_cast<uint32_t>(around));
        }
}

// Twigs of leaves on cards (twigPicture) that stand out of the crown and hang a little, or petals, each a rhombus flat on it.
inline void addBroadLeaves(PlantMesh& m, int count, float length, float width, float lift, bool petals) {
    for (int i = 0; i < count; ++i) {
        const float up = 0.97f - 1.42f * (static_cast<float>(i) + 0.5f) / static_cast<float>(count);   // none underneath
        const float a = 2.39996f * static_cast<float>(i) + 0.5f * broadChance(i, 2), flat = std::sqrt(std::max(0.0f, 1 - up * up));
        const std::array<float, 3> way = {flat * std::cos(a), up, flat * std::sin(a)}, at = broadPoint(way, lift);
        const float turn = 6.2831853f * broadChance(i, 3), size = 0.7f + 0.6f * broadChance(i, 4), droop = petals ? 0.0f : (0.10f + 0.30f * broadChance(i, 5)) * std::clamp(0.6f + up, 0.0f, 1.0f);   // the lowest are not to hang in strings
        // Two directions along the surface, and the way out of it.
        const std::array<float, 3> side = {-std::sin(a), 0, std::cos(a)}, along = {-up * std::cos(a), flat, -up * std::sin(a)};
        std::array<float, 3> leaf{}, cross{};
        for (size_t k = 0; k < 3; ++k) {
            const float out = petals ? 0.0f : 0.55f;
            leaf[k] = (side[k] * std::cos(turn) + along[k] * std::sin(turn) + way[k] * out) * length * size;
            cross[k] = (along[k] * std::cos(turn) - side[k] * std::sin(turn)) * width * size;
        }
        leaf[1] = (leaf[1] - droop * length * size) * 0.75f;   // the mesh is a metre tall and two wide, the tree is not
        cross[1] *= 0.75f;
        const float light = petals ? 0.85f + 0.3f * broadChance(i, 6) : broadShade(way) * (0.70f + 0.45f * broadChance(i, 6));
        const float young = petals ? 0.0f : 0.25f * broadChance(i, 7);   // new leaves are yellower
        const std::array<float, 3> rgb = {light * (1 + 1.3f * young), light * (1 + 0.5f * young), light}, n = {way[0], way[1] + 0.35f, way[2]};
        const auto place = [&](float l, float c) { return std::array<float, 3>{at[0] + leaf[0] * l + cross[0] * c, at[1] + leaf[1] * l + cross[1] * c, at[2] + leaf[2] * l + cross[2] * c}; };
        if (!petals) {   // a card with a twig of leaves on it
            addLeafCard(m, place(0.5f, 0), cross, leaf, n, rgb);
            continue;
        }
        const uint32_t foot = m.vertex(place(-0.5f, 0), n, rgb), left = m.vertex(place(0, -0.5f), n, rgb), tip = m.vertex(place(0.5f, 0), n, rgb), right = m.vertex(place(0, 0.5f), n, rgb);
        m.quad(foot, left, tip, right);
    }
}

// Bark, divided by an ordinary crown's colour, which the copy's tint multiplies back.
constexpr std::array<float, 3> kBroadBark = {1.10f, 0.52f, 1.02f};

// A limb from one point to another.
inline void addBroadLimb(PlantMesh& m, int sides, const std::array<float, 3>& from, const std::array<float, 3>& to, float thick, float thin) {
    const uint32_t first = static_cast<uint32_t>(m.positions.size() / 3);
    for (int end = 0; end < 2; ++end)
        for (int k = 0; k < sides; ++k) {
            const float a = 6.2831853f * static_cast<float>(k) / static_cast<float>(sides), r = end ? thin : thick;
            const std::array<float, 3>& p = end ? to : from;
            m.vertex({p[0] + r * std::cos(a), p[1], p[2] + r * std::sin(a)}, {std::cos(a), 0, std::sin(a)}, kBroadBark);
        }
    for (int k = 0; k < sides; ++k) {
        const uint32_t a = first + static_cast<uint32_t>(k), b = first + static_cast<uint32_t>((k + 1) % sides), up = static_cast<uint32_t>(sides);
        m.quad(a, a + up, b + up, b);
    }
}

// The whole of a tree, one crown radius wide and one metre tall.
inline PlantMesh broadNearMesh() {
    PlantMesh m;
    addBroadLimb(m, 6, {0, 0, 0}, {0.02f, 0.30f, 0}, 0.085f, 0.055f);
    for (int k = 0; k < 4; ++k) {
        const float a = 0.5f + 1.5708f * static_cast<float>(k);
        addBroadLimb(m, 4, {0.02f, 0.28f, 0}, {0.46f * std::cos(a), 0.62f, 0.46f * std::sin(a)}, 0.05f, 0.02f);
    }
    addBroadCrown(m, 16, 8, 0.95f);
    addBroadLeaves(m, kBroadLeaves, 0.245f, 0.26f, 0.85f, false);
    return m;
}

// Clumps of leaves that lean out of the crown, for a tree further off: they break up its outline and its smooth face.
inline void addBroadClumps(PlantMesh& m, int count, float wide, float lift) {
    for (int i = 0; i < count; ++i) {
        const float up = 0.90f - 1.30f * (static_cast<float>(i) + 0.5f) / static_cast<float>(count), flat = std::sqrt(1 - up * up), a = 2.39996f * static_cast<float>(i);
        const std::array<float, 3> way = {flat * std::cos(a), up, flat * std::sin(a)}, side = {-std::sin(a), 0, std::cos(a)}, along = {-up * std::cos(a), flat, -up * std::sin(a)};
        const float turn = 1.2f * (broadChance(i, 12) - 0.5f), size = wide * (0.75f + 0.5f * broadChance(i, 13)), light = broadShade(way) * (0.88f + 0.48f * broadChance(i, 14));
        std::array<float, 3> u{}, v{};
        for (size_t k = 0; k < 3; ++k) {
            const float out = 0.75f * along[k] + (up > 0 ? 0.66f - 0.5f * up : 0.66f) * way[k], stretch = (k == 1 ? 0.75f : 1.0f) * size;   // the mesh is a metre tall and two wide, the tree is not
            u[k] = (side[k] * std::cos(turn) + out * std::sin(turn)) * stretch;
            v[k] = (out * std::cos(turn) - side[k] * std::sin(turn)) * stretch;
        }
        addLeafCard(m, broadPoint(way, lift), u, v, {way[0], way[1] + 0.35f, way[2]}, {light, light, light});
    }
}

inline PlantMesh broadFarMesh() {
    PlantMesh m;
    addBroadLimb(m, 3, {0, 0, 0}, {0, 0.55f, 0}, 0.08f, 0.05f);
    addBroadCrown(m, 7, 4, 0.98f);
    addBroadClumps(m, kBroadClumps, 0.42f, 0.80f);
    return m;
}

inline PlantMesh broadBlossomMesh() {
    PlantMesh m;
    addBroadLeaves(m, kBroadBlossoms, 0.12f, 0.12f, 1.06f, true);
    return m;
}

// The broad trees around the viewer, on the GPU. Nothing is uploaded until the first one.
class BroadField {
public:
    int meshes() const { return ready_ ? kMeshes : 0; }
    int near() const { return near_; }          // drawn with their leaves
    int far() const { return far_; }
    int flowering() const { return flowering_; }
    void look(const PlantLook& l) { window_.look(l); }
    void invalidate() { window_.invalidate(); }        // a tile came or went
    void forget() { *this = BroadField{}; }     // the engine's meshes are gone, with its context
    bool due(float x, float z, float reach) const { return window_.due(x, z, reach); }

    // Shows the trees within `reach` of (x, z). `each(visit)` calls visit(tree) for every one in memory. False when Strata refused a mesh.
    template <typename Each>
    bool show(StrataEngine* engine, float x, float z, float reach, const Each& each) {
#if STRATA_ABI_MINOR >= 22
        if (!due(x, z, reach)) return true;
        whole_.clear();
        plain_.clear();
        wide_.clear();
        wideFar_.clear();
        blossoms_.clear();
        each([&](const BroadTree& t) {
            const float d = std::hypot(t.x - x, t.z - z);
            if (d > reach || (d > kBroadDetail && !window_.look().sees(t.x - x, t.z - z, d))) return;
            const float c = std::cos(t.turn) * t.radius, s = std::sin(t.turn) * t.radius;
            const std::array<float, 3> right = {c, 0, -s}, up = {0, t.height, 0}, back = {s, 0, c}, at = {t.x, t.y, t.z};
            const float tint[4] = {t.r, t.g, t.b, 1};
            const bool close = d <= (t.spreading() ? kSpreadDetail : kBroadDetail);
            putPlant(t.spreading() ? (close ? wide_ : wideFar_) : (close ? whole_ : plain_), right, up, back, at, tint);
            if (t.flower < 0 || d > kBlossomReach) return;
            const std::array<float, 3>& petal = kFlowers[static_cast<size_t>(t.flower)];
            const float flower[4] = {petal[0], petal[1], petal[2], 1};
            putPlant(blossoms_, right, up, back, at, flower);
        });
        if (!ready_ && whole_.empty() && plain_.empty() && wide_.empty() && wideFar_.empty()) return true;
        if (!ready_ && !addPlantMeshes(engine, "broad trees", std::array<PlantMesh, kMeshes>{broadNearMesh(), broadFarMesh(), broadBlossomMesh(), spreadNearMesh(), spreadFarMesh()}, ids_, pictures(engine))) return false;
        ready_ = true;
        if (!setPlants(engine, "broad trees", ids_[0], whole_) || !setPlants(engine, "broad trees", ids_[1], plain_) || !setPlants(engine, "blossoms", ids_[2], blossoms_) ||
            !setPlants(engine, "spreading trees", ids_[3], wide_) || !setPlants(engine, "spreading trees", ids_[4], wideFar_)) return false;
        near_ = static_cast<int>(whole_.size() + wide_.size());
        far_ = static_cast<int>(plain_.size() + wideFar_.size());
        flowering_ = static_cast<int>(blossoms_.size());
        window_.chosen(x, z, reach);
        return true;
#else
        (void)engine, (void)x, (void)z, (void)reach, (void)each;
        return false;
#endif
    }

private:
    static constexpr int kMeshes = 5;
    static std::array<uint32_t, kMeshes> pictures(StrataEngine* engine) {
        const uint32_t clump = plantPicture(engine, clumpPicture());
        return {plantPicture(engine, twigPicture()), clump, 0, clump, clump};
    }
    PlantWindow window_;
    bool ready_ = false;
    int near_ = 0, far_ = 0, flowering_ = 0;
    uint32_t ids_[kMeshes] = {};
#if STRATA_ABI_MINOR >= 22
    std::vector<StrataMeshInstance> whole_, plain_, blossoms_, wide_, wideFar_;
#endif
};

}  // namespace streetkit

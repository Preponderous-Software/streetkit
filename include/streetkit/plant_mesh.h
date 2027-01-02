// What the plants that are drawn as instanced meshes share (palms.h, broad_trees.h): a mesh while it is built, and the calls that
// hand it and its copies to Strata. Instancing needs ABI 1.22.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <vector>

#include "leaf_pictures.h"
#include "strata/strata.h"

namespace streetkit {

constexpr uint32_t kPlantsMost = 8192;   // copies of one mesh

struct PlantMesh {
    std::vector<float> positions, normals, colors, uvs;
    std::vector<uint32_t> indices;
    size_t triangles() const { return indices.size() / 3; }

    // Without texture coordinates of its own a vertex is on the solid corner of its plant's picture, if it has one (leaf_pictures.h).
    uint32_t vertex(const std::array<float, 3>& p, std::array<float, 3> n, const std::array<float, 3>& rgb, const std::array<float, 2>& uv = {kSolidAt, kSolidAt}) {
        const float length = std::max(std::sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]), 1e-6f);
        positions.insert(positions.end(), p.begin(), p.end());
        for (float c : n) normals.push_back(c / length);
        colors.insert(colors.end(), rgb.begin(), rgb.end());
        uvs.insert(uvs.end(), uv.begin(), uv.end());
        return static_cast<uint32_t>(positions.size() / 3 - 1);
    }
    void quad(uint32_t a, uint32_t b, uint32_t c, uint32_t d) { indices.insert(indices.end(), {a, b, c, a, c, d}); }
};

// Whether this Strata can draw one mesh many times.
inline bool plantMeshesSupported() {
#if STRATA_ABI_MINOR >= 22
    return strata_abi_minor() >= 22;
#else
    return false;
#endif
}

// Which way the viewer looks. Strata draws every copy of an instanced mesh, in every shadow pass too, so the far plants that are
// out of view are left out when the copies are chosen. Without a direction none is.
struct PlantLook {
    float x = 0, z = 0;      // the way ahead in the world, a unit vector
    float cosHalf = -1;      // of the angle either side of it that is in view, with room to turn

    bool sees(float dx, float dz, float distance) const { return dx * x + dz * z >= cosHalf * distance; }
};
constexpr float kPlantTurn = 10;        // degrees the viewer turns before the plants are chosen again
constexpr float kPlantMargin = 16;      // degrees beyond the picture's edge that are still drawn: the turn, and a crown's width
constexpr float kPlantSteepest = 38;    // degrees: a view steeper than this has all round it in the picture

// For a camera that looks along `yaw` (a compass bearing, -z being north) and `pitch`, in degrees, with a picture `aspect` times as
// wide as it is high and `verticalFov` high.
inline PlantLook plantLook(float yaw, float pitch, float verticalFov, float aspect) {
    constexpr float kRadian = 3.14159265f / 180;
    if (std::fabs(pitch) > kPlantSteepest) return {};
    // Looking up or down widens the sweep of bearings in the picture.
    const float wide = std::tan(verticalFov * 0.5f * kRadian) * aspect, flat = std::cos(std::min(std::fabs(pitch) + verticalFov * 0.5f, 80.0f) * kRadian) / std::cos(verticalFov * 0.5f * kRadian);
    const float half = std::atan(wide / std::max(flat, 0.05f)) / kRadian + kPlantMargin;
    if (half >= 180) return {};
    return {std::sin(yaw * kRadian), -std::cos(yaw * kRadian), std::cos(half * kRadian)};
}

// Where the plants around the viewer were last chosen, and when they have to be chosen again.
class PlantWindow {
public:
    static constexpr float kStep = 4.0f;   // metres the viewer moves before that
    void invalidate() { stale_ = true; }   // a tile came or went
    void look(const PlantLook& l) { look_ = l; }
    const PlantLook& look() const { return look_; }
    bool due(float x, float z, float reach) const {
        const float turned = look_.x * chosenFor_.x + look_.z * chosenFor_.z;
        if (std::fabs(look_.cosHalf - chosenFor_.cosHalf) > 0.05f || (look_.cosHalf > -1 && turned < std::cos(kPlantTurn * 3.14159265f / 180))) return true;
        return stale_ || std::hypot(x - x_, z - z_) > kStep || std::fabs(reach - reach_) > 0.1f * reach_;
    }
    void chosen(float x, float z, float reach) {
        x_ = x, z_ = z, reach_ = reach;
        chosenFor_ = look_;
        stale_ = false;
    }

private:
    bool stale_ = true;
    PlantLook look_, chosenFor_;
    float x_ = 0, z_ = 0, reach_ = 0;
};

#if STRATA_ABI_MINOR >= 22
// One more copy: where the mesh's x, y and z go, and its foot.
inline void putPlant(std::vector<StrataMeshInstance>& out, const std::array<float, 3>& x, const std::array<float, 3>& y, const std::array<float, 3>& z,
                     const std::array<float, 3>& at, const float tint[4]) {
    StrataMeshInstance i{};
    for (size_t k = 0; k < 3; ++k) i.model[k] = x[k], i.model[4 + k] = y[k], i.model[8 + k] = z[k], i.model[12 + k] = at[k];
    i.model[15] = 1;
    for (size_t k = 0; k < 4; ++k) i.tint[k] = tint[k];
    out.push_back(i);
}

inline bool plantComplaint(const char* what) {
    std::fprintf(stderr, "streetkit: %s: %s\n", what, strata_last_error());
    return false;
}

// A card for a picture of leaves: two triangles about `at`, `across` and `along` from one edge to the other.
inline void addLeafCard(PlantMesh& m, const std::array<float, 3>& at, const std::array<float, 3>& across, const std::array<float, 3>& along, const std::array<float, 3>& n, const std::array<float, 3>& rgb) {
    const std::array<float, 3> lit = {rgb[0] / kLeafMean, rgb[1] / kLeafMean, rgb[2] / kLeafMean};
    const auto corner = [&](float u, float v) {
        return m.vertex({at[0] + (u - 0.5f) * across[0] + (v - 0.5f) * along[0], at[1] + (u - 0.5f) * across[1] + (v - 0.5f) * along[1], at[2] + (u - 0.5f) * across[2] + (v - 0.5f) * along[2]}, n, lit,
                        {kCardFrom + (1 - kCardFrom) * u, kCardFrom + (1 - kCardFrom) * v});
    };
    const uint32_t a = corner(0, 0), b = corner(1, 0), c = corner(1, 1), d = corner(0, 1);
    m.quad(a, b, c, d);
}

// A picture of leaves on the GPU, or 0: its plant is then drawn with whole cards.
inline uint32_t plantPicture(StrataEngine* engine, const LeafPicture& p) {
    uint32_t id = 0;
    if (strata_create_texture_rgba8(engine, p.wide, p.high, p.rgba.data(), STRATA_TEXTURE_MIPMAPS, &id) != STRATA_OK) plantComplaint("leaf picture");
    return id;
}

// Uploads the meshes, all or none of them, each with its picture or 0. Both faces are drawn: a leaf is one layer of triangles.
template <size_t N>
bool addPlantMeshes(StrataEngine* engine, const char* what, const std::array<PlantMesh, N>& meshes, uint32_t (&ids)[N], const std::array<uint32_t, N>& pictures = {}) {
    for (size_t k = 0; k < N; ++k) {
        StrataTexturedMesh mesh{};
        mesh.mesh.positions = meshes[k].positions.data();
        mesh.mesh.normals = meshes[k].normals.data();
        mesh.mesh.colors = meshes[k].colors.data();
        mesh.mesh.indices = meshes[k].indices.data();
        mesh.mesh.vertex_count = static_cast<int32_t>(meshes[k].positions.size() / 3);
        mesh.mesh.index_count = static_cast<int32_t>(meshes[k].indices.size());
        mesh.texture = pictures[k];
        if (pictures[k]) mesh.uvs = meshes[k].uvs.data();
        StrataMaterial leaf{};
        leaf.alpha_cutoff = pictures[k] ? kLeafCut : 0;
        leaf.flags = STRATA_MATERIAL_DOUBLE_SIDED;
        leaf.normal_scale = 1;
        if (strata_add_instanced_mesh(engine, &mesh, kPlantsMost, &ids[k]) != STRATA_OK || strata_set_mesh_material(engine, ids[k], &leaf) != STRATA_OK) {
            plantComplaint(what);
            for (size_t j = 0; j <= k; ++j) {
                if (ids[j] != 0) strata_remove_mesh(engine, ids[j]);
                ids[j] = 0;
            }
            return false;
        }
    }
    return true;
}

// Replaces the copies of one mesh.
inline bool setPlants(StrataEngine* engine, const char* what, uint32_t id, const std::vector<StrataMeshInstance>& list) {
    const uint32_t count = static_cast<uint32_t>(std::min(list.size(), static_cast<size_t>(kPlantsMost)));
    return strata_set_mesh_instances(engine, id, list.data(), count) == STRATA_OK || plantComplaint(what);
}
#endif

}  // namespace streetkit

// What the plants that are drawn as instanced meshes share (palms.h, broad_trees.h): a mesh while it is built, and the calls that
// hand it and its copies to Strata. Instancing needs ABI 1.22.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <vector>

#include "strata/strata.h"

namespace streetkit {

constexpr uint32_t kPlantsMost = 8192;   // copies of one mesh

struct PlantMesh {
    std::vector<float> positions, normals, colors;
    std::vector<uint32_t> indices;
    size_t triangles() const { return indices.size() / 3; }

    uint32_t vertex(const std::array<float, 3>& p, std::array<float, 3> n, const std::array<float, 3>& rgb) {
        const float length = std::max(std::sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]), 1e-6f);
        positions.insert(positions.end(), p.begin(), p.end());
        for (float c : n) normals.push_back(c / length);
        colors.insert(colors.end(), rgb.begin(), rgb.end());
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

// Where the plants around the viewer were last chosen, and when they have to be chosen again.
class PlantWindow {
public:
    static constexpr float kStep = 4.0f;   // metres the viewer moves before that
    void invalidate() { stale_ = true; }   // a tile came or went
    bool due(float x, float z, float reach) const {
        return stale_ || std::hypot(x - x_, z - z_) > kStep || std::fabs(reach - reach_) > 0.1f * reach_;
    }
    void chosen(float x, float z, float reach) {
        x_ = x, z_ = z, reach_ = reach;
        stale_ = false;
    }

private:
    bool stale_ = true;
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

// Uploads the meshes, all or none of them. Both faces are drawn: a leaf is one layer of triangles.
template <size_t N>
bool addPlantMeshes(StrataEngine* engine, const char* what, const std::array<PlantMesh, N>& meshes, uint32_t (&ids)[N]) {
    for (size_t k = 0; k < N; ++k) {
        StrataTexturedMesh mesh{};
        mesh.mesh.positions = meshes[k].positions.data();
        mesh.mesh.normals = meshes[k].normals.data();
        mesh.mesh.colors = meshes[k].colors.data();
        mesh.mesh.indices = meshes[k].indices.data();
        mesh.mesh.vertex_count = static_cast<int32_t>(meshes[k].positions.size() / 3);
        mesh.mesh.index_count = static_cast<int32_t>(meshes[k].indices.size());
        StrataMaterial leaf{};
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

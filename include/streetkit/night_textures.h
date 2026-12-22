// What the night meshes (night.h) share between Stream and StreamV2: the two textures that fade the lit windows and the lamp
// pools in, and the call that hands a glow mesh to Strata. Both streams keep a tile's night meshes with the tile and change only
// the alpha of these textures through the dusk.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

#include "night.h"
#include "strata/strata.h"

namespace streetkit {

constexpr int kNightSteps = 64;   // how finely the night level is quantised: a step is one small texture upload

// The night level as a whole step, 0 by day to kNightSteps.
inline int nightStepOf(float level) { return static_cast<int>(std::lround(std::clamp(level, 0.0f, 1.0f) * kNightSteps)); }

// The pool and window textures. Both are alpha over white, and the meshes' colours supply the warmth.
struct NightTextures {
    uint32_t pool = 0, windows = 0;   // 0 until created

    bool created() const { return pool != 0; }

    // Creates the textures, or rewrites them, for the night step. Returns false when Strata refuses.
    bool write(StrataEngine* engine, int step) {
        constexpr int kPoolTexels = 32;
        constexpr float kPoolStrength = 0.5f;
        const float level = static_cast<float>(step) / kNightSteps;
        std::vector<uint8_t> poolPixels(kPoolTexels * kPoolTexels * 4, 255), windowPixels(kWindowStages * 4, 255);
        for (int y = 0; y < kPoolTexels; ++y) {
            for (int x = 0; x < kPoolTexels; ++x) {
                const float u = (static_cast<float>(x) + 0.5f) / kPoolTexels * 2 - 1, v = (static_cast<float>(y) + 0.5f) / kPoolTexels * 2 - 1;
                poolPixels[static_cast<size_t>(y * kPoolTexels + x) * 4 + 3] = static_cast<uint8_t>(255 * poolShape(std::hypot(u, v)) * kPoolStrength * level);
            }
        }
        for (int i = 0; i < kWindowStages; ++i) windowPixels[static_cast<size_t>(i) * 4 + 3] = static_cast<uint8_t>(255 * windowStageLevel(i, level));
        if (!created())
            return strata_create_texture_rgba8(engine, kPoolTexels, kPoolTexels, poolPixels.data(), STRATA_TEXTURE_CLAMP_U | STRATA_TEXTURE_CLAMP_V, &pool) == STRATA_OK &&
                   strata_create_texture_rgba8(engine, kWindowStages, 1, windowPixels.data(), STRATA_TEXTURE_NEAREST, &windows) == STRATA_OK;
        return strata_update_texture_rgba8(engine, pool, 0, 0, kPoolTexels, kPoolTexels, poolPixels.data()) == STRATA_OK &&
               strata_update_texture_rgba8(engine, windows, 0, 0, kWindowStages, 1, windowPixels.data()) == STRATA_OK;
    }
};

// Adds a glow mesh (unlit, translucent, textured) to Strata. The caller checks the status for the mesh limit.
inline StrataStatus addGlowMesh(StrataEngine* engine, const GlowMesh& g, uint32_t texture, uint32_t* id) {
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
    return strata_add_textured_mesh(engine, &mesh, id);
}

}  // namespace streetkit

// How many of Strata's meshes a view may spend on each tile's ground. Pure: tested without a GPU.
//
// Strata holds a fixed number of meshes (256). A tile takes one per piece of terrain (see terrain_mesh.h), one or more
// for its buildings and two more at night, so the finer the ground is cut the fewer tiles fit. A short view has few
// tiles and can cut each finely, which keeps every upload step short; a long view has many tiles and has to cut them
// coarsely, or the scene is full before it is complete and nothing is drawn.
//
// The count depends only on the view (its radius, the tile size, the map), never on what is loaded at the moment, so
// it does not change while a walker moves about: every tile of a view is cut the same way.
#pragma once

#include <algorithm>
#include <cmath>

namespace streetkit {

// What a tile takes besides its ground: the three meshes the tile files hold (every tile of Fort Collins has exactly
// these). A tile with more is still let in while there is room (see Stream); the ground is planned around this.
constexpr int kBudgetOtherMeshes = 3;
// Format v2 tiles have a fourth: the skirt that hangs from the tile's edges (see lod.h, drawCapacity).
constexpr int kBudgetSkirtMeshes = 1;
// The nearest tiles get lit windows and lamp pools at night: two meshes each. Room is kept for this many.
constexpr int kBudgetNightTiles = 8;
constexpr int kBudgetNightMeshes = 2;

// The most tiles that can be held at once around a viewer: those within the load radius wherever in its tile the
// viewer stands (the worst place for the count), and the ring that stays until the unload radius, thinly. Never more
// than the map has or `maxTiles` allows.
inline int tilesInView(float loadRadius, float unloadRadius, float tileSize, int available, int maxTiles) {
    const double size = std::max(1.0, static_cast<double>(tileSize));
    const double reach = static_cast<double>(loadRadius) + (std::max(unloadRadius, loadRadius) - static_cast<double>(loadRadius)) * 0.5;
    const int span = static_cast<int>(std::ceil(reach / size)) + 2;
    int most = 1;
    for (double fx : {0.0, 0.5}) {
        for (double fy : {0.0, 0.5}) {
            int n = 0;
            for (int ix = -span; ix <= span; ++ix) {
                for (int iy = -span; iy <= span; ++iy) {
                    const double dx = std::max({ix * size - fx * size, 0.0, fx * size - (ix * size + size)});
                    const double dy = std::max({iy * size - fy * size, 0.0, fy * size - (iy * size + size)});
                    if (std::hypot(dx, dy) <= reach) ++n;
                }
            }
            most = std::max(most, n);
        }
    }
    return std::max(1, std::min({most, std::max(1, available), std::max(1, maxTiles)}));
}

// The pieces each tile's ground may be cut into, at most `wanted` and at least 1, so that `tiles` tiles with their
// buildings and the night meshes of the nearest still fit in `meshLimit` meshes with `reserved` kept for the host.
inline int terrainBandsFor(int wanted, int tiles, int meshLimit, int reserved) {
    tiles = std::max(1, tiles);
    const int night = kBudgetNightMeshes * std::min(tiles, kBudgetNightTiles);
    const int perTile = (meshLimit - reserved - night) / tiles - kBudgetOtherMeshes;
    return std::clamp(perTile, 1, std::max(1, wanted));
}

}  // namespace streetkit

// What a camera would draw from a format v2 tile set: `lod_view <folder> <east> <north> <height> [threshold px [heading pitch]]`.
// Walks down from the root fetching only the subtree manifests the plan asks for, then lists the tiles of the cut by
// level with their bytes. Everything is taken as ready, so this is the picture once loading has finished. With a heading
// (degrees clockwise from north) and a pitch (degrees, negative looking down) the camera's frustum culls what it cannot
// see, as a game's does; without them every direction counts as seen.
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <map>
#include <set>
#include <string>

#include "directory_tile_source.h"
#include "lod.h"
#include "manifest_v2.h"

using namespace streetkit::v2;

// The camera's look for a heading and a pitch in degrees; the screen's up leans back over the camera as it tips down.
LodLook lookAt(double headingDegrees, double pitchDegrees) {
    const double rad = 3.14159265358979323846 / 180.0, heading = headingDegrees * rad, pitch = pitchDegrees * rad;
    const double east = std::sin(heading), north = std::cos(heading);
    LodLook look;
    look.forward[0] = east * std::cos(pitch), look.forward[1] = north * std::cos(pitch), look.forward[2] = std::sin(pitch);
    look.up[0] = -east * std::sin(pitch), look.up[1] = -north * std::sin(pitch), look.up[2] = std::cos(pitch);
    return look;
}

int main(int argc, char** argv) {
    if (argc < 5) {
        std::fprintf(stderr, "usage: lod_view <folder> <east> <north> <height above datum> [threshold px [heading pitch]]\n");
        return 2;
    }
    const std::string folder = argv[1];
    std::ifstream in(folder + "/manifest2.txt");
    RootManifest root;
    std::string error;
    if (!parseRootManifest(std::string(std::istreambuf_iterator<char>(in), {}), root, &error)) return std::fprintf(stderr, "manifest2.txt: %s\n", error.c_str()), 1;

    DirectoryTileSource source(folder);
    TileTree tree(root);
    LodView view;
    view.east = std::atof(argv[2]), view.north = std::atof(argv[3]), view.height = std::atof(argv[4]);
    view.verticalFov = 60.0 * 3.14159265358979323846 / 180.0;
    if (argc > 5) view.sseThresholdPx = std::atof(argv[5]);
    if (argc > 7) view.look = lookAt(std::atof(argv[6]), std::atof(argv[7]));

    size_t manifestBytes = 0;
    int manifests = 0;
    std::set<TileId> ready;   // everything the manifests list
    LodPlan plan;
    for (;;) {
        plan = planLod(tree, view, ready);
        if (plan.fetchSubtrees.empty()) break;
        for (const SubtreeRequest& request : plan.fetchSubtrees) {
            std::vector<char> bytes;
            Subtree subtree;
            if (source.request(Blob::Subtree, request.ref.hash, bytes, &error) != Fetch::Ready ||
                !parseSubtree(std::string(bytes.begin(), bytes.end()), subtree, &error))
                return std::fprintf(stderr, "subtree: %s\n", error.c_str()), 1;
            tree.addSubtree(subtree);
            for (const TileEntry& t : subtree.tiles) ready.insert(t.id);
            manifestBytes += bytes.size();
            ++manifests;
        }
    }
    std::map<int, std::pair<int, size_t>> byLevel;
    size_t total = 0;
    for (const TileId& id : plan.draw) {
        byLevel[id.level].first++;
        byLevel[id.level].second += tree.find(id)->bytes;
        total += tree.find(id)->bytes;
    }
    std::printf("%d levels, camera (%.0f, %.0f) %.0f m up, threshold %.0f px\n", root.levels, view.east, view.north, view.height, view.sseThresholdPx);
    for (const auto& [level, count] : byLevel)
        std::printf("  level %d: %3d tiles, %9zu bytes\n", level, count.first, count.second);
    std::printf("draws %zu tiles, %zu bytes; fetched %d subtree manifests, %zu bytes\n", plan.draw.size(), total, manifests, manifestBytes);
    return 0;
}

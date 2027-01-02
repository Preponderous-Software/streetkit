// Coconut palms, drawn as instanced meshes: a slender, curved trunk and a crown of drooping fronds. Strata's primitives
// cannot be tilted, so a palm cannot be made of them the way the other trees are (tree_items.h); one small mesh drawn many
// times is also cheaper than a few spheres. Three meshes serve every palm: a trunk and a crown for the ones near the viewer,
// and one simple palm for the rest. A Strata older than ABI 1.22 has no instancing, and there a palm is a trunk with a flat crown of
// spheres like any other tree. Shared by the tile streams of format v1 and v2.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <vector>

#include "strata/strata.h"

#include "plant_mesh.h"
#include "tile.h"
#include "tree_items.h"

namespace streetkit {

constexpr float kPalmBend = 0.075f;        // how far the top of a trunk stands from its foot by its curve, as a share of its height
constexpr float kPalmLean = 0.085f;        // and at most by its lean
constexpr float kPalmApex = 0.42f;         // the crown rises this many crown radii over the top of the trunk
constexpr float kPalmDetail = 75.0f;       // metres: nearer palms have all their fronds
constexpr float kPalmReach = 1.6f;         // palms are cheap, so they are drawn this many times as far as other trees
constexpr int kPalmFronds = 16, kPalmFarFronds = 9;

// Where one palm stands and how it differs from the next, all from its place, so that a tile reloads the same.
struct Palm {
    float x, y, z, height, radius, r, g, b;
    float turn, lean;                      // radians about its trunk, and the lean as a share of its height
    float trunkHeight() const { return std::max(height - kPalmApex * radius, height * 0.6f); }
    // The middle of the trunk at a share of its height, as an offset from its foot.
    std::array<float, 3> trunkAt(float share) const {
        const float h = trunkHeight(), out = (kPalmBend * share * share + lean * share) * h;
        return {out * std::cos(turn), share * h, -out * std::sin(turn)};
    }
};

inline Palm palmOf(const Tree& t, float offsetX, float offsetZ) {
    const float first = treeHash(t.x, t.z), second = treeHash(t.z + 3.0f, t.x);
    return {t.x + offsetX, t.y, t.z + offsetZ, t.height, t.crownRadius(), t.r, t.g, t.b, 6.2832f * first, kPalmLean * (second - 0.15f)};
}

using PalmMesh = PlantMesh;

// A trunk `tall` metres tall, bent toward +x by kPalmBend, `radius` thick at the foot; the matrix leans it further.
inline void addPalmTrunk(PalmMesh& m, int sides, int rings, float radius, float tall, float bend, const std::array<float, 3>& bark) {
    const uint32_t first = static_cast<uint32_t>(m.positions.size() / 3);
    for (int i = 0; i <= rings; ++i) {
        const float s = static_cast<float>(i) / static_cast<float>(rings);
        const float thick = radius * (0.62f + 0.38f * (1 - s) * (1 - s) * (1 - s) + (i == 0 ? 0.25f : 0.0f));   // a swollen foot
        const float light = i % 2 == 0 ? 1.0f : 0.86f;                                                     // the rings of old fronds
        for (int k = 0; k < sides; ++k) {
            const float a = 6.2831853f * static_cast<float>(k) / static_cast<float>(sides), c = std::cos(a), n = std::sin(a);
            m.vertex({bend * s * s + thick * c, s * tall, thick * n}, {c, 0, n}, {bark[0] * light, bark[1] * light, bark[2] * light});
        }
    }
    const auto at = [&](int ring, int k) { return first + static_cast<uint32_t>(ring * sides + k % sides); };
    for (int i = 0; i < rings; ++i)
        for (int k = 0; k < sides; ++k) m.quad(at(i, k), at(i + 1, k), at(i + 1, k + 1), at(i, k + 1));
}

// A crown whose fronds reach about one metre out from (0, foot, 0), `tall` times as high as it is wide. Each frond leaves the
// top of the trunk at its own angle, the young ones up and the old ones down, and bends under its weight; it is folded along
// its rib, so it catches the light on both halves, and `teeth` cuts its edge into leaflets.
inline void addPalmCrown(PalmMesh& m, int fronds, int segments, bool teeth, float foot, float tall) {
    for (int f = 0; f < fronds; ++f) {
        const float age = (static_cast<float>(f) + 0.5f) / static_cast<float>(fronds);         // 0 the youngest, 1 the oldest
        const float turn = 2.39996f * static_cast<float>(f), c = std::cos(turn), s = std::sin(turn);
        const float wobble = 0.12f * std::sin(5.1f * static_cast<float>(f));
        float angle = 1.12f - 1.35f * age + wobble;                                           // above the horizon at the trunk
        const float bend = 1.75f - 0.55f * age, length = 1.24f - 0.10f * age + 0.5f * wobble, step = length / static_cast<float>(segments);
        const float shade = 1.12f - 0.42f * age;                                              // the old ones hang in the shade
        const float dry = age > 0.93f ? 1.0f : 0.0f;                                          // and the oldest are turning brown
        float out = 0.015f, up = 0;
        std::array<uint32_t, 3> last{};
        const int points = teeth ? segments * 2 : segments;
        for (int i = 0; i <= points; ++i) {
            const float t = static_cast<float>(i) / static_cast<float>(points);
            const float full = 0.185f * std::pow(std::sin(3.14159f * std::min(0.06f + 0.94f * t, 1.0f)), 0.6f) * (1.0f - 0.35f * t);
            const float wide = teeth && i % 2 == 1 ? full * 0.62f : full, droop = 0.55f * wide;
            const float nx = -std::sin(angle), ny = std::cos(angle);
            const std::array<float, 3> green = {shade * (0.95f + 0.35f * t + 0.9f * dry), shade * (0.95f + 0.2f * t), shade * (0.9f + 0.1f * t)};
            const auto place = [&](float side, float drop) {
                const float x = out * c - side * s, z = out * s + side * c;
                return std::array<float, 3>{x, foot + (up - drop) * tall, z};
            };
            const auto normal = [&](float side) { return std::array<float, 3>{0.6f * (nx * c - side * s), 0.6f * ny + 0.55f, 0.6f * (nx * s + side * c)}; };
            const uint32_t left = m.vertex(place(-wide, droop), normal(-0.5f), green), rib = m.vertex(place(0, 0), normal(0), {green[0] * 1.15f, green[1] * 1.1f, green[2]}),
                           right = m.vertex(place(wide, droop), normal(0.5f), green);
            if (i > 0) {
                m.quad(last[0], left, rib, last[1]);
                m.quad(last[1], rib, right, last[2]);
            }
            last = {left, rib, right};
            const float move = step * static_cast<float>(segments) / static_cast<float>(points);
            out += std::cos(angle) * move;
            up += std::sin(angle) * move;
            angle -= bend / static_cast<float>(points);
        }
    }
}

constexpr std::array<float, 3> kPalmBark = {0.21f, 0.165f, 0.12f};

// The same crown of fronds that lie on cards, for the picture of a frond (leaf_pictures.h): folded along the rib, in `segments` pieces.
inline void addPalmCards(PalmMesh& m, int fronds, int segments) {
    for (int f = 0; f < fronds; ++f) {
        const float age = (static_cast<float>(f) + 0.5f) / static_cast<float>(fronds), turn = 2.39996f * static_cast<float>(f), c = std::cos(turn), s = std::sin(turn);
        const float wobble = 0.12f * std::sin(5.1f * static_cast<float>(f)), bend = 1.75f - 0.55f * age, length = 1.24f - 0.10f * age + 0.5f * wobble, step = length / static_cast<float>(segments);
        const float shade = (1.16f - 0.42f * age) / kLeafMean, dry = age > 0.93f ? 1.0f : 0.0f;
        float angle = 1.12f - 1.35f * age + wobble, out = 0.015f, up = 0;
        std::array<uint32_t, 3> last{};
        for (int i = 0; i <= segments; ++i) {
            const float t = static_cast<float>(i) / static_cast<float>(segments), u = kCardFrom + (1 - kCardFrom) * t;
            const float wide = 0.255f * std::pow(std::sin(3.14159f * (0.10f + 0.80f * t)), 0.6f) * (1.0f - 0.35f * t), droop = 0.62f * wide;   // the leaflets hang
            const float nx = -std::sin(angle), ny = std::cos(angle);
            const std::array<float, 3> green = {shade * (0.95f + 0.35f * t + 0.9f * dry), shade * (0.95f + 0.2f * t), shade * (0.9f + 0.1f * t)};
            const auto corner = [&](float side, float drop, float fold, float v) {
                return m.vertex({out * c - side * s, up - drop, out * s + side * c}, {0.6f * (nx * c - fold * s), 0.6f * ny + 0.55f, 0.6f * (nx * s + fold * c)}, green, {u, v});
            };
            const std::array<uint32_t, 3> now = {corner(-wide, droop, -0.5f, kCardFrom), corner(0, 0, 0, (1 + kCardFrom) / 2), corner(wide, droop, 0.5f, 1)};
            if (i > 0) {
                m.quad(last[0], now[0], now[1], last[1]);
                m.quad(last[1], now[1], now[2], last[2]);
            }
            last = now;
            out += std::cos(angle) * step;
            up += std::sin(angle) * step;
            angle -= bend / static_cast<float>(segments);
        }
    }
}

inline PalmMesh palmTrunkMesh() {
    PalmMesh m;
    addPalmTrunk(m, 6, 7, 0.0128f, 1, kPalmBend, kPalmBark);
    return m;
}

inline PalmMesh palmCrownMesh() {
    PalmMesh m;
    addPalmCards(m, kPalmFronds, 6);
    return m;
}

// The whole of a palm that is far off, one crown radius wide and one metre tall. Its colours are the crown's; the trunk's are divided by
// an ordinary crown's, which the instance's tint multiplies back.
inline PalmMesh palmFarMesh() {
    constexpr float kFoot = 0.9f;   // of the crown, as a share of the height
    PalmMesh m;
    addPalmTrunk(m, 3, 2, 0.06f, kFoot, 0, {1.9f, 0.85f, 1.9f});
    addPalmCrown(m, kPalmFarFronds, 2, false, kFoot, 0.24f);
    return m;
}

// The palms around the viewer, on the GPU. Nothing is uploaded until the first palm, and an update without one costs nothing.
class PalmField {
public:
    // Whether this Strata can draw one mesh many times; without it the caller draws palmItems.
    static bool supported() { return plantMeshesSupported(); }
    int meshes() const { return ready_ ? 3 : 0; }
    int near() const { return near_; }          // drawn with all their fronds
    int far() const { return far_; }
    // The palms changed: a tile came or went.
    void look(const PlantLook& l) { window_.look(l); }
    void invalidate() { window_.invalidate(); }
    // The engine's meshes are gone, with its context.
    void forget() { *this = PalmField{}; }
    bool due(float x, float z, float reach) const { return window_.due(x, z, reach); }

    // Shows the palms within `reach` of (x, z). `each(visit)` calls visit(palm) for every palm in memory. False when Strata refused a mesh.
    template <typename Each>
    bool show(StrataEngine* engine, float x, float z, float reach, const Each& each) {
#if STRATA_ABI_MINOR >= 22
        if (!due(x, z, reach)) return true;
        trunks_.clear();
        crowns_.clear();
        distant_.clear();
        each([&](const Palm& p) {
            const float d = std::hypot(p.x - x, p.z - z);
            if (d > reach || (d > kPalmDetail && !window_.look().sees(p.x - x, p.z - z, d))) return;
            const std::array<float, 3> top = p.trunkAt(1);
            const float h = p.trunkHeight(), c = std::cos(p.turn), s = std::sin(p.turn), lean = p.lean * h;
            const float tint[4] = {p.r, p.g, p.b, 1};
            if (d <= kPalmDetail) {
                putPlant(trunks_, {h * c, 0, -h * s}, {lean * c, h, -lean * s}, {h * s, 0, h * c}, {p.x, p.y, p.z}, kPalmPlain);
                putPlant(crowns_, {p.radius * c, 0, -p.radius * s}, {0, p.radius, 0}, {p.radius * s, 0, p.radius * c}, {p.x + top[0], p.y + top[1], p.z + top[2]}, tint);
            } else {
                putPlant(distant_, {p.radius * c, 0, -p.radius * s}, {top[0], p.height, top[2]}, {p.radius * s, 0, p.radius * c}, {p.x, p.y, p.z}, tint);
            }
        });
        if (!ready_ && trunks_.empty() && distant_.empty()) return true;
        if (!ready_ && !addPlantMeshes(engine, "palms", std::array<PalmMesh, 3>{palmTrunkMesh(), palmCrownMesh(), palmFarMesh()}, ids_, {0, plantPicture(engine, frondPicture()), 0})) return false;
        ready_ = true;
        if (!setPlants(engine, "palms", ids_[0], trunks_) || !setPlants(engine, "palms", ids_[1], crowns_) || !setPlants(engine, "palms", ids_[2], distant_)) return false;
        near_ = static_cast<int>(crowns_.size());
        far_ = static_cast<int>(distant_.size());
        window_.chosen(x, z, reach);
        return true;
#else
        (void)engine, (void)x, (void)z, (void)reach, (void)each;
        return false;
#endif
    }

private:
    static constexpr float kPalmPlain[4] = {1, 1, 1, 1};

    PlantWindow window_;
    bool ready_ = false;
    int near_ = 0, far_ = 0;
    uint32_t ids_[3] = {0, 0, 0};
#if STRATA_ABI_MINOR >= 22
    std::vector<StrataMeshInstance> trunks_, crowns_, distant_;
#endif
};

}  // namespace streetkit

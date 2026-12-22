// The buses of a transit file (transit.h) drawn as buses, for any game on streetkit: a box body in the route's colour with
// a white roof, windows and four wheels, on the ground, turned the way it drives. Placing them is pure and tested without
// a GPU; a small fixed pool of Strata meshes then holds the nearest ones.
//
// A bus is a mesh and not a primitive because primitives cannot turn, and a street that is not square to the map would
// have every bus sideways. The pool is why the cost is bounded: a host adds kBusMeshes to its reserved meshes
// (StreamConfig::reservedMeshes) and the view never takes more. Buses further than the reach, or on a tile that has not
// arrived, are not drawn.
//
//     TransitView buses;
//     buses.update(transit, date, secondsAfterMidnight, stream, walker.x, walker.z);   // every frame; it is cheap
//     buses.upload(engine, transit);                                                    // before the frame's submits
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <string>
#include <vector>

#include <strata/strata.h>

#include "tile_stream.h"
#include "transit.h"

namespace streetkit::app {

constexpr int kBusMeshes = 12;             // the most buses drawn at once, and the meshes a host sets aside for them
constexpr float kBusReach = 450;           // metres: further than this a bus is a few pixels
constexpr float kBusLength = 12, kBusWidth = 2.6f, kBusHeight = 3.2f;
constexpr float kBusBay = 3.4f;            // metres between buses dwelling at one stop, side by side
constexpr float kBusSlopeSpan = 4.0f;      // metres ahead and behind the middle where the ground is read to tilt the bus

struct BusMesh {
    std::vector<float> positions, colors;  // xyz and linear rgb for each vertex, flat-shaded (no vertex is shared)
    std::vector<uint32_t> indices;         // triangles, counter-clockwise from outside
};

namespace detail {

inline float linearLight(uint8_t byte) { return std::pow(static_cast<float>(byte) / 255.0f, 2.2f); }

// Adds a box with its faces apart, so each face has its own flat normal. The bus faces -Z, the way north runs on the map.
inline void addBox(BusMesh& m, float x0, float x1, float y0, float y1, float z0, float z1, const float c[3]) {
    const float p[8][3] = {{x0, y0, z0}, {x1, y0, z0}, {x1, y1, z0}, {x0, y1, z0}, {x0, y0, z1}, {x1, y0, z1}, {x1, y1, z1}, {x0, y1, z1}};
    // Four corners a face, counter-clockwise seen from outside.
    const int faces[6][4] = {{1, 0, 3, 2}, {4, 5, 6, 7}, {0, 4, 7, 3}, {5, 1, 2, 6}, {3, 7, 6, 2}, {0, 1, 5, 4}};
    for (const auto& f : faces) {
        const uint32_t first = static_cast<uint32_t>(m.positions.size() / 3);
        for (int corner : f) {
            m.positions.insert(m.positions.end(), p[corner], p[corner] + 3);
            m.colors.insert(m.colors.end(), c, c + 3);
        }
        for (uint32_t i : {0u, 1u, 2u, 0u, 2u, 3u}) m.indices.push_back(first + i);
    }
}

// A wheel: an eight-sided prism whose axis runs across the bus, centred at (x, radius, z).
inline void addWheel(BusMesh& m, float x, float z, float radius, float halfWidth, const float c[3]) {
    constexpr int sides = 8;
    constexpr float tau = 6.28318531f;
    auto ring = [&](int i, float side) { return std::array<float, 3>{x + side, radius + radius * std::sin(tau * i / sides), z + radius * std::cos(tau * i / sides)}; };
    auto push = [&](const std::array<float, 3>& v) {
        m.positions.insert(m.positions.end(), v.begin(), v.end());
        m.colors.insert(m.colors.end(), c, c + 3);
    };
    for (int i = 0; i < sides; ++i) {  // the tread, one flat quad a side
        const uint32_t first = static_cast<uint32_t>(m.positions.size() / 3);
        for (const auto& v : {ring(i, -halfWidth), ring(i, halfWidth), ring(i + 1, halfWidth), ring(i + 1, -halfWidth)}) push(v);
        for (uint32_t k : {0u, 1u, 2u, 0u, 2u, 3u}) m.indices.push_back(first + k);
    }
    for (float side : {-halfWidth, halfWidth}) {  // the two faces, as fans about the hub
        const uint32_t hub = static_cast<uint32_t>(m.positions.size() / 3);
        push({x + side, radius, z});
        for (int i = 0; i <= sides; ++i) push(ring(i, side));
        for (int i = 0; i < sides; ++i) {
            const uint32_t a = hub + 1 + static_cast<uint32_t>(i), b = a + 1;
            if (side > 0) m.indices.insert(m.indices.end(), {hub, a, b});
            else m.indices.insert(m.indices.end(), {hub, b, a});
        }
    }
}

}  // namespace detail

// A bus of the given sRGB colour, its middle at the origin on the ground. Windows are dark glass in a row of panes down each
// side and at the front and the back; the body is the route's colour and the roof is white.
inline BusMesh busMesh(uint8_t r, uint8_t g, uint8_t b) {
    BusMesh m;
    const float body[3] = {detail::linearLight(r), detail::linearLight(g), detail::linearLight(b)};
    const float roof[3] = {0.85f, 0.85f, 0.85f}, glass[3] = {0.02f, 0.03f, 0.05f}, tyre[3] = {0.012f, 0.012f, 0.012f};
    const float hw = kBusWidth / 2, hl = kBusLength / 2, base = 0.45f, top = kBusHeight - 0.15f, skin = 0.02f;
    detail::addBox(m, -hw, hw, base, top, -hl, hl, body);
    detail::addBox(m, -hw + 0.1f, hw - 0.1f, top, kBusHeight, -hl + 0.2f, hl - 0.2f, roof);
    // Each side has a row of panes with a pillar of body between them, so the windows do not read as one slot.
    constexpr int panes = 6;
    const float first = -hl + 1.3f, pane = (hl - 0.7f - first) / panes, pillar = 0.22f;
    for (float side : {-1.0f, 1.0f})
        for (int i = 0; i < panes; ++i)
            detail::addBox(m, side > 0 ? hw : -hw - skin, side > 0 ? hw + skin : -hw, 1.55f, 2.65f, first + pane * i + pillar / 2, first + pane * (i + 1) - pillar / 2, glass);
    detail::addBox(m, -hw + 0.2f, hw - 0.2f, 1.45f, 2.75f, -hl - skin, -hl, glass);  // the windscreen
    detail::addBox(m, -hw + 0.5f, hw - 0.5f, 1.9f, 2.6f, hl, hl + skin, glass);      // the back window
    for (float z : {-3.6f, 3.4f})
        for (float side : {-1.0f, 1.0f}) detail::addWheel(m, side * (hw - 0.05f), z, 0.5f, 0.14f, tyre);
    return m;
}

// Where one bus stands: the model matrix is column-major, for strata_set_mesh_transform.
struct BusPose {
    int route = 0;
    float x = 0, y = 0, z = 0, distance = 0;
    int stop = -1;         // Vehicle::stop: the stop it is at or heading to
    float toStop = 0;      // metres to it
    bool atStop = false;
    float matrix[16] = {};
};

// Turn `heading` (radians clockwise from north) about the vertical, then pitch up by `pitch`, then stand at (x, y, z).
// The bus faces -Z, which is north in Strata's world, so heading 0 needs no turn.
inline BusPose busPose(int route, float x, float y, float z, float heading, float pitch) {
    const float cy = std::cos(-heading), sy = std::sin(-heading), cx = std::cos(pitch), sx = std::sin(pitch);
    BusPose p;
    p.route = route;
    p.x = x, p.y = y, p.z = z;
    const float m[16] = {cy, 0, -sy, 0, sy * sx, cx, cy * sx, 0, sy * cx, -sx, cy * cx, 0, x, y, z, 1};
    std::copy(m, m + 16, p.matrix);
    return p;
}

// Which pool slot takes which bus. `held[s]` is the route slot s holds, or -1 when it holds nothing; `wanted` is the
// route of each bus to draw, nearest first, at most as many as there are slots. A bus keeps a slot that already has its
// route, so a bus that stays near does not have its mesh built again; the others take what is left, empty slots first.
// Returns a slot for each wanted bus.
inline std::vector<int> assignSlots(const std::vector<int>& held, const std::vector<int>& wanted) {
    std::vector<int> slotOf(wanted.size(), -1);
    std::vector<bool> taken(held.size(), false);
    for (size_t i = 0; i < wanted.size(); ++i) {
        for (size_t s = 0; s < held.size() && slotOf[i] < 0; ++s) {
            if (!taken[s] && held[s] == wanted[i]) slotOf[i] = static_cast<int>(s), taken[s] = true;
        }
    }
    for (int pass = 0; pass < 2; ++pass) {  // empty slots first, then any slot that is not in use
        for (size_t i = 0; i < wanted.size(); ++i) {
            for (size_t s = 0; s < held.size() && slotOf[i] < 0; ++s) {
                if (!taken[s] && (pass == 1 || held[s] < 0)) slotOf[i] = static_cast<int>(s), taken[s] = true;
            }
        }
    }
    return slotOf;
}

// At night a bus shows its lit windows and its lamps as glowing points (no meshes: the pool stays at kBusMeshes). `night` is
// 0 by day and 1 in the dark (night.h's nightLevel). The points are placed through the bus's own matrix, so they turn and
// tilt with it.
inline void addBusGlow(const BusPose& bus, float night, std::vector<StrataPoint>& out) {
    if (night <= 0) return;
    auto at = [&](float x, float y, float z, float size, float world, const float c[3], float alpha, uint32_t flags) {
        StrataPoint p{};
        for (int r = 0; r < 3; ++r) p.position[r] = bus.matrix[r] * x + bus.matrix[4 + r] * y + bus.matrix[8 + r] * z + bus.matrix[12 + r];
        p.size_pixels = size;
        p.world_diameter = world;
        std::copy(c, c + 3, p.color);
        p.color[3] = alpha * night;
        p.flags = flags;
        out.push_back(p);
    };
    const float cabin[3] = {1.0f, 0.82f, 0.5f}, lamp[3] = {1.0f, 0.93f, 0.75f}, tail[3] = {1.0f, 0.08f, 0.05f};
    const float hw = kBusWidth / 2, hl = kBusLength / 2;
    for (float side : {-1.0f, 1.0f})
        for (float z : {-3.4f, -1.2f, 1.0f, 3.2f}) at(side * (hw + 0.08f), 2.1f, z, 2, 1.1f, cabin, 0.85f, 0);  // the windows
    for (float side : {-0.8f, 0.8f}) {
        at(side, 0.95f, -hl - 0.1f, 4, 0.4f, lamp, 1.0f, 0);                  // the headlamps
        at(side, 0.95f, -hl - 0.6f, 12, 3.2f, lamp, 0.4f, STRATA_POINT_SOFT);  // and the glow about them
        at(side, 1.0f, hl + 0.05f, 3, 0.25f, tail, 0.9f, 0);
    }
}

class TransitView {
public:
    // Looks again at `seconds` after midnight on the local `date`: the buses within reach of (x, z) on tiles that have
    // arrived, the nearest kBusMeshes of them. Call each frame; the cost is the trips on the road at that time.
    void update(const Transit& transit, int date, double seconds, const Stream& stream, float x, float z, float night = 0) {
        poses_.clear();
        glow_.clear();
        std::vector<std::array<float, 2>> stopped;  // where the buses dwelling at a stop stand, so that a second does not stand in the first
        const double originEast = stream.east(0), originNorth = stream.north(0);
        for (const Vehicle& v : transit.vehiclesAt(date, seconds)) {
            float bx = static_cast<float>(v.east - originEast), bz = static_cast<float>(originNorth - v.north);
            if (v.atStop) {
                beside(bx, bz, v.heading, stopped);
                stopped.push_back({bx, bz});
            }
            const float distance = std::hypot(bx - x, bz - z);
            if (distance > kBusReach || !stream.walkable(bx, bz)) continue;
            poses_.push_back(poseOn(stream, v, bx, bz, distance));
        }
        std::sort(poses_.begin(), poses_.end(), [](const BusPose& a, const BusPose& b) { return a.distance < b.distance; });
        if (poses_.size() > static_cast<size_t>(kBusMeshes)) poses_.resize(kBusMeshes);
        for (const BusPose& p : poses_) addBusGlow(p, night, glow_);
    }

    // The buses to draw, nearest first.
    const std::vector<BusPose>& buses() const { return poses_; }
    // The lit windows and lamps of those buses at night, for strata_submit_points; empty by day.
    const std::vector<StrataPoint>& glow() const { return glow_; }

    // The nearest bus within `within` metres, or nullptr: for a line in the HUD.
    const BusPose* nearest(float within) const { return !poses_.empty() && poses_.front().distance <= within ? &poses_.front() : nullptr; }

    // Puts the pool where update() said, building a bus's mesh when its slot held another route. Returns false when
    // Strata refused a mesh (it is full: the host did not set kBusMeshes aside).
    bool upload(StrataEngine* engine, const Transit& transit) {
        std::vector<int> held(slots_.size()), wanted;
        for (size_t s = 0; s < slots_.size(); ++s) held[s] = slots_[s].id ? slots_[s].route : -1;
        for (const BusPose& p : poses_) wanted.push_back(p.route);
        const std::vector<int> slotOf = assignSlots(held, wanted);
        std::vector<bool> used(slots_.size(), false);
        bool ok = true;
        for (size_t i = 0; i < poses_.size(); ++i) {
            Slot& slot = slots_[static_cast<size_t>(slotOf[i])];
            used[static_cast<size_t>(slotOf[i])] = true;
            if (slot.id && slot.route != poses_[i].route) release(engine, slot);
            if (!slot.id && !build(engine, slot, poses_[i].route, transit)) {
                ok = false;
                continue;
            }
            strata_set_mesh_transform(engine, slot.id, poses_[i].matrix);
        }
        for (size_t s = 0; s < slots_.size(); ++s)
            if (!used[s] && slots_[s].id) release(engine, slots_[s]);  // a bus has gone: its mesh goes with it
        return ok;
    }

    // Takes every mesh back, before the engine goes or the world changes.
    void clear(StrataEngine* engine) {
        for (Slot& s : slots_) release(engine, s);
        poses_.clear();
    }

private:
    struct Slot {
        int route = -1;
        uint32_t id = 0;  // Strata's mesh id; 0 when the slot holds none
    };

    // Buses that dwell at one stop (a transit centre has many at once) are at one point of the timetable's. A bus that would
    // stand inside one already placed moves sideways, to the right of the road first and then the left, a bay's width each.
    static void beside(float& x, float& z, double heading, const std::vector<std::array<float, 2>>& placed) {
        const float rightX = std::cos(static_cast<float>(heading)), rightZ = std::sin(static_cast<float>(heading));
        const float homeX = x, homeZ = z;
        for (int step = 0; step <= static_cast<int>(placed.size()); ++step) {
            const float shift = (step % 2 ? 1.0f : -1.0f) * static_cast<float>((step + 1) / 2) * kBusBay;
            x = homeX + rightX * shift;
            z = homeZ + rightZ * shift;
            const bool free = std::none_of(placed.begin(), placed.end(), [&](const std::array<float, 2>& p) { return std::hypot(p[0] - x, p[1] - z) < kBusBay * 0.9f; });
            if (free) return;
        }
    }

    // The bus stands on the ground at its middle and tilts to the ground a few metres ahead and behind.
    static BusPose poseOn(const Stream& stream, const Vehicle& v, float x, float z, float distance) {
        const float dx = std::sin(static_cast<float>(v.heading)), dz = -std::cos(static_cast<float>(v.heading));
        const float front = stream.groundAt(x + dx * kBusSlopeSpan, z + dz * kBusSlopeSpan);
        const float back = stream.groundAt(x - dx * kBusSlopeSpan, z - dz * kBusSlopeSpan);
        BusPose p = busPose(v.route, x, (front + back) * 0.5f, z, static_cast<float>(v.heading), std::atan2(front - back, 2 * kBusSlopeSpan));
        p.distance = distance;
        p.stop = v.stop;
        p.toStop = static_cast<float>(v.toStop);
        p.atStop = v.atStop;
        return p;
    }

    static bool build(StrataEngine* engine, Slot& slot, int route, const Transit& transit) {
        const TransitRoute& r = transit.routes()[static_cast<size_t>(route)];
        const BusMesh m = busMesh(r.r, r.g, r.b);
        StrataMesh mesh{};
        mesh.positions = m.positions.data();
        mesh.colors = m.colors.data();
        mesh.indices = m.indices.data();
        mesh.vertex_count = static_cast<int32_t>(m.positions.size() / 3);
        mesh.index_count = static_cast<int32_t>(m.indices.size());
        mesh.color[3] = 1;
        if (strata_add_mesh(engine, &mesh, &slot.id) != STRATA_OK) {
            slot.id = 0;
            return false;
        }
        slot.route = route;
        return true;
    }

    static void release(StrataEngine* engine, Slot& slot) {
        if (slot.id) strata_remove_mesh(engine, slot.id);
        slot = Slot{};
    }

    std::vector<BusPose> poses_;
    std::vector<StrataPoint> glow_;
    std::vector<Slot> slots_ = std::vector<Slot>(kBusMeshes);
};

}  // namespace streetkit::app

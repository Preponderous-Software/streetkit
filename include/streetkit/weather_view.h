// The weather on screen, for the desktop viewer and the browser alike: a veil over the sky, and rain or snow falling around
// the viewer. The sun and ambient levels and the camera's far plane (haze) are the game's to hand to Strata from
// atmosphere(); the game draws lines() and points() with the rest of the frame.
//
// The veil is one mesh. Rain and snow are lines and points handed over each frame, so they take none of Strata's meshes
// and cost a thousand vertices a frame at most.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

#include <strata/strata.h>

#include "atmosphere.h"
#include "tile_stream.h"

namespace streetkit {

constexpr float kWeatherFadeSeconds = 2.0f;   // a change of weather comes on over this long, not at once
constexpr int kVeilRings = 14, kVeilSegments = 28;

// `a` moved toward `b` by the share t (0 stays at a, 1 is b). The kind of precipitation follows b as soon as it falls.
inline Atmosphere blendAtmosphere(const Atmosphere& a, const Atmosphere& b, float t) {
    auto mix = [&](float from, float to) { return from + (to - from) * t; };
    Atmosphere out = b;
    out.sunIntensity = mix(a.sunIntensity, b.sunIntensity);
    out.farPlane = mix(a.farPlane, b.farPlane);
    out.precipitation = mix(a.precipitation, b.precipitation);
    for (int c = 0; c < 3; ++c) {
        out.sunTint[c] = mix(a.sunTint[c], b.sunTint[c]);
        out.ambientTint[c] = mix(a.ambientTint[c], b.ambientTint[c]);
        out.ambientLift[c] = mix(a.ambientLift[c], b.ambientLift[c]);
    }
    for (int c = 0; c < 4; ++c) out.veil[c] = mix(a.veil[c], b.veil[c]);
    out.snowing = b.precipitation > 0 ? b.snowing : a.snowing;   // the last one to fall keeps its flakes while it fades
    return out;
}

class WeatherView {
public:
    // Makes the veil. False when Strata refuses it; the weather then draws without one.
    bool create(StrataEngine* engine) {
        engine_ = engine;
        veil_ = texture_ = 0;
        const uint8_t white[4] = {255, 255, 255, 0};
        if (!check(strata_create_texture_rgba8(engine, 1, 1, white, 0, &texture_), "veil texture")) return false;
        std::vector<float> pos, uv, col;
        std::vector<uint32_t> idx;
        for (int r = 0; r <= kVeilRings; ++r) {
            const float lat = 3.14159265f * (static_cast<float>(r) / kVeilRings - 0.5f);
            for (int s = 0; s <= kVeilSegments; ++s) {
                const float lon = 6.2831853f * static_cast<float>(s) / kVeilSegments;
                pos.insert(pos.end(), {std::cos(lat) * std::cos(lon), std::sin(lat), std::cos(lat) * std::sin(lon)});
                uv.insert(uv.end(), {0.5f, 0.5f});
                col.insert(col.end(), {1, 1, 1});
            }
        }
        const uint32_t row = kVeilSegments + 1;
        for (uint32_t r = 0; r < kVeilRings; ++r)
            for (uint32_t s = 0; s < kVeilSegments; ++s) idx.insert(idx.end(), {r * row + s, (r + 1) * row + s, r * row + s + 1, r * row + s + 1, (r + 1) * row + s, (r + 1) * row + s + 1});
        StrataTexturedMesh mesh{};
        mesh.mesh.positions = pos.data();
        mesh.mesh.colors = col.data();
        mesh.mesh.indices = idx.data();
        mesh.mesh.vertex_count = static_cast<int32_t>(pos.size() / 3);
        mesh.mesh.index_count = static_cast<int32_t>(idx.size());
        mesh.mesh.color[0] = mesh.mesh.color[1] = mesh.mesh.color[2] = mesh.mesh.color[3] = 1;
        mesh.uvs = uv.data();
        mesh.texture = texture_;
        mesh.flags = STRATA_MESH_UNLIT | STRATA_MESH_TRANSLUCENT;
        shownTexel_[0] = shownTexel_[1] = shownTexel_[2] = shownTexel_[3] = 0;
        return check(strata_add_textured_mesh(engine, &mesh, &veil_), "veil mesh");
    }

    // After the GPU was lost: the veil and its texture are gone.
    bool restart(StrataEngine* engine) { return create(engine); }

    // What the weather should become: the sky and the sun's height, and how far the game sees when the air is clear. The haze
    // thins with height, so that from the air there is still a view: the far plane is never under three times the height.
    void aim(Sky sky, float sunElevationDegrees, float clearFar, float heightAboveGround) {
        target_ = atmosphereFor(sky, sunElevationDegrees, clearFar);
        if (target_.farPlane < clearFar) target_.farPlane = std::min(clearFar, std::max(target_.farPlane, heightAboveGround * 3));
        daylight_ = smoothBetween(-6, 10, sunElevationDegrees);
        if (!started_) shown_ = target_;   // the first look has nothing to change from
        started_ = true;
    }

    // Every frame: eases to the aim, moves the veil to the viewer, and lays out the falling rain or snow.
    void update(float dt, const float eye[3]) {
        if (!started_) return;
        time_ += dt;
        shown_ = blendAtmosphere(shown_, target_, std::min(1.0f, dt / kWeatherFadeSeconds));
        placeVeil(eye);
        lines_.clear();
        points_.clear();
        if (shown_.precipitation > 0.01f) shown_.snowing ? layFlakes(eye) : layDrops(eye);
    }

    const Atmosphere& atmosphere() const { return shown_; }
    const std::vector<StrataLineVertex>& lines() const { return lines_; }
    const std::vector<StrataPoint>& points() const { return points_; }

private:
    void placeVeil(const float eye[3]) {
        if (!veil_) return;
        const uint8_t texel[4] = {toByte(shown_.veil[0]), toByte(shown_.veil[1]), toByte(shown_.veil[2]), toByte(shown_.veil[3])};
        if (!std::equal(texel, texel + 4, shownTexel_)) {
            std::copy(texel, texel + 4, shownTexel_);
            check(strata_update_texture_rgba8(engine_, texture_, 0, 0, 1, 1, texel), "veil colour");
        }
        const float r = shown_.farPlane * kVeilShare;
        const float model[16] = {r, 0, 0, 0, 0, r, 0, 0, 0, 0, r, 0, eye[0], eye[1], eye[2], 1};
        const float away[16] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, -100000, 0, 1};
        check(strata_set_mesh_transform(engine_, veil_, texel[3] > 0 ? model : away), "veil");
    }

    static uint8_t toByte(float v) { return static_cast<uint8_t>(std::lround(std::clamp(v, 0.0f, 1.0f) * 255)); }

    void layDrops(const float eye[3]) {
        const int count = static_cast<int>(static_cast<float>(kRainDrops) * shown_.precipitation);
        const float alpha = 0.55f * (0.3f + 0.7f * daylight_);
        for (int i = 0; i < count; ++i) {
            float at[3];
            particleAt(i, time_, eye, kRainSpeed, 0, at);
            lines_.push_back({{at[0], at[1], at[2]}, {0.72f, 0.78f, 0.88f, alpha * 0.2f}});   // fainter at the tail
            lines_.push_back({{at[0] - 0.05f, at[1] + kDropLength, at[2]}, {0.72f, 0.78f, 0.88f, alpha}});
        }
    }

    void layFlakes(const float eye[3]) {
        const int count = static_cast<int>(static_cast<float>(kSnowFlakes) * shown_.precipitation);
        const float shade = 0.35f + 0.65f * daylight_;
        for (int i = 0; i < count; ++i) {
            StrataPoint p{};
            particleAt(i, time_, eye, kSnowSpeed, kFlakeSway, p.position);
            p.size_pixels = 1.6f;
            p.world_diameter = 0.06f;
            p.color[0] = p.color[1] = p.color[2] = 0.95f * shade;
            p.color[3] = 0.85f;
            points_.push_back(p);
        }
    }

    StrataEngine* engine_ = nullptr;
    uint32_t veil_ = 0, texture_ = 0;
    uint8_t shownTexel_[4] = {};
    Atmosphere shown_, target_;
    float daylight_ = 1, time_ = 0;
    bool started_ = false;
    std::vector<StrataLineVertex> lines_;
    std::vector<StrataPoint> points_;
};

}  // namespace streetkit

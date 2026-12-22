// The sky, the light, the haze and the falling rain or snow for a kind of weather, and how a tree looks in a season. Pure:
// tested without a GPU. weather_view.h gives these numbers to Strata.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>

#include "weather.h"

namespace streetkit {

// How the weather changes what Strata draws. Strata's fog reaches from 35% of the camera's far plane to all of it, so a
// shorter far plane is thicker haze; the veil is a translucent dome just inside the far plane, which greys the sky
// (Strata has no cloud) and hides the edge where the haze ends.
struct Atmosphere {
    float sunIntensity = 1, sunTint[3] = {1, 1, 1};
    float ambientTint[3] = {1, 1, 1}, ambientLift[3] = {0, 0, 0};
    float farPlane = 1600;
    float veil[4] = {0, 0, 0, 0};   // linear colour and alpha of the dome; no alpha, no dome
    float precipitation = 0;        // 0 dry, up to 1 for a downpour or a blizzard
    bool snowing = false;           // flakes, not drops
};

constexpr float kVeilShare = 0.96f;   // the dome's radius, as a share of the far plane

// The colour Strata's sky and fog take at the horizon for a sun this high (degrees): its day-and-dusk blend, repeated here
// so that fog and veil meet the ground's own haze without a seam.
inline void horizonColor(float elevationDegrees, float out[3]) {
    const float e = std::sin(elevationDegrees * 3.14159265f / 180);
    const float day = smoothBetween(-0.12f, 0.25f, e), twilight = 1 - smoothBetween(0.0f, 0.22f, std::fabs(e - 0.02f));
    const float dayColor[3] = {0.66f, 0.78f, 0.92f}, nightColor[3] = {0.040f, 0.050f, 0.090f}, dusk[3] = {0.93f, 0.52f, 0.30f};
    for (int c = 0; c < 3; ++c) {
        const float base = nightColor[c] + (dayColor[c] - nightColor[c]) * day;
        out[c] = base + (dusk[c] - base) * twilight * 0.7f;
    }
}

inline Atmosphere atmosphereFor(Sky sky, float sunElevationDegrees, float viewFar) {
    Atmosphere a;
    a.farPlane = viewFar;
    float horizon[3];
    horizonColor(sunElevationDegrees, horizon);
    const float day = smoothBetween(-6, 10, sunElevationDegrees);   // how much daylight there is to be greyed
    struct Look {
        float sun, far, ambient, lift, grey[3], alpha;
    };
    Look look{};
    switch (sky) {
    case Sky::Clear: return a;
    case Sky::Overcast: look = {0.50f, 1.0f, 1.30f, 0.030f, {0.58f, 0.60f, 0.64f}, 0.80f}; break;
    case Sky::Rain: look = {0.32f, 0.55f, 1.20f, 0.025f, {0.40f, 0.42f, 0.47f}, 0.88f}; a.precipitation = 1; break;
    case Sky::Snow: look = {0.55f, 0.45f, 1.55f, 0.070f, {0.74f, 0.76f, 0.80f}, 0.86f}; a.precipitation = 1; a.snowing = true; break;
    case Sky::Fog: look = {0.50f, 0.07f, 1.30f, 0.040f, {horizon[0] * 0.6f + 0.30f, horizon[1] * 0.6f + 0.31f, horizon[2] * 0.6f + 0.32f}, 0.97f}; break;
    }
    a.sunIntensity = look.sun;
    // By day the blue of Strata's sky ambient is taken out, so that snow and grey stone read white and grey; at dusk and at night
    // the blue stays.
    const float warm[3] = {1.0f + 0.05f * day, 1.0f, 1.0f - 0.10f * day};
    for (int c = 0; c < 3; ++c) a.ambientTint[c] = look.ambient * warm[c];
    a.sunTint[0] = 1.0f;
    a.sunTint[1] = 1.0f - 0.02f * day;
    a.sunTint[2] = 1.0f - 0.07f * day;
    a.ambientLift[0] = a.ambientLift[1] = a.ambientLift[2] = look.lift * day;
    a.farPlane = std::min(viewFar, std::max(120.0f, viewFar * look.far));
    for (int c = 0; c < 3; ++c) {
        const float night = horizon[c] * 0.9f, dayGrey = look.grey[c];
        a.veil[c] = night + (dayGrey - night) * day;
    }
    a.veil[3] = look.alpha;
    return a;
}

// ----------------------------------------------------------------------------------------------------- precipitation

// Drops and flakes live in a box that repeats every kPrecipBox metres across and kPrecipHeight up, drawn around the viewer:
// the same particles fall past for ever, and they stay put in the world while the viewer walks through them.
constexpr int kRainDrops = 1400, kSnowFlakes = 650;
constexpr float kPrecipBox = 36, kPrecipHeight = 26;
constexpr float kRainSpeed = 11, kSnowSpeed = 1.3f;
constexpr float kDropLength = 0.9f;
constexpr float kFlakeSway = 0.45f;   // metres each way

inline float wrapAround(float value, float period) { return value - period * std::floor(value / period + 0.5f); }   // [-p/2, p/2)
inline float wrapAbove(float value, float period) { return value - period * std::floor(value / period); }           // [0, p)

// Where particle `i` is `time` seconds in, for a viewer at `eye`. The box reaches further below the eye than above, where
// the rain is seen coming down the street.
inline void particleAt(int i, float time, const float eye[3], float speed, float sway, float out[3]) {
    const uint32_t h = mixHash(2166136261u, static_cast<uint32_t>(i));
    const uint32_t hx = mixHash(h, 1), hy = mixHash(h, 2), hz = mixHash(h, 3);
    const float u = static_cast<float>(hx & 0xffff) / 65536.0f, v = static_cast<float>(hy & 0xffff) / 65536.0f, w = static_cast<float>(hz & 0xffff) / 65536.0f;
    const float base = eye[1] - kPrecipHeight * 0.45f;
    out[0] = eye[0] + wrapAround(u * kPrecipBox - eye[0], kPrecipBox) + sway * std::sin(time * 0.8f + static_cast<float>(i));
    out[1] = base + wrapAbove(v * kPrecipHeight - speed * time - base, kPrecipHeight);
    out[2] = eye[2] + wrapAround(w * kPrecipBox - eye[2], kPrecipBox) + sway * std::cos(time * 0.7f + static_cast<float>(i) * 1.7f);
}

// ---------------------------------------------------------------------------------------------------------- the trees

// How one tree is drawn in a season: its crown's size and colour, or bare branches.
struct TreeLook {
    bool bare = false;
    float crownScale = 1;
    float color[3] = {0, 0, 0};
};

constexpr float kBareWood[3] = {0.105f, 0.075f, 0.052f};   // close to the trunk, so limb and trunk read as one tree

// `green` is the crown's colour in summer (linear), `tree` a number that is the same for that tree every time.
inline TreeLook treeLook(float day, uint32_t tree, const float green[3]) {
    const Foliage f = foliageOn(day, tree);
    TreeLook look;
    if (f.leaf < kBareBelow) {
        look.bare = true;
        for (int c = 0; c < 3; ++c) look.color[c] = kBareWood[c];
        return look;
    }
    look.crownScale = 0.5f + 0.5f * f.leaf;
    float turn[3], spring[3] = {0.14f, 0.32f, 0.05f};
    autumnColor(tree, turn);
    const float young = day < 200 ? (1 - f.leaf) * 0.7f : 0.0f;
    for (int c = 0; c < 3; ++c) look.color[c] = (green[c] + (spring[c] - green[c]) * young) * (1 - f.turned) + turn[c] * f.turned;
    return look;
}

}  // namespace streetkit

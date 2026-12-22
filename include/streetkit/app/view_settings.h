// What a player can change about how the world is seen and moved through, which every game on streetkit has: speeds,
// view distance, mouse sensitivity, field of view, the HUD panel and the text size. Pure: tested without a GPU.
//
// A game's own Settings derives from ViewSettings and adds its fields. The file is "name value" a line: readSettingValues
// walks the lines, applyViewSetting takes the names this struct owns, and the game's parse takes the rest.
#pragma once

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <sstream>
#include <string>

#include "ui_metrics.h"
#include "weather.h"

namespace streetkit::app {

constexpr float kMinFlySpeed = 5.0f, kMaxFlySpeed = 800.0f;    // metres a second
constexpr float kMinWalkSpeed = 0.7f, kMaxWalkSpeed = 14.0f;
constexpr float kMinSensitivity = 0.03f, kMaxSensitivity = 0.6f;   // degrees a pixel of mouse movement
constexpr float kMinFov = 40.0f, kMaxFov = 110.0f, kFovStep = 5.0f;  // vertical, in degrees
constexpr float kSpeedNotch = 1.25f;                           // one wheel notch
constexpr float kMinViewRadius = 200.0f, kMaxViewRadius = 1500.0f, kViewRadiusStep = 100.0f;  // 1500 m fits the tile budget

struct ViewSettings {
    float flySpeed = 20, walkSpeed = 1.4f, viewRadius = 700, sensitivity = 0.15f, fov = 70;
    bool panel = true, invertLook = false;
    float uiScale = 0;  // text and panel size: 0 follows the window, else 0.75 to 2
    int weather = 0, season = 0;  // a WeatherChoice and a SeasonChoice (weather.h): 0 follows the date for both
};

// Calls onPair(name, value) for each "name value" line. A line with no number, or a number that is not finite, is
// skipped, so a hand-edited or older file cannot leave the viewer in a bad state.
template <class OnPair>
void readSettingValues(const std::string& text, OnPair onPair) {
    std::istringstream lines(text);
    std::string name;
    float value;
    while (lines >> name) {
        if (!(lines >> value)) {
            lines.clear();
            lines.ignore(1000, '\n');
            continue;
        }
        if (std::isfinite(value)) onPair(name, value);
    }
}

// Takes the value if the name is one of ViewSettings', held to its range. False for any other name.
inline bool applyViewSetting(ViewSettings& s, const std::string& name, float value) {
    if (name == "fly_speed") s.flySpeed = std::clamp(value, kMinFlySpeed, kMaxFlySpeed);
    else if (name == "walk_speed") s.walkSpeed = std::clamp(value, kMinWalkSpeed, kMaxWalkSpeed);
    else if (name == "view_radius") s.viewRadius = std::clamp(value, kMinViewRadius, kMaxViewRadius);
    else if (name == "sensitivity") s.sensitivity = std::clamp(value, kMinSensitivity, kMaxSensitivity);
    else if (name == "fov") s.fov = std::clamp(value, kMinFov, kMaxFov);
    else if (name == "panel") s.panel = value != 0;
    else if (name == "invert_look") s.invertLook = value != 0;
    else if (name == "ui_scale") s.uiScale = value <= 0 ? 0.0f : std::clamp(value, kMinUiScale, kMaxUiScale);
    else if (name == "weather") s.weather = std::clamp(static_cast<int>(value), 0, kWeatherChoices - 1);
    else if (name == "season") s.season = std::clamp(static_cast<int>(value), 0, kSeasonChoices - 1);
    else return false;
    return true;
}

inline std::string formatViewSettings(const ViewSettings& s) {
    char text[240];
    std::snprintf(text, sizeof text, "fly_speed %.2f\nwalk_speed %.2f\nview_radius %.0f\nsensitivity %.3f\nfov %.0f\npanel %d\ninvert_look %d\nui_scale %.2f\nweather %d\nseason %d\n",
                  static_cast<double>(s.flySpeed), static_cast<double>(s.walkSpeed), static_cast<double>(s.viewRadius),
                  static_cast<double>(s.sensitivity), static_cast<double>(s.fov), s.panel ? 1 : 0, s.invertLook ? 1 : 0, static_cast<double>(s.uiScale), s.weather, s.season);
    return text;
}

// The next choice of `count`, `steps` on from `current`, round the end.
inline int stepChoice(int current, int steps, int count) { return ((current + steps) % count + count) % count; }

// The choice a player typed, by its name in any case ("snow", "Snow"): its number, or -1. `name(i)` is the name of choice i.
template <class Name>
int choiceNamed(const char* text, int count, Name name) {
    if (!text) return -1;
    for (int i = 0; i < count; ++i) {
        const char* want = name(i);
        const char* got = text;
        while (*want && *got && std::tolower(static_cast<unsigned char>(*want)) == std::tolower(static_cast<unsigned char>(*got))) ++want, ++got;
        if (!*want && !*got) return i;
    }
    return -1;
}

// A notch multiplies, so it feels the same at a stroll as at full speed.
inline float stepSpeed(float speed, int notches, float lowest, float highest) {
    return std::clamp(speed * std::pow(kSpeedNotch, static_cast<float>(notches)), lowest, highest);
}

inline float stepViewRadius(float radius, int steps) {
    const float snapped = std::round(radius / kViewRadiusStep) + static_cast<float>(steps);
    return std::clamp(snapped * kViewRadiusStep, kMinViewRadius, kMaxViewRadius);
}

inline float stepFov(float fov, int steps) {
    return std::clamp(fov + static_cast<float>(steps) * kFovStep, kMinFov, kMaxFov);
}

// Seconds of movement a frame gets. Long enough to keep the speed honest at 4 frames a second, and short enough
// that a stall loading tiles cannot throw the player across the map.
inline float frameStep(float elapsed) { return std::min(elapsed, 0.25f); }

// A heading as a compass bearing, 0 up to but not including 360: one way of facing always reads the same (270, not -90).
inline float wrapDegrees(float degrees) {
    float d = std::fmod(degrees, 360.0f);
    if (d < 0) d += 360.0f;
    if (d >= 360.0f) d = 0;  // a tiny negative angle rounds up to 360 in a float
    return d;
}

// Yaw 0 faces north, 90 east.
inline const char* compass(float yawDeg) {
    static const char* const names[] = {"N", "NE", "E", "SE", "S", "SW", "W", "NW"};
    const float turns = yawDeg / 45.0f + 0.5f;
    return names[static_cast<int>(std::floor(turns)) & 7];
}

}  // namespace streetkit::app

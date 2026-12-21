// Game controller input, as plain numbers: the shape of a stick (dead zone and response curve), which buttons were just
// pressed, and the names a script uses for them. Pure: tested without a GPU or a controller. The real controller is read
// in gamepad_sdl.h; a script feeds the same PadState (`pad ...` steps). Which key a button stands for on each screen is
// the game's: a button never has logic of its own, it presses the key that already does the job.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <string>
#include <vector>

namespace streetkit::app {

enum PadButton : uint32_t {
    kPadA = 1u << 0, kPadB = 1u << 1, kPadX = 1u << 2, kPadY = 1u << 3,
    kPadBack = 1u << 4, kPadStart = 1u << 5, kPadLeftStick = 1u << 6, kPadRightStick = 1u << 7,
    kPadLeftShoulder = 1u << 8, kPadRightShoulder = 1u << 9,
    kPadUp = 1u << 10, kPadDown = 1u << 11, kPadLeft = 1u << 12, kPadRight = 1u << 13,
};

// Sticks run -1..1 (up and left are negative, as SDL reports them), the triggers 0..1.
struct PadState {
    float leftX = 0, leftY = 0, rightX = 0, rightY = 0, leftTrigger = 0, rightTrigger = 0;
    uint32_t buttons = 0;  // PadButton bits held
};

constexpr float kStickDeadZone = 0.2f;   // a worn stick rests off centre: inside this it is zero
constexpr float kStickCurve = 1.6f;      // above 1 gives fine control near the dead zone and full speed at the rim
constexpr float kTriggerRun = 0.5f;      // how far a trigger goes before it runs
constexpr float kStickPress = 0.6f;      // how far the left stick goes to count as a d-pad press in a menu
constexpr float kPadLookRate = 140.0f;   // degrees a second at full deflection, with the default sensitivity
constexpr float kPadLookBase = 0.15f;    // that default (settings.h's), so the sensitivity setting scales it

struct Stick {
    float x = 0, y = 0;
};

// Radial dead zone (the direction survives, so a diagonal is not squashed), rescaled so the speed starts from zero at its
// edge, then a power curve. The result is never longer than 1.
inline Stick shapeStick(float x, float y, float dead = kStickDeadZone, float curve = kStickCurve) {
    const float length = std::hypot(x, y);
    if (!(length > dead) || dead >= 1.0f) return {};
    const float t = std::min(1.0f, (length - dead) / (1.0f - dead));
    const float scale = std::pow(t, curve) / length;
    return {x * scale, y * scale};
}

// What the sticks and triggers ask of a frame in play. ahead and right are -1..1 like the keys' (so a half push walks at half
// speed); yawRate and pitchRate are degrees a second, pitch up positive; invert flips pitch as the mouse does.
struct PadFrame {
    float ahead = 0, right = 0, yawRate = 0, pitchRate = 0;
    bool jump = false, run = false, climb = false, descend = false;
};

inline PadFrame padFrame(const PadState& s, float sensitivity, bool invert) {
    PadFrame f;
    const Stick move = shapeStick(s.leftX, s.leftY), look = shapeStick(s.rightX, s.rightY);
    f.ahead = -move.y;
    f.right = move.x;
    const float rate = kPadLookRate * (sensitivity / kPadLookBase);
    f.yawRate = look.x * rate;
    f.pitchRate = (invert ? look.y : -look.y) * rate * 0.7f;  // a little slower up and down, as the arrow keys are
    f.jump = (s.buttons & kPadA) != 0;
    f.run = (s.buttons & kPadLeftStick) != 0 || s.leftTrigger > kTriggerRun || s.rightTrigger > kTriggerRun;
    f.climb = (s.buttons & kPadRightShoulder) != 0;
    f.descend = (s.buttons & kPadLeftShoulder) != 0;
    return f;
}

// Buttons for a menu: the d-pad, plus the left stick pushed far enough in a direction.
inline uint32_t menuButtons(const PadState& s) {
    uint32_t b = s.buttons;
    if (s.leftY < -kStickPress) b |= kPadUp;
    if (s.leftY > kStickPress) b |= kPadDown;
    if (s.leftX < -kStickPress) b |= kPadLeft;
    if (s.leftX > kStickPress) b |= kPadRight;
    return b;
}

// Which buttons went down this frame. The d-pad repeats while it is held (a list scrolls), after a pause.
class PadEdges {
public:
    uint32_t pressed(uint32_t now, float dt) {
        uint32_t fresh = now & ~before_;
        const uint32_t dpad = kPadUp | kPadDown | kPadLeft | kPadRight;
        for (int i = 0; i < 32; ++i) {
            const uint32_t bit = 1u << i;
            if (!(bit & dpad & now)) {
                held_[i] = 0;
                continue;
            }
            if (fresh & bit) {
                held_[i] = 0;
                continue;
            }
            held_[i] += dt;
            if (held_[i] >= kRepeatDelay) {
                held_[i] -= kRepeatEvery;
                fresh |= bit;
            }
        }
        before_ = now;
        return fresh;
    }
    static constexpr float kRepeatDelay = 0.4f, kRepeatEvery = 0.12f;  // seconds

private:
    uint32_t before_ = 0;
    float held_[32] = {};
};

// A key a button stands for: a USB HID usage id (SDL3 scancode), as script.h's key names are.
struct PadKey {
    int scancode = 0;
    bool shift = false;  // pressed with Shift held
};

// Names for scripts (`pad button a`, `pad axis leftx 0.8`). 0 / -1 for an unknown name.
inline uint32_t padButtonForName(const std::string& name) {
    static const struct { const char* name; uint32_t bit; } names[] = {
        {"a", kPadA}, {"b", kPadB}, {"x", kPadX}, {"y", kPadY}, {"back", kPadBack}, {"start", kPadStart},
        {"ls", kPadLeftStick}, {"rs", kPadRightStick}, {"lb", kPadLeftShoulder}, {"rb", kPadRightShoulder},
        {"dpup", kPadUp}, {"dpdown", kPadDown}, {"dpleft", kPadLeft}, {"dpright", kPadRight}};
    for (const auto& n : names)
        if (name == n.name) return n.bit;
    return 0;
}

inline float* padAxisForName(PadState& s, const std::string& name) {
    if (name == "leftx") return &s.leftX;
    if (name == "lefty") return &s.leftY;
    if (name == "rightx") return &s.rightX;
    if (name == "righty") return &s.rightY;
    if (name == "lt") return &s.leftTrigger;
    if (name == "rt") return &s.rightTrigger;
    return nullptr;
}

}  // namespace streetkit::app

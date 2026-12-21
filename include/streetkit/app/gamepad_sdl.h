// The real controller, through SDL3's gamepad API. Strata owns the window and the event queue and does not pass controller
// events on, so the state is read each frame instead: which pads are plugged in (SDL_GetGamepads) and what the first one
// reports. The first controller found is used; plugging one in or out is noticed within a frame.
#pragma once

#include <SDL3/SDL.h>

#include <string>
#include <vector>

#include "gamepad.h"

namespace streetkit::app {

class SdlPad {
public:
    SdlPad() { ready_ = SDL_InitSubSystem(SDL_INIT_GAMEPAD); }
    ~SdlPad() {
        close();
        if (ready_) SDL_QuitSubSystem(SDL_INIT_GAMEPAD);
    }
    SdlPad(const SdlPad&) = delete;
    SdlPad& operator=(const SdlPad&) = delete;

    // Reads the controller now. `note` is set to what changed ("Controller connected: NAME", "Controller disconnected") or left alone.
    PadState read(std::string& note) {
        PadState s;
        if (!ready_) return s;
        if (pad_ && !SDL_GamepadConnected(pad_)) {
            close();
            note = "Controller disconnected";
        }
        if (!pad_) {
            int count = 0;
            SDL_JoystickID* ids = SDL_GetGamepads(&count);
            if (ids && count > 0) {
                pad_ = SDL_OpenGamepad(ids[0]);
                if (pad_) {
                    const char* name = SDL_GetGamepadName(pad_);
                    note = std::string("Controller connected: ") + (name && *name ? name : "gamepad");
                }
            }
            SDL_free(ids);
        }
        if (!pad_) return s;
        auto axis = [&](SDL_GamepadAxis a) { return std::clamp(static_cast<float>(SDL_GetGamepadAxis(pad_, a)) / 32767.0f, -1.0f, 1.0f); };
        s.leftX = axis(SDL_GAMEPAD_AXIS_LEFTX), s.leftY = axis(SDL_GAMEPAD_AXIS_LEFTY);
        s.rightX = axis(SDL_GAMEPAD_AXIS_RIGHTX), s.rightY = axis(SDL_GAMEPAD_AXIS_RIGHTY);
        s.leftTrigger = std::max(0.0f, axis(SDL_GAMEPAD_AXIS_LEFT_TRIGGER)), s.rightTrigger = std::max(0.0f, axis(SDL_GAMEPAD_AXIS_RIGHT_TRIGGER));
        static const struct { SDL_GamepadButton button; uint32_t bit; } map[] = {
            {SDL_GAMEPAD_BUTTON_SOUTH, kPadA}, {SDL_GAMEPAD_BUTTON_EAST, kPadB}, {SDL_GAMEPAD_BUTTON_WEST, kPadX}, {SDL_GAMEPAD_BUTTON_NORTH, kPadY},
            {SDL_GAMEPAD_BUTTON_BACK, kPadBack}, {SDL_GAMEPAD_BUTTON_START, kPadStart},
            {SDL_GAMEPAD_BUTTON_LEFT_STICK, kPadLeftStick}, {SDL_GAMEPAD_BUTTON_RIGHT_STICK, kPadRightStick},
            {SDL_GAMEPAD_BUTTON_LEFT_SHOULDER, kPadLeftShoulder}, {SDL_GAMEPAD_BUTTON_RIGHT_SHOULDER, kPadRightShoulder},
            {SDL_GAMEPAD_BUTTON_DPAD_UP, kPadUp}, {SDL_GAMEPAD_BUTTON_DPAD_DOWN, kPadDown},
            {SDL_GAMEPAD_BUTTON_DPAD_LEFT, kPadLeft}, {SDL_GAMEPAD_BUTTON_DPAD_RIGHT, kPadRight}};
        for (const auto& m : map)
            if (SDL_GetGamepadButton(pad_, m.button)) s.buttons |= m.bit;
        return s;
    }

private:
    void close() {
        if (pad_) SDL_CloseGamepad(pad_);
        pad_ = nullptr;
    }
    bool ready_ = false;
    SDL_Gamepad* pad_ = nullptr;
};

}  // namespace streetkit::app

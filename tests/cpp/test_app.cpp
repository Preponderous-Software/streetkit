// Unit tests for streetkit's app layer (include/streetkit/app), which needs no GPU: scripted input, the controller's
// shape, text size and wrapping, the saved view settings and the load pacer.
#include <cmath>
#include <cstdio>
#include <string>
#include <vector>

#include "streetkit/app/gamepad.h"
#include "streetkit/app/load_pacer.h"
#include "streetkit/app/mountain_time.h"
#include "streetkit/app/script.h"
#include "streetkit/app/ui_metrics.h"
#include "streetkit/app/view_settings.h"

using namespace streetkit::app;

static int failures = 0;
#define CHECK(c)                                                                \
    do {                                                                        \
        if (!(c)) {                                                             \
            std::fprintf(stderr, "%s:%d: CHECK(%s)\n", __FILE__, __LINE__, #c); \
            ++failures;                                                         \
        }                                                                       \
    } while (0)

static void testScript() {
    std::vector<ScriptStep> steps;
    std::string err;
    CHECK(parseScript("# a comment\n0 key m\n  key shift+m  # same frame\n+30 expect panel bigmap\n2000ms click place 3\n  type linden st\n  click row 2\n"
                           "130 click map 0.5 0.25\n130 click 10 20 1\ndump\n", steps, &err));
    CHECK(steps.size() == 9);
    CHECK(steps[0].frame == 0 && steps[1].frame == 0 && steps[1].verb == "key" && steps[1].args[0] == "shift+m");
    CHECK(steps[2].frame == 30 && steps[2].line == 4);
    CHECK(steps[3].frame == 120);  // 2000 ms at 60 a second
    CHECK(steps[4].verb == "type" && steps[4].args.size() == 2 && steps[5].verb == "click" && steps[5].args[0] == "row");
    CHECK(steps[8].verb == "dump" && steps[8].frame == 130);
    for (const char* bad : {"key nonsense", "type", "click row", "click row x", "0 key", "10 key a\n5 key b", "frobnicate", "10", "click 1", "expect panel", "key a+zz"}) {
        std::vector<ScriptStep> none;
        CHECK(!parseScript(bad, none, &err));
        CHECK(err.rfind("line ", 0) == 0);
    }
    CHECK(scancodeForName("a") == 4 && scancodeForName("Z") == 29 && scancodeForName("1") == 30 && scancodeForName("0") == 39);
    CHECK(scancodeForName("slash") == 56 && scancodeForName("delete") == 76 && scancodeForName("shift") == 225 && scancodeForName("backspace") == 42 && scancodeForName("nope") == -1);
    CHECK(expectHolds("12.0", {"12"}) && !expectHolds("12.5", {"12"}));
    CHECK(expectHolds("Back at the start: R", {"Back", "at", "the", "start:", "R"}));
    CHECK(expectHolds("Back at the start", {"~", "at", "the"}) && !expectHolds("Back", {"~", "at"}));
    CHECK(expectHolds("Back at the start", {"!~", "Bookmark"}) && !expectHolds("Bookmark 1", {"!~", "Bookmark"}));
    CHECK(expectHolds("3", {"!=", "4"}) && !expectHolds("4", {"!=", "4"}));
    CHECK(expectHolds("5", {">", "4"}) && expectHolds("5", {"<", "6"}) && !expectHolds("x", {"<", "6"}));
    CHECK(expectHolds("100.4", {"near", "100", "0.5"}) && !expectHolds("101", {"near", "100", "0.5"}));
}

static void testGamepad() {
    // The dead zone: nothing inside it, and the speed starts from zero at its edge (no jump when the stick leaves it).
    CHECK(shapeStick(0.15f, 0.1f).x == 0 && shapeStick(0.15f, 0.1f).y == 0);
    CHECK(shapeStick(0.2f, 0).x == 0);
    CHECK(shapeStick(0.21f, 0).x > 0 && shapeStick(0.21f, 0).x < 0.01f);
    // Full deflection is full speed, in any direction, and a diagonal is never longer than 1 (a square gate's corner).
    CHECK(std::fabs(shapeStick(1, 0).x - 1) < 1e-5f);
    CHECK(std::fabs(shapeStick(0, -1).y + 1) < 1e-5f);
    const Stick corner = shapeStick(1, 1);
    CHECK(std::fabs(std::hypot(corner.x, corner.y) - 1) < 1e-5f);
    // The direction survives the curve.
    const Stick diagonal = shapeStick(0.6f, -0.6f);
    CHECK(std::fabs(diagonal.x + diagonal.y) < 1e-6f && diagonal.x > 0);
    // The curve is gentler than linear in the middle and rises with the stick.
    CHECK(shapeStick(0.6f, 0).x < (0.6f - kStickDeadZone) / (1 - kStickDeadZone));
    CHECK(shapeStick(0.5f, 0).x < shapeStick(0.7f, 0).x);
    // Left stick up is ahead; right is right; a trigger or the stick click runs; A jumps; the shoulders climb and descend.
    PadState s;
    s.leftY = -1;
    CHECK(padFrame(s, 0.15f, false).ahead > 0.99f);
    s = {};
    s.leftX = 0.8f;
    CHECK(padFrame(s, 0.15f, false).right > 0.5f && padFrame(s, 0.15f, false).ahead == 0);
    s = {};
    CHECK(!padFrame(s, 0.15f, false).run);
    s.rightTrigger = 0.9f;
    CHECK(padFrame(s, 0.15f, false).run);
    s = {};
    s.buttons = kPadLeftStick | kPadA | kPadRightShoulder;
    PadFrame f = padFrame(s, 0.15f, false);
    CHECK(f.run && f.jump && f.climb && !f.descend);
    // Look: right turns right, stick up looks up, invert flips the pitch only; the sensitivity setting scales both.
    s = {};
    s.rightX = 1, s.rightY = -1;
    f = padFrame(s, 0.15f, false);
    CHECK(f.yawRate > 90 && f.pitchRate > 50);
    CHECK(padFrame(s, 0.15f, true).pitchRate < -50 && std::fabs(padFrame(s, 0.15f, true).yawRate - f.yawRate) < 1e-4f);
    CHECK(std::fabs(padFrame(s, 0.30f, false).yawRate - 2 * f.yawRate) < 1e-3f);
    // A menu reads the stick as the d-pad.
    s = {};
    s.leftY = 0.9f;
    CHECK((menuButtons(s) & kPadDown) && !(menuButtons(s) & kPadUp));
    s.leftY = 0.3f;
    CHECK(menuButtons(s) == 0);
    // A press is reported once; the d-pad repeats after a pause, other buttons do not.
    PadEdges edges;
    CHECK(edges.pressed(kPadA | kPadDown, 0.016f) == (kPadA | kPadDown));
    CHECK(edges.pressed(kPadA | kPadDown, 0.016f) == 0);
    uint32_t seen = 0;
    int repeats = 0;
    for (int i = 0; i < 90; ++i) {  // 1.5 s more
        const uint32_t p = edges.pressed(kPadA | kPadDown, 1.0f / 60);
        seen |= p;
        repeats += (p & kPadDown) ? 1 : 0;
    }
    CHECK(!(seen & kPadA) && repeats >= 6 && repeats <= 11);
    CHECK(edges.pressed(0, 0.016f) == 0);
    CHECK(edges.pressed(kPadDown, 0.016f) == kPadDown);  // let go and press again: a fresh press
    // Script names.
    CHECK(padButtonForName("a") == kPadA && padButtonForName("dpdown") == kPadDown && padButtonForName("nope") == 0);
    PadState named;
    CHECK(padAxisForName(named, "righty") == &named.rightY && padAxisForName(named, "nope") == nullptr);
    std::vector<ScriptStep> steps;
    std::string err;
    CHECK(parseScript("5 pad axis leftx 0.8\npad button a\n+3 pad down rb\npad up rb\npad connect Pro Controller\npad disconnect\n", steps, &err) && steps.size() == 6);
    for (const char* bad : {"pad axis leftx\n", "pad button zzz\n", "pad axis nothing 1\n", "pad\n", "pad axis leftx lots\n"}) {
        std::vector<ScriptStep> none;
        CHECK(!parseScript(bad, none, &err));
    }
}

static void testUiMetrics() {
    CHECK(autoUiScale(1280, 720) == 1.0f && autoUiScale(640, 360) == kMinUiScale && autoUiScale(3840, 2160) == kMaxUiScale);
    CHECK(autoUiScale(1920, 1080) == 1.5f && autoUiScale(400, 2000) == kMinUiScale);  // a tall, thin window follows its width
    CHECK(uiScaleFor(0, 3840, 2160) == 2.0f && uiScaleFor(1.25f, 1280, 720) == 1.25f && uiScaleFor(9, 3840, 2160) == 2.0f && uiScaleFor(0.1f, 1280, 720) == kMinUiScale);
    CHECK(uiScaleFor(2, 800, 600) == 1.25f && uiScaleFor(2, 640, 360) < 1 && uiScaleFor(2, 320, 480) == 0.5f);  // too large for the window: held to what fits
    CHECK(uiMetrics(0.75f).glyph == 12 && uiMetrics(1).glyph == 16 && uiMetrics(2).glyph == 32 && uiMetrics(2).lineGap == 44);
    CHECK(fitText("abcdef", 6) == "abcdef" && fitText("abcdefg", 6) == "abcde~" && fitText("abc", 1) == "a");
    const std::string wrapped = wrapText("Continuing where you left off. R goes to the usual start", 20);
    CHECK(longestLine(wrapped) <= 20 && lineCount(wrapped) == 3 && wrapText("short", 20) == "short");
    CHECK(longestLine(wrapText("aaaaaaaaaaaa", 5)) == 5);
}

static void testLoadPacer() {
    LoadPacer p;
    CHECK(p.due(false));  // the first load is not held back
    p.loaded(5);
    CHECK(!p.due(false) && p.due(true));  // rests after a load, unless there is no ground
    p.tick(0.1f);
    CHECK(!p.due(false));
    p.tick(0.03f);
    CHECK(p.due(false));
    p.loaded(80);  // a heavy tile rests longer
    CHECK(p.gap() > LoadPacer::kBaseGap + 0.1f);
    p.tick(0.12f);
    CHECK(!p.due(false));
    CHECK(LoadPacer::gapAfter(1e6) == LoadPacer::kMaxGap);
    CHECK(LoadPacer::gapAfter(-3) == LoadPacer::kBaseGap);
}

static void testViewSettings() {
    ViewSettings s;
    std::vector<std::string> unknown;
    readSettingValues("fly_speed 99999\nfov 10\nwalk_speed oops\nsensitivity nan\npanel 0\nui_scale 9\nbike_speed 3\nview_radius 650\n",
                      [&](const std::string& name, float value) {
                          if (!applyViewSetting(s, name, value)) unknown.push_back(name);
                      });
    CHECK(s.flySpeed == kMaxFlySpeed && s.fov == kMinFov && !s.panel && s.uiScale == kMaxUiScale && s.viewRadius == 650);
    CHECK(s.walkSpeed == ViewSettings().walkSpeed && s.sensitivity == ViewSettings().sensitivity);  // unreadable keeps the default
    CHECK(unknown.size() == 1 && unknown[0] == "bike_speed");  // the game's own names are left to the game
    ViewSettings read;
    readSettingValues("ui_scale 0.2\n", [&](const std::string& n, float v) { applyViewSetting(read, n, v); });
    CHECK(read.uiScale == kMinUiScale);
    readSettingValues("ui_scale -1\n", [&](const std::string& n, float v) { applyViewSetting(read, n, v); });
    CHECK(read.uiScale == 0);
    ViewSettings saved;
    saved.flySpeed = 33, saved.walkSpeed = 2.5f, saved.viewRadius = 900, saved.sensitivity = 0.2f, saved.fov = 85;
    saved.panel = false, saved.invertLook = true, saved.uiScale = 1.25f;
    ViewSettings back;
    readSettingValues(formatViewSettings(saved), [&](const std::string& n, float v) { applyViewSetting(back, n, v); });
    CHECK(back.flySpeed == 33 && back.walkSpeed == 2.5f && back.viewRadius == 900 && back.fov == 85 && !back.panel && back.invertLook && back.uiScale == 1.25f);
    CHECK(std::fabs(back.sensitivity - 0.2f) < 1e-6f);
    // The weather and season choices are kept, held to the choices there are, and an older file with neither means Auto.
    saved.weather = 3, saved.season = 4;
    readSettingValues(formatViewSettings(saved), [&](const std::string& n, float v) { applyViewSetting(back, n, v); });
    CHECK(back.weather == 3 && back.season == 4);
    readSettingValues("weather 99\nseason -2\n", [&](const std::string& n, float v) { applyViewSetting(back, n, v); });
    CHECK(back.weather == streetkit::kWeatherChoices - 1 && back.season == 0);
    CHECK(ViewSettings().weather == 0 && ViewSettings().season == 0);
    auto weatherNamed = [](const char* text) {
        return choiceNamed(text, streetkit::kWeatherChoices, [](int c) { return streetkit::weatherName(static_cast<streetkit::WeatherChoice>(c)); });
    };
    CHECK(weatherNamed("snow") == 4 && weatherNamed("AUTO") == 0 && weatherNamed("Fog") == 5 && weatherNamed("sno") == -1 && weatherNamed("snowy") == -1 && weatherNamed(nullptr) == -1);
    CHECK(stepChoice(5, 1, 6) == 0 && stepChoice(0, -1, 6) == 5 && stepChoice(2, 13, 6) == 3 && stepChoice(0, -7, 5) == 3);

    CHECK(stepSpeed(20, 1, 5, 800) == 25 && stepSpeed(20, -1, 5, 800) == 16 && stepSpeed(700, 10, 5, 800) == 800 && stepSpeed(6, -9, 5, 800) == 5);
    CHECK(stepViewRadius(700, 1) == 800 && stepViewRadius(730, -1) == 600 && stepViewRadius(1500, 3) == kMaxViewRadius && stepViewRadius(200, -3) == kMinViewRadius);
    CHECK(stepFov(70, 1) == 75 && stepFov(110, 1) == kMaxFov && stepFov(40, -1) == kMinFov);
    CHECK(frameStep(0.01f) == 0.01f && frameStep(5) == 0.25f);
    CHECK(wrapDegrees(-90) == 270 && wrapDegrees(360) == 0 && wrapDegrees(725) == 5 && wrapDegrees(-1e-9f) == 0);
    CHECK(std::string(compass(0)) == "N" && std::string(compass(90)) == "E" && std::string(compass(225)) == "SW" && std::string(compass(359)) == "N");
}

// The Colorado date: standard time in winter, daylight time from the second Sunday of March to the first of November.
void testMountainTime() {
    auto at = [](int date, int hour, int minute = 0) { return streetkit::Transit::daysFromDate(date) * 86400 + hour * 3600 + minute * 60; };
    CHECK(mountainDate(at(20261221, 12)) == 20261221);   // noon UTC is 05:00 MST
    CHECK(mountainDate(at(20261221, 6, 59)) == 20261220);  // 23:59 the day before
    CHECK(mountainDate(at(20261221, 7)) == 20261221);    // midnight MST
    CHECK(mountainDate(at(20260701, 5, 59)) == 20260630);  // 23:59 MDT
    CHECK(mountainDate(at(20260701, 6)) == 20260701);
    // 2026: daylight time begins Sunday 8 March at 09:00 UTC and ends Sunday 1 November at 08:00 UTC.
    CHECK(!mountainDaylightTime(at(20260308, 8, 59)) && mountainDaylightTime(at(20260308, 9)));
    CHECK(mountainDaylightTime(at(20261101, 7, 59)) && !mountainDaylightTime(at(20261101, 8)));
    // 2027: the second Sunday of March is the 14th; the first of November is a Monday, so the first Sunday is the 7th.
    CHECK(!mountainDaylightTime(at(20270314, 8, 59)) && mountainDaylightTime(at(20270314, 9)));
    CHECK(mountainDaylightTime(at(20271107, 7, 59)) && !mountainDaylightTime(at(20271107, 8)));
    CHECK(mountainOffset(at(20261221, 12)) == -7 * 3600 && mountainOffset(at(20260701, 12)) == -6 * 3600);
    CHECK(mountainDate(0) == 19691231);  // before the epoch's own day in Colorado
}

int main() {
    testScript();
    testGamepad();
    testUiMetrics();
    testLoadPacer();
    testViewSettings();
    testMountainTime();
    if (failures) std::fprintf(stderr, "%d failure(s)\n", failures);
    else std::puts("test_app: all checks passed");
    return failures ? 1 : 0;
}

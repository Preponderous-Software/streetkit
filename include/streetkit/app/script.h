// Scripted input for tests: a game's `--script FILE` plays key presses and clicks into its real event loop
// (through strata_push_event) and checks the state afterwards. This file is the pure part, tested without a GPU:
// reading a script, key names, and how an `expect` compares. Each game's docs/scripted-input.md describes the format.
#pragma once

#include <cctype>
#include <cmath>
#include <cstdlib>
#include <sstream>
#include <string>
#include <vector>

#include "gamepad.h"

namespace streetkit::app {

struct ScriptStep {
    long frame = 0;  // the frame it happens on, counted from 0 at 60 a second
    int line = 0;    // in the file, for messages
    std::string verb;
    std::vector<std::string> args;
};

inline std::string lower(std::string s) {
    for (char& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

// USB HID usage ids (SDL3 scancodes), by the names a script uses. -1 for an unknown name.
inline int scancodeForName(const std::string& given) {
    const std::string n = lower(given);
    if (n.size() == 1 && n[0] >= 'a' && n[0] <= 'z') return 4 + (n[0] - 'a');
    if (n.size() == 1 && n[0] >= '1' && n[0] <= '9') return 30 + (n[0] - '1');
    if (n == "0") return 39;
    static const struct { const char* name; int code; } names[] = {
        {"enter", 40}, {"slash", 56}, {"delete", 76}, {"escape", 41}, {"esc", 41}, {"backspace", 42}, {"tab", 43}, {"space", 44}, {"minus", 45}, {"equals", 46},
        {"lbracket", 47}, {"rbracket", 48}, {"comma", 54}, {"period", 55}, {"pageup", 75}, {"pagedown", 78},
        {"right", 79}, {"left", 80}, {"down", 81}, {"up", 82}, {"ctrl", 224}, {"shift", 225}, {"rshift", 229}};
    for (const auto& e : names)
        if (n == e.name) return e.code;
    return -1;
}

inline bool asNumber(const std::string& s, double& v) {
    if (s.empty()) return false;
    char* end = nullptr;
    v = std::strtod(s.c_str(), &end);
    return end && *end == '\0';
}

// "30", "1500ms" or "+30" (after the step before). False when the word is not a time.
inline bool parseWhen(const std::string& word, long previous, long& frame) {
    if (word.empty() || !(std::isdigit(static_cast<unsigned char>(word[0])) || word[0] == '+')) return false;
    const bool relative = word[0] == '+';
    char* end = nullptr;
    const double v = std::strtod(word.c_str() + (relative ? 1 : 0), &end);
    const std::string unit = end;
    if (unit != "" && unit != "ms" && unit != "f") return false;
    const long n = unit == "ms" ? std::lround(v * 60.0 / 1000.0) : std::lround(v);
    frame = relative ? previous + n : n;
    return true;
}

// One step a line. A line that starts with a verb, not a time, happens on the same frame as the line before.
// '#' starts a comment. Returns false with *err set to "line N: what" on the first bad line.
inline bool parseScript(const std::string& text, std::vector<ScriptStep>& out, std::string* err) {
    std::istringstream in(text);
    std::string raw;
    long previous = 0;
    for (int line = 1; std::getline(in, raw); ++line) {
        if (const size_t hash = raw.find('#'); hash != std::string::npos) raw.resize(hash);
        std::istringstream words(raw);
        std::vector<std::string> w;
        for (std::string x; words >> x;) w.push_back(x);
        if (w.empty()) continue;
        ScriptStep s;
        s.line = line;
        s.frame = previous;
        size_t at = 0;
        if (parseWhen(w[0], previous, s.frame)) at = 1;
        auto fail = [&](const std::string& why) {
            if (err) *err = "line " + std::to_string(line) + ": " + why;
            return false;
        };
        if (at >= w.size()) return fail("a time with nothing to do");
        if (s.frame < previous) return fail("time goes backwards");
        s.verb = lower(w[at]);
        s.args.assign(w.begin() + static_cast<long>(at) + 1, w.end());
        const size_t n = s.args.size();
        const std::string& v = s.verb;
        if (v == "key" || v == "down" || v == "up") {
            if (n != 1) return fail(v + " takes one key name");
            size_t from = 0;
            for (size_t plus; (plus = s.args[0].find('+', from)) != std::string::npos; from = plus + 1)
                if (scancodeForName(s.args[0].substr(from, plus - from)) < 0) return fail("unknown key " + s.args[0].substr(from, plus - from));
            if (scancodeForName(s.args[0].substr(from)) < 0) return fail("unknown key " + s.args[0].substr(from));
        } else if (v == "click") {
            double d;
            const bool place = n == 2 && s.args[0] == "place" && asNumber(s.args[1], d);
            const bool map = n == 3 && s.args[0] == "map" && asNumber(s.args[1], d) && asNumber(s.args[2], d);
            const bool row = n == 2 && s.args[0] == "row" && asNumber(s.args[1], d);
            const bool pixels = (n == 2 || n == 3) && asNumber(s.args[0], d) && asNumber(s.args[1], d) && (n == 2 || asNumber(s.args[2], d));
            if (!place && !map && !row && !pixels) return fail("click takes x y [button], place N, row N or map FX FY");
        } else if (v == "type") {
            if (n < 1) return fail("type takes the text to type");
        } else if (v == "move") {
            if (n != 2) return fail("move takes x y");
        } else if (v == "wheel") {
            if (n != 1) return fail("wheel takes one amount");
        } else if (v == "pad") {
            double d;
            PadState scratch;
            const std::string what = n ? s.args[0] : std::string();
            const bool axis = n == 3 && what == "axis" && padAxisForName(scratch, lower(s.args[1])) && asNumber(s.args[2], d);
            const bool button = n == 2 && (what == "button" || what == "down" || what == "up") && padButtonForName(lower(s.args[1]));
            const bool plug = (what == "connect" && n >= 1) || (what == "disconnect" && n == 1);
            if (!axis && !button && !plug) return fail("pad takes axis NAME VALUE, button NAME, down NAME, up NAME, connect [NAME] or disconnect");
        } else if (v == "expect") {
            if (n < 2) return fail("expect takes a field and what it should be");
        } else if (v == "dump" || v == "quit") {
            if (n != 0) return fail(v + " takes nothing");
        } else {
            return fail("unknown step " + v);
        }
        previous = s.frame;
        out.push_back(std::move(s));
    }
    return true;
}

// Does what the app reports (`got`) fit what an `expect` asked for? `want` is everything after the field name:
//   VALUE...           equal: numbers to within 0.001, anything else exactly (words joined by a space)
//   != VALUE...        not equal
//   ~ TEXT...          contains the text
//   !~ TEXT...         does not contain the text
//   < N, > N           a number below, above
//   near N TOL         a number within TOL of N
inline bool expectHolds(const std::string& got, const std::vector<std::string>& want, std::string* why = nullptr) {
    auto no = [&](const std::string& reason) {
        if (why) *why = reason;
        return false;
    };
    auto joined = [&](size_t from) {
        std::string s;
        for (size_t i = from; i < want.size(); ++i) s += (i > from ? " " : "") + want[i];
        return s;
    };
    auto equal = [&](const std::string& text) {
        double a = 0, b = 0;
        if (asNumber(got, a) && asNumber(text, b)) return std::fabs(a - b) <= 0.001;
        return got == text;
    };
    if (want.empty()) return no("nothing to compare with");
    const std::string& op = want[0];
    double g = 0, x = 0, tol = 0;
    if (op == "!=") return equal(joined(1)) ? no("is " + got) : true;
    if (op == "!~") return got.find(joined(1)) == std::string::npos ? true : no("contains that");
    if (op == "~") return got.find(joined(1)) != std::string::npos ? true : no("does not contain that");
    if (op == "<" || op == ">") {
        if (want.size() != 2 || !asNumber(got, g) || !asNumber(want[1], x)) return no("not a number");
        return (op == "<" ? g < x : g > x) ? true : no("is not " + op + " " + want[1]);
    }
    if (op == "near") {
        if (want.size() != 3 || !asNumber(got, g) || !asNumber(want[1], x) || !asNumber(want[2], tol)) return no("not a number");
        return std::fabs(g - x) <= tol ? true : no("is not within " + want[2] + " of " + want[1]);
    }
    return equal(joined(0)) ? true : no("not equal");
}

}  // namespace streetkit::app

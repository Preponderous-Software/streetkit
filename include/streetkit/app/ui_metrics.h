// Text size for any window from a phone-sized sliver to a 4K screen, and the small pieces a HUD is laid out with:
// rectangles, wrapping and cutting text. Pure (numbers in, numbers out), so tested without a GPU. Where a game's panels
// go is its own (hudLayout in the game); this is what every game shares.
//
// The size of the text follows the window: 16 pixel text at 720 lines, smaller in a small window and larger in a big one
// (a 4K display, or a 150% laptop screen, whose drawable is large), within 0.75 to 2. The ui_scale setting (or --ui-scale)
// overrides that; 0 means "follow the window".
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <string>

namespace streetkit::app {

constexpr float kMinUiScale = 0.75f, kMaxUiScale = 2.0f;

// The scale a window of this size suits: 1 at 1280x720 (and at anything that is 960 wide and 720 tall), growing with
// the smaller of the two proportions, held to 0.75 to 2.
inline float autoUiScale(int width, int height) {
    const float byHeight = static_cast<float>(height) / 720.0f, byWidth = static_cast<float>(width) / 960.0f;
    return std::clamp(std::min(byHeight, byWidth), kMinUiScale, kMaxUiScale);
}

// The scale to use: the setting held to its range, or the window's own when the setting is 0 (or not a number). Either way
// the text is never so large that the status panel and the corner map no longer fit the window side by side: a 2x setting
// in an 800x600 window gives 1.25 (down to 0.5 in a sliver, below the usual range, because a panel off the window is worse).
inline float uiScaleFor(float setting, int width, int height) {
    const float wanted = !(setting > 0) ? autoUiScale(width, height) : std::clamp(setting, kMinUiScale, kMaxUiScale);
    return std::max(0.5f, std::min({wanted, static_cast<float>(width) / 640.0f, static_cast<float>(height) / 380.0f}));
}

struct UiMetrics {
    float scale = 1, glyph = 16, lineGap = 22, small = 12, pad = 8;
    // How many characters of text fit across a box this wide, with the padding either side.
    size_t cols(float width) const { return static_cast<size_t>(std::max(1.0f, std::floor((width - 2 * pad) / glyph))); }
    float boxWidth(size_t chars) const { return static_cast<float>(chars) * glyph + 2 * pad; }
    float boxHeight(size_t rows) const { return static_cast<float>(rows) * lineGap + 10 * scale; }
};

inline UiMetrics uiMetrics(float scale) {
    UiMetrics m;
    m.scale = scale;
    m.glyph = std::round(16 * scale);
    m.lineGap = std::round(22 * scale);
    m.small = std::round(12 * scale);
    m.pad = std::round(8 * scale);
    return m;
}

struct Rect {
    float x = 0, y = 0, w = 0, h = 0;
    float right() const { return x + w; }
    float bottom() const { return y + h; }
    bool empty() const { return w <= 0 || h <= 0; }
};

inline bool overlaps(const Rect& a, const Rect& b) {
    return !a.empty() && !b.empty() && a.x < b.right() && b.x < a.right() && a.y < b.bottom() && b.y < a.bottom();
}

// Text cut to `cols` characters, ending in "~" when it was cut.
inline std::string fitText(const std::string& text, size_t cols) {
    if (text.size() <= cols) return text;
    return cols < 2 ? text.substr(0, cols) : text.substr(0, cols - 1) + "~";
}

// The longest line of a text, in characters.
inline size_t longestLine(const std::string& text) {
    size_t best = 0, run = 0;
    for (char c : text) {
        if (c == '\n') run = 0;
        else best = std::max(best, ++run);
    }
    return best;
}

// Text broken at spaces into lines of at most `cols` characters (a longer word is cut). Lines are joined with '\n'.
inline std::string wrapText(const std::string& text, size_t cols) {
    if (cols == 0) return text;
    std::string out, line, word;
    auto flushWord = [&] {
        while (word.size() > cols) {
            if (!line.empty()) out += line + "\n", line.clear();
            out += word.substr(0, cols) + "\n";
            word.erase(0, cols);
        }
        if (word.empty()) return;
        if (!line.empty() && line.size() + 1 + word.size() > cols) out += line + "\n", line.clear();
        line += (line.empty() ? "" : " ") + word;
        word.clear();
    };
    for (char c : text) {
        if (c == ' ' || c == '\n') {
            flushWord();
            if (c == '\n') out += line + "\n", line.clear();
        } else {
            word += c;
        }
    }
    flushWord();
    return out + line;
}

inline size_t lineCount(const std::string& text) { return 1 + static_cast<size_t>(std::count(text.begin(), text.end(), '\n')); }

}  // namespace streetkit::app

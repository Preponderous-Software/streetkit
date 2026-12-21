// When the walk may start its next tile. streetkit uploads a tile on the frame thread, a few milliseconds a frame within
// its upload budget (or in one piece with a budget of 0), so a tile still costs its whole upload, spread or not. The pacer keeps loads to one a frame and spaces them by what the last one cost:
// a heavy tile earns a longer rest, so two heavy loads never land back to back and read as one long stall. A viewer with
// no ground to stand on is never made to wait.
#pragma once

#include <algorithm>

namespace streetkit::app {

class LoadPacer {
public:
    static constexpr float kBaseGap = 0.12f;   // seconds between loads at the least
    static constexpr float kPerMs = 0.002f;    // extra seconds of rest per millisecond the last load took
    static constexpr float kMaxGap = 0.4f;

    // Seconds to wait after a load that took loadMs.
    static float gapAfter(double loadMs) {
        return std::clamp(kBaseGap + kPerMs * static_cast<float>(std::max(0.0, loadMs)), kBaseGap, kMaxGap);
    }

    // Time passing, in seconds.
    void tick(float dt) { since_ += dt; }
    bool due(bool groundMissing) const { return groundMissing || since_ >= gap_; }
    // A load happened and took loadMs.
    void loaded(double loadMs) {
        since_ = 0;
        gap_ = gapAfter(loadMs);
    }
    float gap() const { return gap_; }

private:
    float since_ = 1.0f, gap_ = kBaseGap;
};

}  // namespace streetkit::app

// Reads and decodes tile files on a worker thread, so the walk's frame loop never waits on the disk.
//
// streetkit's stream asks a tile source for a tile and takes Pending as "not yet, ask again". Reading a 2 MB tile
// and parsing it took 40 to 80 ms on the frame thread, a hitch each time the walker crossed into new ground. The
// reader starts that work on a thread and hands the result over on a later ask. Uploading to the GPU stays on the
// frame thread, because the GL context is its own.
#pragma once

#include <condition_variable>
#include <deque>
#include <map>
#include <mutex>
#include <string>
#include <thread>

#include "tile.h"
#include "tile_stream.h"

namespace streetkit::app {

class TileReader {
public:
    explicit TileReader(Manifest& manifest) : manifest_(manifest), worker_([this] { run(); }) {}
    TileReader(const TileReader&) = delete;
    TileReader& operator=(const TileReader&) = delete;
    ~TileReader() {
        {
            std::lock_guard<std::mutex> lock(m_);
            stop_ = true;
        }
        wake_.notify_all();
        worker_.join();
    }

    // The stream's tile source. Blocking reads the file here and now, for the first screen and for a jump, where
    // the player is waiting for the ground to stand on. Otherwise Pending until the worker has the tile.
    TileFetch fetch(TileKey k, Tile& out, std::string* why, bool blocking) {
        if (blocking) return read(k, out, why) ? TileFetch::Ready : TileFetch::Failed;
        std::unique_lock<std::mutex> lock(m_);
        auto it = done_.find(k);
        if (it == done_.end()) {
            if (!queued_(k)) {
                todo_.push_back(k);
                wake_.notify_one();
            }
            return TileFetch::Pending;
        }
        Done d = std::move(it->second);
        done_.erase(it);
        lock.unlock();
        if (!d.ok) {
            if (why) *why = d.why;
            return TileFetch::Failed;
        }
        out = std::move(d.tile);
        return TileFetch::Ready;
    }

    // Tiles read and not yet taken, and tiles still to read.
    size_t held() const { std::lock_guard<std::mutex> lock(m_); return done_.size(); }
    size_t queued() const { std::lock_guard<std::mutex> lock(m_); return todo_.size() + (busy_ ? 1 : 0); }

private:
    struct Done {
        bool ok = false;
        Tile tile;
        std::string why;
    };

    bool read(TileKey k, Tile& out, std::string* why) const { return loadTile(manifest_.path(k), out, why); }
    bool queued_(TileKey k) const {
        for (const TileKey& q : todo_) if (q == k) return true;
        return busy_ && current_ == k;
    }

    void run() {
        std::unique_lock<std::mutex> lock(m_);
        for (;;) {
            wake_.wait(lock, [this] { return stop_ || !todo_.empty(); });
            if (stop_) return;
            current_ = todo_.front();
            todo_.pop_front();
            busy_ = true;
            lock.unlock();
            Done d;
            d.ok = read(current_, d.tile, &d.why);
            lock.lock();
            busy_ = false;
            done_[current_] = std::move(d);
        }
    }

    Manifest& manifest_;
    mutable std::mutex m_;
    std::condition_variable wake_;
    std::deque<TileKey> todo_;
    std::map<TileKey, Done> done_;
    TileKey current_;
    bool busy_ = false, stop_ = false;
    std::thread worker_;  // last, so everything above exists before it starts
};

}  // namespace streetkit::app

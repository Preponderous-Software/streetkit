// Buses on their real timetables. Reads the transit file streetkit.transit writes (the layout is at the top of
// streetkit/transit/writer.py) and says where every vehicle is at a given local date and time. Pure: tested without a GPU.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iterator>
#include <stdexcept>
#include <string>
#include <vector>

namespace streetkit {

struct TransitRoute {
    std::string name;
    uint8_t r = 0, g = 0, b = 0;
};

struct Vehicle {
    int route = 0;            // index into Transit::routes()
    double east = 0, north = 0;  // UTM, the tile grid's frame
    double heading = 0;       // radians clockwise from north
    bool atStop = false;      // dwelling at a stop rather than between two
    int stop = -1;            // the stop it is at, or the next it is heading to: an index for Transit::stopName; -1 if unnamed
    double toStop = 0;        // metres along the route to that stop; 0 at it
};

class Transit {
public:
    static Transit parse(const std::vector<char>& bytes) { return Transit(bytes); }

    static Transit load(const std::string& path) {
        std::ifstream in(path, std::ios::binary);
        if (!in) throw std::runtime_error("cannot open transit file " + path);
        return Transit(std::vector<char>(std::istreambuf_iterator<char>(in), {}));
    }

    const std::vector<TransitRoute>& routes() const { return routes_; }
    size_t tripCount() const { return trips_.size(); }

    // The name of a stop, as Vehicle::stop gives it. Empty for -1 and for a file with no names (a version 1 file).
    const std::string& stopName(int index) const {
        static const std::string none;
        return index >= 0 && static_cast<size_t>(index) < stopNames_.size() ? stopNames_[static_cast<size_t>(index)] : none;
    }

    // Every vehicle running at `seconds` after midnight on the local `date` (yyyymmdd). A trip that began yesterday
    // and has run past midnight is found by looking at yesterday's service day too. Only the trips that run on those
    // two days and could be on the road at that time are looked at, so this is cheap enough to call every frame.
    // The index for a date is kept until another date is asked for, so one Transit is for one thread.
    std::vector<Vehicle> vehiclesAt(int date, double seconds) const {
        std::vector<Vehicle> out;
        const std::vector<Run>& runs = runsFor(date);
        const auto first = std::lower_bound(runs.begin(), runs.end(), seconds - longest_,
                                            [](const Run& r, double time) { return r.from < time; });
        for (auto it = first; it != runs.end() && it->from <= seconds; ++it) place(trips_[it->trip], seconds + it->shift, out);
        return out;
    }

    // How many trips run on `date`, however late they start.
    size_t tripsOn(int date) const {
        return static_cast<size_t>(std::count_if(trips_.begin(), trips_.end(),
                                                 [&](const Trip& t) { return runsOn(services_[t.service], date); }));
    }

private:
    static constexpr double kDay = 86400;

    static constexpr uint32_t kNoName = 0xFFFFFFFF;
    struct Stop {
        int32_t arrive, depart;
        float along;
        uint32_t name = kNoName;
    };
    struct Trip {
        uint32_t route, shape, service;
        std::vector<Stop> stops;
    };
    // A trip on the road on one local day: `shift` is what to add to the day's clock to get the trip's own (a day for
    // a trip that began yesterday), and it starts at `from` on the day's clock.
    struct Run {
        uint32_t trip;
        double shift, from;
    };
    struct Shape {
        std::vector<float> x, y, along;  // along[i] is the metres from the first point to point i
    };
    struct Service {
        uint8_t mask = 0;
        uint32_t start = 0, end = 0;
        std::vector<uint32_t> added, removed;
    };

    explicit Transit(const std::vector<char>& bytes) {
        Reader in{bytes.data(), bytes.data() + bytes.size()};
        char magic[8];
        in.copy(magic, 8);
        if (std::memcmp(magic, "SKTRANS1", 8) != 0) throw std::runtime_error("not a transit file");
        in.get<uint32_t>();  // version: 1 has no stop names, and its trips are read the same way
        originEast_ = in.get<double>();
        originNorth_ = in.get<double>();
        const uint32_t routes = in.get<uint32_t>(), shapes = in.get<uint32_t>(), services = in.get<uint32_t>(),
                       trips = in.get<uint32_t>();
        for (uint32_t i = 0; i < routes; ++i) routes_.push_back(readRoute(in));
        for (uint32_t i = 0; i < shapes; ++i) shapes_.push_back(readShape(in));
        for (uint32_t i = 0; i < services; ++i) services_.push_back(readService(in));
        for (uint32_t i = 0; i < trips; ++i) trips_.push_back(readTrip(in));
        if (in.at < in.end) readStopNames(in);  // version 2: the names follow the trips, and version 1 ends there
        for (const Trip& t : trips_) {
            if (t.stops.empty() || t.shape >= shapes_.size() || t.service >= services_.size())
                throw std::runtime_error("transit file has a trip that goes nowhere");
            longest_ = std::max<double>(longest_, t.stops.back().depart - t.stops.front().arrive);
        }
    }

    struct Reader {
        const char* at;
        const char* end;
        void copy(void* to, size_t n) {
            if (static_cast<size_t>(end - at) < n) throw std::runtime_error("transit file is truncated");
            std::memcpy(to, at, n);
            at += n;
        }
        template <class T>
        T get() {
            T v;
            copy(&v, sizeof v);
            return v;
        }
    };

    void readStopNames(Reader& in) {
        const uint32_t names = in.get<uint32_t>();
        for (uint32_t i = 0; i < names; ++i) {
            std::string name(in.get<uint16_t>(), '\0');
            in.copy(name.data(), name.size());
            stopNames_.push_back(std::move(name));
        }
        for (Trip& t : trips_)
            for (Stop& s : t.stops) {
                const uint32_t index = in.get<uint32_t>();
                s.name = index < stopNames_.size() ? index : kNoName;
            }
    }

    static TransitRoute readRoute(Reader& in) {
        TransitRoute r;
        r.name.resize(in.get<uint16_t>());
        in.copy(r.name.data(), r.name.size());
        r.r = in.get<uint8_t>();
        r.g = in.get<uint8_t>();
        r.b = in.get<uint8_t>();
        return r;
    }

    static Shape readShape(Reader& in) {
        Shape s;
        const uint32_t n = in.get<uint32_t>();
        for (uint32_t i = 0; i < n; ++i) {
            s.x.push_back(in.get<float>());
            s.y.push_back(in.get<float>());
            s.along.push_back(i == 0 ? 0.0f : s.along.back() + std::hypot(s.x[i] - s.x[i - 1], s.y[i] - s.y[i - 1]));
        }
        return s;
    }

    static Service readService(Reader& in) {
        Service s;
        s.mask = in.get<uint8_t>();
        in.get<uint8_t>(), in.get<uint8_t>(), in.get<uint8_t>();  // padding
        s.start = in.get<uint32_t>();
        s.end = in.get<uint32_t>();
        const uint32_t added = in.get<uint32_t>(), removed = in.get<uint32_t>();
        for (uint32_t i = 0; i < added; ++i) s.added.push_back(in.get<uint32_t>());
        for (uint32_t i = 0; i < removed; ++i) s.removed.push_back(in.get<uint32_t>());
        return s;
    }

    static Trip readTrip(Reader& in) {
        Trip t;
        t.route = in.get<uint32_t>();
        t.shape = in.get<uint32_t>();
        t.service = in.get<uint32_t>();
        const uint32_t n = in.get<uint32_t>();
        for (uint32_t i = 0; i < n; ++i) {
            Stop s;
            s.arrive = in.get<int32_t>();
            s.depart = in.get<int32_t>();
            s.along = in.get<float>();
            t.stops.push_back(s);
        }
        return t;
    }

public:
    // Days since 1970-01-01 (Howard Hinnant's civil-days algorithm), so the weekday and the day before are exact. Public
    // for the clocks that turn a Unix time into the date vehiclesAt wants (app/mountain_time.h).
    static int64_t daysFromDate(int date) {
        int y = date / 10000;
        const int m = date / 100 % 100, d = date % 100;
        y -= m <= 2;
        const int64_t era = (y >= 0 ? y : y - 399) / 400;
        const int64_t yoe = y - era * 400;
        const int64_t doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
        return era * 146097 + yoe * 365 + yoe / 4 - yoe / 100 + doy - 719468;
    }

    static int dateFromDays(int64_t z) {
        z += 719468;
        const int64_t era = (z >= 0 ? z : z - 146096) / 146097;
        const int64_t doe = z - era * 146097;
        const int64_t yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
        const int64_t doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
        const int64_t mp = (5 * doy + 2) / 153;
        const int d = static_cast<int>(doy - (153 * mp + 2) / 5 + 1);
        const int m = static_cast<int>(mp < 10 ? mp + 3 : mp - 9);
        const int y = static_cast<int>(yoe + era * 400 + (m <= 2));
        return y * 10000 + m * 100 + d;
    }

private:
    static int previousDay(int date) { return dateFromDays(daysFromDate(date) - 1); }

    static int mondayBasedWeekday(int date) {
        const int64_t days = daysFromDate(date);  // 1970-01-01 was a Thursday
        return static_cast<int>(((days + 3) % 7 + 7) % 7);
    }

    static bool contains(const std::vector<uint32_t>& dates, int date) {
        return std::find(dates.begin(), dates.end(), static_cast<uint32_t>(date)) != dates.end();
    }

    static bool runsOn(const Service& s, int date) {
        if (contains(s.removed, date)) return false;
        if (contains(s.added, date)) return true;
        const bool inRange = static_cast<uint32_t>(date) >= s.start && static_cast<uint32_t>(date) <= s.end;
        return inRange && (s.mask >> mondayBasedWeekday(date) & 1);
    }

    // The trips on the road on `date` or on yesterday's service day, by when they start. Built on the first ask for a date.
    const std::vector<Run>& runsFor(int date) const {
        if (indexed_ != date) {
            runs_.clear();
            for (double shift : {0.0, kDay}) {
                const int day = shift == 0 ? date : previousDay(date);
                for (uint32_t i = 0; i < trips_.size(); ++i) {
                    const Trip& t = trips_[i];
                    if (runsOn(services_[t.service], day))
                        runs_.push_back({i, shift, t.stops.front().arrive - shift});
                }
            }
            std::stable_sort(runs_.begin(), runs_.end(), [](const Run& a, const Run& b) { return a.from < b.from; });
            indexed_ = date;
        }
        return runs_;
    }

    // Appends the trip's vehicle if `t` seconds into its service day it is between its first arrival and last departure.
    void place(const Trip& trip, double t, std::vector<Vehicle>& out) const {
        const auto& stops = trip.stops;
        if (t < stops.front().arrive || t > stops.back().depart) return;
        // The first stop whose departure is not before t: the vehicle is at it, or on the way to it from the one before.
        const auto next = std::lower_bound(stops.begin(), stops.end(), t,
                                           [](const Stop& s, double time) { return s.depart < time; });
        double along = next->along;
        bool atStop = t >= next->arrive;
        if (!atStop) {
            const Stop& prev = *(next - 1);
            const double span = next->arrive - prev.depart;
            const double f = span > 0 ? (t - prev.depart) / span : 1.0;
            along = prev.along + (next->along - prev.along) * f;
        }
        Vehicle v = at(shapes_[trip.shape], along);
        v.route = static_cast<int>(trip.route);
        v.atStop = atStop;
        v.stop = next->name == kNoName ? -1 : static_cast<int>(next->name);
        v.toStop = std::max(0.0, next->along - along);
        out.push_back(v);
    }

    Vehicle at(const Shape& s, double along) const {
        Vehicle v;
        if (s.x.size() < 2) {  // a shape of one point is a bus that is not going anywhere: there is no segment to clamp to
            v.east = originEast_ + (s.x.empty() ? 0.0f : s.x[0]);
            v.north = originNorth_ + (s.y.empty() ? 0.0f : s.y[0]);
            return v;
        }
        const size_t last = s.along.size() - 1;
        const auto it = std::lower_bound(s.along.begin(), s.along.end(), static_cast<float>(along));
        const size_t hi = std::clamp<size_t>(static_cast<size_t>(it - s.along.begin()), 1, last);
        const size_t lo = hi - 1;
        const double span = s.along[hi] - s.along[lo];
        const double f = span > 0 ? std::clamp((along - s.along[lo]) / span, 0.0, 1.0) : 0.0;
        v.east = originEast_ + s.x[lo] + (s.x[hi] - s.x[lo]) * f;
        v.north = originNorth_ + s.y[lo] + (s.y[hi] - s.y[lo]) * f;
        v.heading = std::atan2(s.x[hi] - s.x[lo], s.y[hi] - s.y[lo]);
        return v;
    }

    double originEast_ = 0, originNorth_ = 0;
    std::vector<TransitRoute> routes_;
    std::vector<Shape> shapes_;
    std::vector<Service> services_;
    std::vector<Trip> trips_;
    std::vector<std::string> stopNames_;
    double longest_ = 0;  // the longest a trip takes, which bounds how far back a start time can be and still be on the road
    mutable int indexed_ = -1;
    mutable std::vector<Run> runs_;
};

}  // namespace streetkit

// transit.h on a tiny synthetic feed, written to bytes here in the layout streetkit/transit/writer.py documents:
// a vehicle mid-segment, dwelling at a stop, a trip past midnight, and which service days run.
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "transit.h"

using namespace streetkit;

static int failures = 0;
#define CHECK(c)                                                                \
    do {                                                                        \
        if (!(c)) {                                                             \
            std::fprintf(stderr, "%s:%d: CHECK(%s)\n", __FILE__, __LINE__, #c); \
            ++failures;                                                         \
        }                                                                       \
    } while (0)

namespace {

constexpr int kMonday = 20261221, kTuesday = 20261222, kSaturday = 20261226, kSunday = 20261227;
constexpr double kHalfPi = 1.57079632679489661923;
constexpr double kEast0 = 500000, kNorth0 = 4000000;

struct Bytes {
    std::vector<char> data;
    template <class T>
    void put(T v) {
        const char* p = reinterpret_cast<const char*>(&v);
        data.insert(data.end(), p, p + sizeof v);
    }
    void putString(const std::string& s) { data.insert(data.end(), s.begin(), s.end()); }
};

struct StopSpec {
    int arrive, depart;
    float along;
};

// One route, one L-shaped shape (100 m east, then 100 m north), three services, and three trips.
std::vector<char> makeFeed() {
    Bytes b;
    b.putString("SKTRANS1");
    b.put<uint32_t>(1);
    b.put<double>(kEast0);
    b.put<double>(kNorth0);
    b.put<uint32_t>(1), b.put<uint32_t>(1), b.put<uint32_t>(3), b.put<uint32_t>(3);

    b.put<uint16_t>(3), b.putString("Bus"), b.put<uint8_t>(10), b.put<uint8_t>(20), b.put<uint8_t>(30);

    b.put<uint32_t>(3);
    for (float p : {0.f, 0.f, 100.f, 0.f, 100.f, 100.f}) b.put<float>(p);

    // 0: weekdays, but not on the Tuesday it is removed. 1: Saturdays only, plus an added Sunday. 2: every day.
    auto service = [&](uint8_t mask, std::vector<uint32_t> added, std::vector<uint32_t> removed) {
        b.put<uint8_t>(mask), b.put<uint8_t>(0), b.put<uint8_t>(0), b.put<uint8_t>(0);
        b.put<uint32_t>(20261201), b.put<uint32_t>(20261231);
        b.put<uint32_t>(static_cast<uint32_t>(added.size())), b.put<uint32_t>(static_cast<uint32_t>(removed.size()));
        for (uint32_t d : added) b.put(d);
        for (uint32_t d : removed) b.put(d);
    };
    service(0b0011111, {}, {kTuesday});
    service(0b0100000, {kSunday}, {});
    service(0b1111111, {}, {});

    auto trip = [&](uint32_t svc, std::vector<StopSpec> stops) {
        b.put<uint32_t>(0), b.put<uint32_t>(0), b.put(svc), b.put<uint32_t>(static_cast<uint32_t>(stops.size()));
        for (const StopSpec& s : stops) b.put<int32_t>(s.arrive), b.put<int32_t>(s.depart), b.put<float>(s.along);
    };
    // Starts at 08:00, dwells 60 s at the middle stop, ends at 08:10.
    trip(0, {{28800, 28800, 0}, {28900, 28960, 100}, {29200, 29200, 200}});
    trip(1, {{36000, 36000, 0}, {36100, 36100, 200}});
    // The night bus: 23:50 on its service day to 00:10 the next, as 24:10.
    trip(2, {{85800, 85800, 0}, {87000, 87000, 200}});
    return b.data;
}

bool near(double a, double b) { return std::fabs(a - b) < 1e-3; }

void testMidSegment(const Transit& t) {
    // 50 s into a 100 s leg: halfway along the eastward leg.
    auto v = t.vehiclesAt(kMonday, 28850);
    CHECK(v.size() == 1);
    CHECK(near(v[0].east, kEast0 + 50) && near(v[0].north, kNorth0));
    CHECK(near(v[0].heading, kHalfPi));
    CHECK(!v[0].atStop);
    // 120 s past the stop, on the northward leg: heading north.
    v = t.vehiclesAt(kMonday, 29080);
    CHECK(v.size() == 1 && near(v[0].east, kEast0 + 100) && near(v[0].north, kNorth0 + 50) && near(v[0].heading, 0));
}

void testDwell(const Transit& t) {
    for (double s : {28900.0, 28930.0, 28960.0}) {
        const auto v = t.vehiclesAt(kMonday, s);
        CHECK(v.size() == 1 && v[0].atStop && near(v[0].east, kEast0 + 100) && near(v[0].north, kNorth0));
    }
}

void testOutsideTheTrip(const Transit& t) {
    CHECK(t.vehiclesAt(kMonday, 28799).empty());
    CHECK(t.vehiclesAt(kMonday, 29201).empty());
}

void testAfterMidnight(const Transit& t) {
    // 00:00 the next day is 600 s into 23:50's trip: a third of the way along the 200 m route.
    const auto v = t.vehiclesAt(kTuesday, 0);
    CHECK(v.size() == 1);
    const double along = 200.0 * 600 / 1200;  // 100 m: the corner
    CHECK(near(v[0].east, kEast0 + along) && near(v[0].north, kNorth0));
    CHECK(t.vehiclesAt(kTuesday, 700).empty());  // the trip ended at 00:10; Monday's night bus is gone
}

void testServiceDays(const Transit& t) {
    CHECK(t.vehiclesAt(kTuesday, 28850).empty());     // removed that day
    CHECK(t.vehiclesAt(kSaturday, 36050).size() == 1);  // the weekend service runs on its Saturday
    CHECK(t.vehiclesAt(kSunday, 36050).size() == 1);    // and on the Sunday added to it
    CHECK(t.vehiclesAt(kMonday, 36050).empty());
    CHECK(t.vehiclesAt(20260101, 28850).empty());       // outside the calendar's date range
    CHECK(t.tripsOn(kMonday) == 2 && t.tripsOn(kTuesday) == 1 && t.tripsOn(kSaturday) == 2);
}

void testMalformedInput() {
    bool threw = false;
    try {
        Transit::parse(std::vector<char>{'x', 'y'});
    } catch (const std::runtime_error&) {
        threw = true;
    }
    CHECK(threw);
}

}  // namespace

int main() {
    const Transit t = Transit::parse(makeFeed());
    CHECK(t.routes().size() == 1 && t.routes()[0].name == "Bus" && t.routes()[0].b == 30);
    testMidSegment(t);
    testDwell(t);
    testOutsideTheTrip(t);
    testAfterMidnight(t);
    testServiceDays(t);
    testMalformedInput();
    if (failures) std::fprintf(stderr, "%d failures\n", failures);
    return failures ? 1 : 0;
}

// The local date in Colorado for a Unix time, which is the date a transit file's timetable wants (transit.h). Mountain
// Standard Time is UTC-7; daylight saving makes it UTC-6 from 02:00 on the second Sunday of March until 02:00 on the
// first Sunday of November (the United States' rule since 2007). Pure: tested without a GPU.
#pragma once

#include <cstdint>

#include "transit.h"

namespace streetkit::app {

namespace detail {

constexpr int64_t kSecondsInDay = 86400;

// The Unix day (days since 1970-01-01) of the `nth` Sunday of a month; 1970-01-01 was a Thursday.
inline int64_t nthSunday(int year, int month, int nth) {
    const int64_t first = Transit::daysFromDate(year * 10000 + month * 100 + 1);
    const int64_t toSunday = ((3 - first) % 7 + 7) % 7;  // days from the 1st to the first Sunday: (days + 4) % 7 is 0 on a Sunday
    return first + toSunday + 7 * (nth - 1);
}

}  // namespace detail

// True while clocks in Colorado are on daylight time at this Unix time (seconds, UTC).
inline bool mountainDaylightTime(int64_t unixSeconds) {
    const int64_t day = (unixSeconds - 7 * 3600) / detail::kSecondsInDay;
    const int year = Transit::dateFromDays(day) / 10000;
    const int64_t begins = detail::nthSunday(year, 3, 2) * detail::kSecondsInDay + 9 * 3600;  // 02:00 MST
    const int64_t ends = detail::nthSunday(year, 11, 1) * detail::kSecondsInDay + 8 * 3600;   // 02:00 MDT
    return unixSeconds >= begins && unixSeconds < ends;
}

// Seconds the local clock is ahead of UTC (negative: behind).
inline int64_t mountainOffset(int64_t unixSeconds) { return mountainDaylightTime(unixSeconds) ? -6 * 3600 : -7 * 3600; }

// The local calendar date as yyyymmdd.
inline int mountainDate(int64_t unixSeconds) {
    const int64_t local = unixSeconds + mountainOffset(unixSeconds);
    const int64_t days = local >= 0 ? local / detail::kSecondsInDay : -((-local + detail::kSecondsInDay - 1) / detail::kSecondsInDay);
    return Transit::dateFromDays(days);
}

}  // namespace streetkit::app

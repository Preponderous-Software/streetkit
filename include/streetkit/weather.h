// Seasons and weather: what the date and the weather say about leaves, grass, snow, light and haze. Pure: tested without
// a GPU. weather_view.h draws the sky and the falling rain or snow from these numbers, and Stream (tile_stream.h) paints
// the ground and the trees with them.
//
// The weather is chosen, never fetched. "Auto" draws one kind of day for each date from the month's odds (a Climate), the
// same one on every run, so two players on the same day see the same sky. Fort Collins' odds are built in; a game on
// another map passes its own table.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <ctime>

#include "night.h"

namespace streetkit {

// ---------------------------------------------------------------------------------------------------------- the date

struct Date {
    int year = 2026, month = 1, day = 1;   // the calendar day, month from 1
    bool operator==(const Date& o) const { return year == o.year && month == o.month && day == o.day; }
};

// Days since 1970-01-01 (Howard Hinnant's civil-calendar arithmetic), so that dates can be stepped and counted.
inline int daysFromCivil(Date d) {
    const int y = d.year - (d.month <= 2 ? 1 : 0), era = (y >= 0 ? y : y - 399) / 400, yoe = y - era * 400;
    const int doy = (153 * (d.month + (d.month > 2 ? -3 : 9)) + 2) / 5 + d.day - 1, doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + doe - 719468;
}

inline Date civilFromDays(int z) {
    z += 719468;
    const int era = (z >= 0 ? z : z - 146096) / 146097, doe = z - era * 146097, yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    const int doy = doe - (365 * yoe + yoe / 4 - yoe / 100), mp = (5 * doy + 2) / 153;
    Date d;
    d.day = doy - (153 * mp + 2) / 5 + 1;
    d.month = mp + (mp < 10 ? 3 : -9);
    d.year = yoe + era * 400 + (d.month <= 2 ? 1 : 0);
    return d;
}

inline Date addDays(Date d, int days) { return civilFromDays(daysFromCivil(d) + days); }

// 1 to 366.
inline int dayOfYear(Date d) { return daysFromCivil(d) - daysFromCivil({d.year, 1, 1}) + 1; }

// The calendar's day today, on this machine's clock.
inline Date today() {
    const std::time_t now = std::time(nullptr);
    const std::tm* local = std::localtime(&now);
    return local ? Date{local->tm_year + 1900, local->tm_mon + 1, local->tm_mday} : Date{};
}

// "2026-10-15" as a Date. False for anything else, and for a day the calendar does not have.
inline bool parseDate(const char* text, Date& out) {
    int y = 0, m = 0, d = 0;
    char tail = 0;
    if (!text || std::sscanf(text, "%d-%d-%d%c", &y, &m, &d, &tail) != 3 || y < 1900 || y > 2200 || m < 1 || m > 12 || d < 1) return false;
    const Date date{y, m, d};
    if (!(civilFromDays(daysFromCivil(date)) == date)) return false;
    out = date;
    return true;
}

// ------------------------------------------------------------------------------------------------------ the season

// The leaves of a tree on a day: how much of its crown is left, and how far it has turned from green. A tree turns and
// drops its leaves a few days before or after its neighbour (`tree` is any number that stays the same for that tree).
struct Foliage {
    float leaf = 1;     // 1 full, 0 bare
    float turned = 0;   // 0 green, 1 in full autumn colour
};

constexpr float kLeafJitterDays = 9;   // how many days a tree comes before or after the average one

constexpr double kTropic = 23.4;    // degrees: between the tropics no tree drops its leaves for the winter and no lawn dies back
constexpr float kMidsummer = 190;   // so every day there is this one

// The day of the year as felt in the northern hemisphere: south of the equator the seasons run half a year apart.
inline float seasonalDay(int dayOfTheYear, double latitudeDegrees) {
    if (std::fabs(latitudeDegrees) < kTropic) return kMidsummer;
    return static_cast<float>(latitudeDegrees < 0 ? (dayOfTheYear + 182) % 365 : dayOfTheYear);
}

inline Foliage foliageOn(float day, uint32_t tree) {
    const float jitter = (static_cast<float>(tree % 1000) / 999.0f * 2 - 1) * kLeafJitterDays, d = day + jitter;
    Foliage f;
    if (d < 200) {   // spring: the buds open from mid April to early May
        f.leaf = smoothBetween(105, 132, d);
        return f;
    }
    f.turned = smoothBetween(258, 280, d);   // yellow from the third week of September, at its best in mid October
    f.leaf = 1 - smoothBetween(296, 318, d);
    return f;
}

// How dry the grass is: green from May to the end of summer, straw by the first frosts, dormant all winter.
inline float grassDryness(float day) {
    return day < 200 ? 1 - smoothBetween(85, 125, day) : smoothBetween(250, 320, day);
}

// What a player picks to see, whatever the date: a season on its date in the middle of it.
enum class SeasonChoice : int { Auto, Spring, Summer, Autumn, Winter };
constexpr int kSeasonChoices = 5;

inline const char* seasonName(SeasonChoice c) {
    static const char* const names[kSeasonChoices] = {"Auto", "Spring", "Summer", "Autumn", "Winter"};
    return names[static_cast<int>(c)];
}

// The date a chosen season is drawn on. Auto keeps the real one.
inline Date seasonDate(SeasonChoice c, Date real) {
    switch (c) {
    case SeasonChoice::Spring: return {real.year, 5, 5};
    case SeasonChoice::Summer: return {real.year, 7, 15};
    case SeasonChoice::Autumn: return {real.year, 10, 15};
    case SeasonChoice::Winter: return {real.year, 1, 20};
    default: return real;
    }
}

// -------------------------------------------------------------------------------------------------------- the weather

enum class Sky : int { Clear, Overcast, Rain, Snow, Fog };
constexpr int kSkies = 5;

inline const char* skyName(Sky s) {
    static const char* const names[kSkies] = {"Clear", "Overcast", "Rain", "Snow", "Fog"};
    return names[static_cast<int>(s)];
}

// What a player picks: the weather of the day, or one kind of sky whatever the date.
enum class WeatherChoice : int { Auto, Clear, Overcast, Rain, Snow, Fog };
constexpr int kWeatherChoices = 6;

inline const char* weatherName(WeatherChoice c) {
    return c == WeatherChoice::Auto ? "Auto" : skyName(static_cast<Sky>(static_cast<int>(c) - 1));
}

// A month's odds, out of a hundred days, for each kind of sky in the order of Sky.
using MonthOdds = std::array<int, kSkies>;
using Climate = std::array<MonthOdds, 12>;

// Fort Collins, Colorado: sunny most days, snow from October to May (March is the snowiest month), summer storms.
inline const Climate& fortCollinsClimate() {
    static const Climate climate = {{
        {55, 20, 0, 18, 7}, {55, 20, 0, 19, 6}, {52, 20, 3, 22, 3}, {52, 22, 10, 14, 2}, {50, 26, 19, 3, 2}, {62, 19, 17, 0, 2},
        {64, 18, 17, 0, 1}, {66, 17, 16, 0, 1}, {70, 15, 11, 1, 3}, {68, 18, 6, 5, 3}, {58, 22, 1, 14, 5}, {56, 20, 0, 17, 7},
    }};
    return climate;
}

inline uint32_t dayHash(Date d) { return mixHash(mixHash(2166136261u, static_cast<uint32_t>(d.year)), static_cast<uint32_t>(dayOfYear(d))); }

// The weather of a day under a climate: the same for the same date, whoever asks.
inline Sky skyOn(const Climate& climate, Date d) {
    const MonthOdds& odds = climate[static_cast<size_t>(std::clamp(d.month, 1, 12) - 1)];
    int roll = static_cast<int>(dayHash(d) % 100);
    for (int s = 0; s < kSkies; ++s) {
        roll -= odds[static_cast<size_t>(s)];
        if (roll < 0) return static_cast<Sky>(s);
    }
    return Sky::Clear;
}

// Days snow lies after a fall: a week in the dead of winter, a day or two at the edges of the season, none in summer.
inline int snowLies(int month) {
    if (month == 12 || month <= 2) return 5;
    if (month == 3 || month == 11) return 3;
    return month == 4 || month == 10 ? 1 : 0;
}

// How much of the ground the snow of recent days still covers: all of it on the day it falls, less each day after.
inline float snowCoverOn(const Climate& climate, Date d) {
    float cover = 0;
    for (int back = 0; back <= snowLies(d.month); ++back) {
        const Date then = addDays(d, -back);
        if (skyOn(climate, then) == Sky::Snow) cover = std::max(cover, 1 - static_cast<float>(back) / static_cast<float>(snowLies(d.month) + 1));
    }
    return cover;
}

// Everything the look of a moment depends on.
struct Conditions {
    Sky sky = Sky::Clear;
    float snowCover = 0;      // 0 bare ground, 1 white
    float day = 196;          // the day of the year in the northern hemisphere's terms, 1 to 366
};

inline Conditions conditionsFor(WeatherChoice weather, SeasonChoice season, Date realDate, double latitudeDegrees, const Climate& climate) {
    const Date date = seasonDate(season, realDate);
    Conditions c;
    c.day = seasonalDay(dayOfYear(date), latitudeDegrees);
    c.sky = weather == WeatherChoice::Auto ? skyOn(climate, date) : static_cast<Sky>(static_cast<int>(weather) - 1);
    c.snowCover = c.sky == Sky::Snow ? 1.0f : c.sky == Sky::Rain ? 0.0f : snowCoverOn(climate, date);
    if (latitudeDegrees < 0 && c.sky != Sky::Snow) c.snowCover = 0;   // the climate table is of the north
    return c;
}

// -------------------------------------------------------------------------------------------------------- the ground

// The ground's look, in steps coarse enough that a change means tiles repainted only when something shows: snow in eighths,
// dry grass in quarters. Equal looks paint equal tiles.
struct GroundLook {
    int snow = 0, dry = 0;
    static constexpr int kSnowSteps = 8, kDrySteps = 4;
    bool plain() const { return snow == 0 && dry == 0; }
    bool operator==(const GroundLook& o) const { return snow == o.snow && dry == o.dry; }
    bool operator!=(const GroundLook& o) const { return !(*this == o); }
};

inline GroundLook groundLookFor(const Conditions& c) {
    GroundLook l;
    l.snow = static_cast<int>(std::lround(std::clamp(c.snowCover, 0.0f, 1.0f) * GroundLook::kSnowSteps));
    l.dry = static_cast<int>(std::lround(grassDryness(c.day) * GroundLook::kDrySteps));
    return l;
}

// What a surface is, for how snow lies on it.
enum class Surface { Ground, Roof, Road, Path };

// Linear light, as every colour Strata takes.
constexpr float kSnowColor[3] = {0.84f, 0.84f, 0.83f};
constexpr float kStrawColor[3] = {0.40f, 0.31f, 0.12f}, kDormantColor[3] = {0.27f, 0.22f, 0.13f};

// A number in [0, 1) that is the same for the same place, so that patches of snow stay where they are.
inline float placeNoise(float x, float z) {
    const uint32_t h = mixHash(mixHash(2166136261u, static_cast<uint32_t>(std::lround(x * 0.25f))), static_cast<uint32_t>(std::lround(z * 0.25f)));
    return static_cast<float>(h & 0xffff) / 65536.0f;
}

// Paints a colour for the look. `normalY` is the surface's up component, 1 for flat ground and roof, 0 for a wall.
// Snow lies on what faces up: all of a lawn, less on a steep roof, none on a wall, and little on a road, which traffic
// clears. Where snow is partial (days after a fall) it is patchy, the same patches each time.
inline void paintGround(float rgb[3], Surface kind, float x, float z, float normalY, const GroundLook& look) {
    if (look.plain()) return;
    if (kind == Surface::Ground && look.dry > 0) {
        const float greenness = std::clamp((rgb[1] - std::max(rgb[0], rgb[2])) * 12.0f, 0.0f, 1.0f);
        const float dry = static_cast<float>(look.dry) / GroundLook::kDrySteps, dormant = smoothBetween(0.5f, 1.0f, dry);
        const float amount = greenness * std::min(dry / 0.5f, 1.0f) * 0.85f;
        for (int c = 0; c < 3; ++c) rgb[c] += (kStrawColor[c] + (kDormantColor[c] - kStrawColor[c]) * dormant - rgb[c]) * amount;
    }
    if (look.snow == 0) return;
    const float cover = static_cast<float>(look.snow) / GroundLook::kSnowSteps;
    const float dark = 1 - smoothBetween(0.10f, 0.28f, 0.2126f * rgb[0] + 0.7152f * rgb[1] + 0.0722f * rgb[2]);   // asphalt
    const float lies = kind == Surface::Road ? 0.55f : kind == Surface::Path ? 0.85f : kind == Surface::Roof ? 1.0f : 1 - 0.45f * dark;
    const float facing = smoothBetween(0.45f, 0.85f, normalY);
    const float patch = smoothBetween(placeNoise(x, z) - 0.15f, placeNoise(x, z) + 0.15f, cover * 1.3f - 0.15f);
    const float share = facing * lies * (cover >= 1 ? 1.0f : patch);
    for (int c = 0; c < 3; ++c) rgb[c] += (kSnowColor[c] - rgb[c]) * share;
}

// ---------------------------------------------------------------------------------------------------------- the trees

// The colours of an autumn crown: mostly gold and yellow, as aspen and cottonwood, some orange and a few red.
inline void autumnColor(uint32_t tree, float out[3]) {
    static const float palette[6][3] = {{0.60f, 0.43f, 0.04f}, {0.50f, 0.30f, 0.03f}, {0.55f, 0.17f, 0.02f},
                                        {0.36f, 0.05f, 0.03f}, {0.30f, 0.17f, 0.04f}, {0.66f, 0.50f, 0.06f}};
    static const int pick[10] = {0, 0, 5, 5, 1, 1, 2, 2, 3, 4};
    const float* p = palette[pick[(tree >> 12) % 10]];
    for (int c = 0; c < 3; ++c) out[c] = p[c];
}

// A crown with less of its leaves left than this is drawn as bare branches.
constexpr float kBareBelow = 0.12f;

}  // namespace streetkit

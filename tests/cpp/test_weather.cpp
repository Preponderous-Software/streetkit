// Unit tests for the seasons and weather (weather.h, atmosphere.h): the calendar, what a date and a climate say about the
// sky, the leaves and the snow, and where rain falls. No GPU.
#include <cmath>
#include <cstdio>
#include <set>
#include <string>

#include "atmosphere.h"
#include "weather.h"

using namespace streetkit;

static int failures = 0;
#define CHECK(c)                                                                \
    do {                                                                        \
        if (!(c)) {                                                             \
            std::fprintf(stderr, "%s:%d: CHECK(%s)\n", __FILE__, __LINE__, #c); \
            ++failures;                                                         \
        }                                                                       \
    } while (0)

static void testCalendar() {
    CHECK(daysFromCivil({1970, 1, 1}) == 0 && daysFromCivil({2000, 3, 1}) == 11017);
    CHECK(civilFromDays(11017) == Date({2000, 3, 1}));
    CHECK(dayOfYear({2026, 1, 1}) == 1 && dayOfYear({2026, 12, 31}) == 365 && dayOfYear({2024, 12, 31}) == 366 && dayOfYear({2026, 10, 15}) == 288);
    CHECK(addDays({2026, 3, 1}, -1) == Date({2026, 2, 28}) && addDays({2024, 3, 1}, -1) == Date({2024, 2, 29}) && addDays({2026, 12, 31}, 1) == Date({2027, 1, 1}));
    Date d;
    CHECK(parseDate("2026-07-04", d) && d == Date({2026, 7, 4}));
    CHECK(!parseDate("2026-02-30", d) && !parseDate("tomorrow", d) && !parseDate("2026-13-01", d) && !parseDate("2026-07-04x", d) && d == Date({2026, 7, 4}));
}

static void testFoliage() {
    // A tree in the middle of the average: bare in January, in leaf in July, in colour in the middle of October.
    const uint32_t tree = 500;
    CHECK(foliageOn(20, tree).leaf == 0);
    CHECK(foliageOn(196, tree).leaf == 1 && foliageOn(196, tree).turned == 0);
    CHECK(foliageOn(288, tree).turned > 0.95f && foliageOn(288, tree).leaf == 1);
    CHECK(foliageOn(340, tree).leaf == 0);
    CHECK(foliageOn(110, tree).leaf < 0.3f && foliageOn(125, tree).leaf > 0.3f && foliageOn(125, tree).leaf < 1);   // the buds open
    // Neighbours do not turn on the same day: across the trees the leaves are partly down in early November.
    int bare = 0, leafy = 0;
    for (uint32_t t = 0; t < 1000; ++t) (foliageOn(307, t).leaf < kBareBelow ? bare : leafy)++;
    CHECK(bare > 100 && leafy > 100);
    CHECK(seasonalDay(20, 40) == 20 && seasonalDay(20, -35) == 202);
    CHECK(foliageOn(seasonalDay(15, 20.9), 7).leaf == 1 && foliageOn(seasonalDay(15, -10), 7).turned == 0 && grassDryness(seasonalDay(355, 20.9)) == 0);   // the south is half a year out
    CHECK(grassDryness(196) == 0 && grassDryness(20) == 1 && grassDryness(110) > 0 && grassDryness(110) < 1 && grassDryness(300) > 0.5f);
}

static void testClimate() {
    const Climate& fc = fortCollinsClimate();
    for (const MonthOdds& month : fc) {
        int total = 0;
        for (int odds : month) total += odds;
        CHECK(total == 100);
    }
    // Deterministic: the same day, the same sky, and over a year the odds are kept: some snow in winter, none in summer, mostly clear.
    int counts[kSkies] = {};
    int summerSnow = 0, winterSnow = 0, winterRain = 0;
    for (int y = 2020; y < 2030; ++y) {
        for (int doy = 0; doy < 365; ++doy) {
            const Date d = addDays({y, 1, 1}, doy);
            CHECK(skyOn(fc, d) == skyOn(fc, d));
            const Sky s = skyOn(fc, d);
            ++counts[static_cast<int>(s)];
            if (d.month >= 6 && d.month <= 8 && s == Sky::Snow) ++summerSnow;
            if ((d.month == 12 || d.month <= 2) && s == Sky::Snow) ++winterSnow;
            if ((d.month == 12 || d.month <= 2) && s == Sky::Rain) ++winterRain;
        }
    }
    CHECK(summerSnow == 0 && winterRain == 0 && winterSnow > 120 && winterSnow < 250);   // 10 winters of 90 days at about 18%
    CHECK(counts[0] > 3650 * 50 / 100 && counts[0] < 3650 * 70 / 100);
    for (int s = 0; s < kSkies; ++s) CHECK(counts[s] > 0);
}

static void testSnowCover() {
    const Climate& fc = fortCollinsClimate();
    Date snowy{2026, 1, 1};
    while (skyOn(fc, snowy) != Sky::Snow) snowy = addDays(snowy, 1);
    CHECK(snowCoverOn(fc, snowy) == 1);
    // It lies on for days and thins out: never more on a later day than the one it fell on, unless more falls.
    Date next = addDays(snowy, 1);
    if (skyOn(fc, next) != Sky::Snow) CHECK(snowCoverOn(fc, next) < 1 && snowCoverOn(fc, next) > 0);
    CHECK(snowCoverOn(fc, {2026, 7, 15}) == 0);
    // A fixed season and weather: snow is white whatever the season, rain washes it off, and Auto in July is bare.
    CHECK(conditionsFor(WeatherChoice::Snow, SeasonChoice::Summer, {2026, 12, 21}, 40.6, fc).snowCover == 1);
    CHECK(conditionsFor(WeatherChoice::Rain, SeasonChoice::Winter, {2026, 7, 1}, 40.6, fc).snowCover == 0);
    const Conditions summer = conditionsFor(WeatherChoice::Auto, SeasonChoice::Summer, {2026, 12, 21}, 40.6, fc);
    CHECK(summer.snowCover == 0 && summer.day == 196);
    CHECK(conditionsFor(WeatherChoice::Fog, SeasonChoice::Auto, {2026, 10, 15}, 40.6, fc).sky == Sky::Fog);
    CHECK(conditionsFor(WeatherChoice::Auto, SeasonChoice::Auto, {2026, 3, 9}, 40.6, fc).sky == skyOn(fc, {2026, 3, 9}));
    CHECK(conditionsFor(WeatherChoice::Clear, SeasonChoice::Autumn, {2026, 1, 1}, -35, fc).day == (288 + 182) % 365);
}

static void testGroundLook() {
    GroundLook none;
    float grass[3] = {0.05f, 0.20f, 0.04f}, before[3] = {0.05f, 0.20f, 0.04f};
    paintGround(grass, Surface::Ground, 3, 4, 1, none);
    CHECK(grass[0] == before[0] && grass[1] == before[1] && grass[2] == before[2]);   // plain paints nothing

    Conditions c;
    c.snowCover = 1;
    c.day = 20;
    const GroundLook winter = groundLookFor(c);
    CHECK(winter.snow == GroundLook::kSnowSteps && winter.dry == GroundLook::kDrySteps && !winter.plain());
    c.day = 196;
    c.snowCover = 0;
    CHECK(groundLookFor(c).plain());
    c.snowCover = 0.51f;
    CHECK(groundLookFor(c).snow == 4);

    // Snow: white on flat ground and roofs, not on a wall, and less on an asphalt road than on a lawn.
    auto paint = [&](Surface kind, float normalY, float r, float g, float b) {
        float rgb[3] = {r, g, b};
        paintGround(rgb, kind, 12.5f, -7.5f, normalY, winter);
        return rgb[0] + rgb[1] + rgb[2];
    };
    const float snow = kSnowColor[0] + kSnowColor[1] + kSnowColor[2];
    CHECK(std::fabs(paint(Surface::Roof, 1, 0.1f, 0.05f, 0.04f) - snow) < 1e-4f);
    CHECK(std::fabs(paint(Surface::Ground, 1, 0.5f, 0.5f, 0.5f) - snow) < 1e-4f);
    CHECK(paint(Surface::Roof, 0, 0.1f, 0.05f, 0.04f) == 0.1f + 0.05f + 0.04f);
    const float asphalt = paint(Surface::Ground, 1, 0.04f, 0.04f, 0.04f), road = paint(Surface::Road, 1, 0.2f, 0.2f, 0.2f);
    CHECK(asphalt < snow - 0.1f && asphalt > 0.12f && road < snow - 0.2f);
    CHECK(paint(Surface::Roof, 0.6f, 0.1f, 0.05f, 0.04f) > 0.2f && paint(Surface::Roof, 0.6f, 0.1f, 0.05f, 0.04f) < snow);   // a steep roof holds less

    // Dry grass: green turns to straw and then to winter's dormant brown; stone and a roof stay as they were.
    GroundLook dry;
    dry.dry = GroundLook::kDrySteps;
    float lawn[3] = {0.05f, 0.20f, 0.04f}, stone[3] = {0.3f, 0.3f, 0.3f};
    paintGround(lawn, Surface::Ground, 0, 0, 1, dry);
    paintGround(stone, Surface::Ground, 0, 0, 1, dry);
    CHECK(lawn[0] > 0.2f && lawn[1] < 0.3f && lawn[0] > lawn[2] && stone[0] == 0.3f);
    // Patches: half the cover leaves some of the ground bare and some white, the same each time.
    GroundLook half;
    half.snow = 4;
    int white = 0;
    for (int i = 0; i < 400; ++i) {
        float rgb[3] = {0.05f, 0.2f, 0.04f}, again[3] = {0.05f, 0.2f, 0.04f};
        paintGround(rgb, Surface::Ground, static_cast<float>(i) * 4.3f, 9, 1, half);
        paintGround(again, Surface::Ground, static_cast<float>(i) * 4.3f, 9, 1, half);
        CHECK(rgb[0] == again[0] && rgb[1] == again[1]);
        if (rgb[0] > 0.5f) ++white;
    }
    CHECK(white > 80 && white < 320);
}

static void testAtmosphere() {
    const float noon = 60, night = -40;
    const Atmosphere clear = atmosphereFor(Sky::Clear, noon, 1600);
    CHECK(clear.sunIntensity == 1 && clear.farPlane == 1600 && clear.veil[3] == 0 && clear.precipitation == 0);
    const Atmosphere rain = atmosphereFor(Sky::Rain, noon, 1600), snow = atmosphereFor(Sky::Snow, noon, 1600), fog = atmosphereFor(Sky::Fog, noon, 1600);
    const Atmosphere over = atmosphereFor(Sky::Overcast, noon, 1600);
    CHECK(over.sunIntensity < 0.6f && over.farPlane == 1600 && over.veil[3] > 0.5f && over.precipitation == 0);
    CHECK(rain.precipitation > 0 && !rain.snowing && snow.snowing && snow.precipitation > 0);
    CHECK(fog.farPlane < rain.farPlane && fog.farPlane >= 120 && fog.farPlane < 400 && fog.precipitation == 0);
    CHECK(atmosphereFor(Sky::Fog, noon, 100).farPlane == 100);   // never past the game's own view
    // Fog is near the colour of the horizon, so the veil and the ground's haze meet, but a greyer one.
    float horizon[3];
    horizonColor(noon, horizon);
    CHECK(std::fabs(fog.veil[0] - horizon[0]) < 0.2f && std::fabs(fog.veil[2] - horizon[2]) < 0.2f && fog.veil[3] > 0.9f);
    // At night the same weather is dark, not grey.
    const Atmosphere dark = atmosphereFor(Sky::Overcast, night, 1600);
    CHECK(dark.veil[0] < 0.1f && dark.veil[1] < 0.1f && over.veil[0] > 0.5f && dark.ambientLift[0] == 0);
    CHECK(over.ambientLift[0] > 0);
}

static void testParticles() {
    const float eye[3] = {100.3f, 12.0f, -40.7f};
    std::set<long> seen;
    for (int i = 0; i < kRainDrops; ++i) {
        float p[3], later[3];
        particleAt(i, 5.0f, eye, kRainSpeed, 0, p);
        // Within the box around the viewer, and the same on every call.
        CHECK(std::fabs(p[0] - eye[0]) <= kPrecipBox * 0.5f + 1e-3f && std::fabs(p[2] - eye[2]) <= kPrecipBox * 0.5f + 1e-3f);
        CHECK(p[1] >= eye[1] - kPrecipHeight * 0.45f - 1e-3f && p[1] <= eye[1] + kPrecipHeight * 0.55f + 1e-3f);
        particleAt(i, 5.0f, eye, kRainSpeed, 0, later);
        CHECK(p[0] == later[0] && p[1] == later[1]);
        seen.insert(std::lround(p[0] * 10) * 100003 + std::lround(p[2] * 10));
    }
    CHECK(seen.size() > static_cast<size_t>(kRainDrops) * 9 / 10);   // spread, not stacked
    // A drop falls at its speed, and wraps from the bottom of the box to the top.
    float a[3], b[3];
    particleAt(7, 1.0f, eye, kRainSpeed, 0, a);
    particleAt(7, 1.05f, eye, kRainSpeed, 0, b);
    CHECK(std::fabs((a[1] - b[1]) - kRainSpeed * 0.05f) < 1e-3f || std::fabs((b[1] - a[1]) - (kPrecipHeight - kRainSpeed * 0.05f)) < 1e-3f);
    // Walking through it: a drop stays where it is in the world while the viewer moves, so long as it stays in the box.
    const float moved[3] = {eye[0] + 1.0f, eye[1], eye[2]};
    float p0[3], p1[3];
    particleAt(11, 2.0f, eye, kSnowSpeed, 0, p0);
    particleAt(11, 2.0f, moved, kSnowSpeed, 0, p1);
    CHECK(std::fabs(p0[0] - p1[0]) < 1e-3f || std::fabs(std::fabs(p0[0] - p1[0]) - kPrecipBox) < 1e-3f);
}

static void testTreeLook() {
    const float green[3] = {0.07f, 0.15f, 0.04f};
    const uint32_t tree = 500;
    const TreeLook summer = treeLook(196, tree, green), winter = treeLook(20, tree, green), autumn = treeLook(288, tree, green);
    CHECK(!summer.bare && summer.crownScale == 1 && summer.color[0] == green[0] && summer.color[1] == green[1] && summer.color[2] == green[2]);
    CHECK(winter.bare && winter.color[0] == kBareWood[0]);
    CHECK(!autumn.bare && autumn.crownScale == 1 && (autumn.color[0] > green[0] * 3 || autumn.color[1] > 0.25f));
    // Autumn is a mix: across a hundred trees, yellows, oranges and reds all turn up.
    int yellow = 0, orange = 0, red = 0;
    for (uint32_t t = 0; t < 100; ++t) {
        float c[3];
        autumnColor(mixHash(7, t), c);
        if (c[1] > 0.35f) ++yellow;
        else if (c[1] > 0.12f && c[0] > 0.45f) ++orange;
        else if (c[1] < 0.1f) ++red;
    }
    CHECK(yellow > 20 && orange > 5 && red > 3);
    // Half-leafed in early November: smaller crowns.
    int smaller = 0;
    for (uint32_t t = 0; t < 1000; t += 7) {
        const TreeLook l = treeLook(305, t, green);
        if (!l.bare && l.crownScale < 0.95f) ++smaller;
    }
    CHECK(smaller > 10);
}

static void testNames() {
    CHECK(std::string(weatherName(WeatherChoice::Auto)) == "Auto" && std::string(weatherName(WeatherChoice::Fog)) == "Fog" && std::string(weatherName(WeatherChoice::Clear)) == "Clear");
    CHECK(std::string(seasonName(SeasonChoice::Winter)) == "Winter" && std::string(skyName(Sky::Overcast)) == "Overcast");
}

int main() {
    testCalendar();
    testFoliage();
    testClimate();
    testSnowCover();
    testGroundLook();
    testAtmosphere();
    testParticles();
    testTreeLook();
    testNames();
    if (failures) {
        std::fprintf(stderr, "test_weather: %d failure(s)\n", failures);
        return 1;
    }
    std::puts("test_weather: ok");
    return 0;
}

// The eras of a format v2 set (docs/ERAS.md): the same place as several lidar surveys saw it, one root manifest an era
// over one content store, and the changes from each era to the next. No GPU here.
//
// A game reads the era names, fetches an era's root manifest and gives it to StreamV2::switchEra (stream_v2.h); the change list
// says which buildings are new, gone, taller or lower, for a game to mark (app/change_highlight.h).
#pragma once

#include <cmath>
#include <cstdlib>
#include <sstream>
#include <string>
#include <vector>

#include "set_loading.h"

namespace streetkit::v2 {

constexpr const char* kErasHeader = "streetkit-eras 1";
constexpr const char* kChangesHeader = "streetkit-changes 1";

// What a footprint did between two eras.
struct Change {
    std::string kind;            // new, gone, taller or lower
    std::string osmId;
    std::string before, after;   // era names
    double roofBefore = -1, roofAfter = -1;   // metres above the ground; -1 where the footprint was bare
    std::vector<double> ring;    // east, north pairs, projected metres
};

inline bool failWith(std::string* error, const std::string& why) {
    if (error) *error = why;
    return false;
}

// The first line of a text file, without the carriage return a Windows checkout or writer may have left.
inline bool headerIs(std::istringstream& in, const char* header) {
    std::string line;
    if (!std::getline(in, line)) return false;
    if (!line.empty() && line.back() == '\r') line.pop_back();
    return line == header;
}

// The era names, oldest first, from the text of eras.txt.
inline bool parseEras(const std::string& text, std::vector<std::string>& names, std::string* error = nullptr) {
    std::istringstream in(text);
    std::string line;
    if (!headerIs(in, kErasHeader)) return failWith(error, "eras.txt: not an eras file");
    names.clear();
    while (std::getline(in, line)) {
        std::istringstream fields(line);
        std::string word, name;
        if (!(fields >> word >> name) || word != "era") continue;
        if (!isEraName(name)) return failWith(error, "eras.txt: bad era name " + name);
        names.push_back(name);
    }
    return !names.empty() || failWith(error, "eras.txt: no eras");
}

inline bool parseChanges(const std::string& text, std::vector<Change>& out, std::string* error = nullptr) {
    std::istringstream in(text);
    std::string line;
    if (!headerIs(in, kChangesHeader)) return failWith(error, "changes.txt: not a changes file");
    out.clear();
    while (std::getline(in, line)) {
        std::istringstream fields(line);
        std::string word, roofBefore, roofAfter;
        Change c;
        size_t points = 0;
        if (!(fields >> word >> c.kind >> c.osmId >> c.before >> c.after >> roofBefore >> roofAfter >> points) || word != "change" || points < 3 ||
            points > 100000)
            return failWith(error, "changes.txt: bad line: " + line);
        c.roofBefore = roofBefore == "-" ? -1 : std::atof(roofBefore.c_str());
        c.roofAfter = roofAfter == "-" ? -1 : std::atof(roofAfter.c_str());
        c.ring.resize(points * 2);
        for (double& v : c.ring)
            if (!(fields >> v)) return failWith(error, "changes.txt: short ring: " + line);
        out.push_back(std::move(c));
    }
    return true;
}

// The same, asked of a source: Pending until the file is in, like the other fetches of set_loading.h. A set without eras answers Failed.
inline Fetch fetchEras(TileSource& source, std::vector<std::string>& names, std::string* error = nullptr) {
    std::vector<char> bytes;
    const Fetch got = source.request(Blob::Eras, "", bytes, error);
    if (got != Fetch::Ready) return got;
    return parseEras(std::string(bytes.begin(), bytes.end()), names, error) ? Fetch::Ready : Fetch::Failed;
}

inline Fetch fetchChanges(TileSource& source, std::vector<Change>& out, std::string* error = nullptr) {
    std::vector<char> bytes;
    const Fetch got = source.request(Blob::Changes, "", bytes, error);
    if (got != Fetch::Ready) return got;
    return parseChanges(std::string(bytes.begin(), bytes.end()), out, error) ? Fetch::Ready : Fetch::Failed;
}

// One era's root manifest.
inline Fetch fetchEraRoot(TileSource& source, const std::string& era, RootManifest& out, std::string* error = nullptr) {
    std::vector<char> bytes;
    const Fetch got = source.request(Blob::Era, era, bytes, error);
    if (got != Fetch::Ready) return got;
    return parseRootManifest(std::string(bytes.begin(), bytes.end()), out, error) ? Fetch::Ready : Fetch::Failed;
}

}  // namespace streetkit::v2

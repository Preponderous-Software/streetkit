// Names in plain letters, for Strata's built-in font, which has ASCII only: "Hanakaʻōʻō" becomes "Hanaka'o'o". For areas
// with `"names": "unicode"`; a browser page can show the names as they are. Pure.
#pragma once

#include <cstdint>
#include <string>

namespace streetkit {

inline std::string plainText(const std::string& utf8) {
    struct Letter {
        uint32_t code;
        char plain;
    };
    static constexpr Letter kLetters[] = {
        {0x100, 'A'}, {0x101, 'a'}, {0x112, 'E'}, {0x113, 'e'}, {0x12A, 'I'}, {0x12B, 'i'}, {0x14C, 'O'}, {0x14D, 'o'},
        {0x16A, 'U'}, {0x16B, 'u'}, {0x2BB, '\''}, {0x2018, '\''}, {0x2019, '\''}, {0x2013, '-'}, {0x2014, '-'}};
    std::string out;
    for (size_t i = 0; i < utf8.size();) {
        const auto lead = static_cast<unsigned char>(utf8[i]);
        const size_t length = lead < 0x80 ? 1 : lead < 0xE0 ? 2 : lead < 0xF0 ? 3 : 4;
        if (length == 1) {
            out += utf8[i++];
            continue;
        }
        uint32_t code = lead & (0x7Fu >> length);
        for (size_t k = 1; k < length && i + k < utf8.size(); ++k) code = code << 6 | (static_cast<unsigned char>(utf8[i + k]) & 0x3Fu);
        char plain = '?';
        for (const Letter& l : kLetters) {
            if (l.code == code) plain = l.plain;
        }
        out += plain;
        i += length;
    }
    return out;
}

}  // namespace streetkit

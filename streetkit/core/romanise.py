"""Greek place and street names in Latin letters, close to ELOT 743, so a viewer with an ASCII font can show them.
Pure. Accents are dropped, capitals are kept as in the source, and text that is already Latin passes through."""

from __future__ import annotations

import unicodedata

LETTERS = dict(zip("αβγδεζηθικλμνξοπρσςτυφχψω",
                   ["a", "v", "g", "d", "e", "z", "i", "th", "i", "k", "l", "m", "n", "x", "o", "p", "r", "s", "s", "t",
                    "y", "f", "ch", "ps", "o"]))
PAIRS = {"ου": "ou", "ει": "ei", "οι": "oi", "υι": "yi", "αι": "ai", "γγ": "ng", "γξ": "nx", "γχ": "nch", "γκ": "gk",
         "μπ": "mp", "ντ": "nt"}
STARTS = {"μπ": "b", "γκ": "g"}                  # at the start of a word these sound as one consonant
VOICELESS = set("θκξπστφχψ")                     # αυ, ευ and ηυ end in "f" before these, in "v" before the rest
DIPHTHONGS = {"αυ": "a", "ευ": "e", "ηυ": "i"}


def _bare(char: str) -> tuple[str, bool]:
    """A letter without its accents, lower case, and whether it carried a diaeresis (which splits a pair)."""
    parts = unicodedata.normalize("NFD", char.lower())
    return parts[0], "̈" in parts


def romanise(text: str) -> str:
    letters = [_bare(c) for c in text]
    out, i = [], 0
    while i < len(text):
        letter, _ = letters[i]
        pair = ""
        if i + 1 < len(text) and not letters[i + 1][1]:
            pair = letter + letters[i + 1][0]
        word_start = i == 0 or not text[i - 1].isalpha()
        used = 2
        if pair in DIPHTHONGS:
            after = letters[i + 2][0] if i + 2 < len(text) else ""
            latin = DIPHTHONGS[pair] + ("f" if after in VOICELESS or not after.isalpha() else "v")
        elif word_start and pair in STARTS:
            latin = STARTS[pair]
        elif pair in PAIRS:
            latin = PAIRS[pair]
        elif letter in LETTERS:
            latin, used = LETTERS[letter], 1
        else:
            out.append(text[i])
            i += 1
            continue
        if text[i].isupper():
            all_caps = used == 2 and text[i + 1].isupper() or i + 1 < len(text) and text[i + 1].isupper()
            latin = latin.upper() if all_caps else latin[0].upper() + latin[1:]
        out.append(latin)
        i += used
    return "".join(out)


def plain_names(names: dict) -> dict:
    """Way id to name, romanised. A name that still holds something the font lacks is left out."""
    out = {key: romanise(name) for key, name in names.items()}
    return {key: name for key, name in out.items() if name.isascii() and name.isprintable() and not set(name) & set('|"\\')}

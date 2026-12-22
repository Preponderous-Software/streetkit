"""The text files an eras build writes beside the tiles (docs/ERAS.md).

    eras.txt     streetkit-eras 1, then `era <name> <folder or root manifest>` per era, oldest first
    changes.txt  streetkit-changes 1, then one line per changed footprint:
                 change <kind> <osm id> <from era> <to era> <roof before> <roof after> <points> <east north>*
                 A roof is metres above the ground, or - where the footprint was bare. East and north are projected metres.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..core.eras import Change

ERAS_FILE = "eras.txt"
CHANGES_FILE = "changes.txt"
ERAS_HEADER = "streetkit-eras 1"
CHANGES_HEADER = "streetkit-changes 1"


def write_eras(path: Path, entries: list) -> None:
    """`entries` are (era name, where its tiles are)."""
    Path(path).write_text("\n".join([ERAS_HEADER] + [f"era {name} {where}" for name, where in entries]) + "\n", newline="\n")


def read_eras(path: Path) -> list:
    lines = Path(path).read_text().splitlines()
    if not lines or lines[0] != ERAS_HEADER:
        raise ValueError(f"{path}: not an eras file")
    return [tuple(line.split()[1:]) for line in lines[1:] if line.startswith("era ")]


def _roof(top: float | None) -> str:
    return "-" if top is None else f"{top:.1f}"


def write_changes(path: Path, changes: list) -> None:
    lines = [CHANGES_HEADER]
    for c in changes:
        ring = " ".join(f"{e:.1f} {n:.1f}" for e, n in c.ring)
        lines.append(f"change {c.kind} {c.osm_id} {c.before} {c.after} {_roof(c.top_before)} {_roof(c.top_after)} {len(c.ring)} {ring}")
    Path(path).write_text("\n".join(lines) + "\n", newline="\n")


def read_changes(path: Path) -> list:
    lines = Path(path).read_text().splitlines()
    if not lines or lines[0] != CHANGES_HEADER:
        raise ValueError(f"{path}: not a changes file")
    out = []
    for line in lines[1:]:
        _, kind, osm_id, before, after, roof_a, roof_b, count, *numbers = line.split()
        ring = np.array(numbers, float).reshape(int(count), 2)
        roof = lambda s: None if s == "-" else float(s)
        out.append(Change(kind, osm_id, ring, before, after, roof(roof_a), roof(roof_b)))
    return out

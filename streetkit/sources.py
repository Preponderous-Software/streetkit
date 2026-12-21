"""What a project pins about its raw data: where each file came from and its SHA-256, in SOURCES.json.

A small area's raw files are committed; a city's are too large, so only their URLs and hashes are. The build is
offline either way."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def entry(path: Path, url: str | None = None) -> dict:
    out = {"url": url} if url is not None else {}
    return {**out, "sha256": sha256(path), "bytes": path.stat().st_size}


def record(raw: Path, path: Path, url: str | None = None) -> None:
    """Adds one file to raw/SOURCES.json."""
    sources = json.loads((raw / "SOURCES.json").read_text())
    sources[path.name] = entry(path, url)
    write(raw / "SOURCES.json", sources)


def write(path: Path, sources: dict) -> None:
    path.write_text(json.dumps(sources, indent=1) + "\n")


def mismatched(raw: Path, pinned: dict) -> list[str]:
    return [name for name, s in pinned.items() if not (raw / name).exists() or sha256(raw / name) != s["sha256"]]


def verify_city(raw: Path, sources: Path) -> list[str]:
    return mismatched(raw, json.loads(sources.read_text()))


def verify(raw: Path) -> list[str]:
    """Names of raw files that are missing or do not match SOURCES.json."""
    return mismatched(raw, json.loads((raw / "SOURCES.json").read_text()))


def write_street_names(raw: Path, rows) -> Path:
    """street-names.csv: (way id, name) rows, sorted by id."""
    path = raw / "street-names.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["way", "name"])
        writer.writerows(sorted(rows))
    return path

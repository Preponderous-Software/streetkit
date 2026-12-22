"""Reads the tables of a GTFS static feed (a zip of CSV files) with the standard library."""

from __future__ import annotations

import csv
import io
import zipfile
from collections import defaultdict
from pathlib import Path


def read_table(feed: zipfile.ZipFile, name: str) -> list[dict]:
    """Every row of `name` as a dict; an optional table the feed lacks is empty."""
    if name not in feed.namelist():
        return []
    with feed.open(name) as raw:
        text = io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")
        return [{k.strip(): (v or "").strip() for k, v in row.items() if k} for row in csv.DictReader(text)]


def parse_time(text: str) -> int | None:
    """Seconds since the service day began. GTFS allows 25:10:00 for a trip that runs past midnight."""
    if not text:
        return None
    h, m, s = text.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def parse_colour(text: str, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    text = text.lstrip("#")
    if len(text) != 6:
        return fallback
    return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)


class Feed:
    """The tables transit.py needs, grouped the way it needs them."""

    def __init__(self, path: Path):
        with zipfile.ZipFile(path) as zf:
            self.stops = {r["stop_id"]: (float(r["stop_lon"]), float(r["stop_lat"]))
                          for r in read_table(zf, "stops.txt") if r.get("stop_lat") and r.get("stop_lon")}
            self.stop_names = {r["stop_id"]: (r.get("stop_name") or "").strip() for r in read_table(zf, "stops.txt")}
            self.routes = {r["route_id"]: r for r in read_table(zf, "routes.txt")}
            self.trips = {r["trip_id"]: r for r in read_table(zf, "trips.txt")}
            self.calendar = {r["service_id"]: r for r in read_table(zf, "calendar.txt")}
            self.frequencies = read_table(zf, "frequencies.txt")
            self.exceptions = defaultdict(list)
            for r in read_table(zf, "calendar_dates.txt"):
                self.exceptions[r["service_id"]].append((int(r["date"]), int(r["exception_type"])))
            self.shapes = self._shapes(read_table(zf, "shapes.txt"))
            self.stop_times = self._stop_times(read_table(zf, "stop_times.txt"))

    @staticmethod
    def _shapes(rows: list[dict]) -> dict[str, list[tuple[float, float]]]:
        points = defaultdict(list)
        for r in rows:
            points[r["shape_id"]].append((int(r["shape_pt_sequence"]), float(r["shape_pt_lon"]), float(r["shape_pt_lat"])))
        return {sid: [(lon, lat) for _, lon, lat in sorted(pts)] for sid, pts in points.items()}

    @staticmethod
    def _stop_times(rows: list[dict]) -> dict[str, list[tuple[str, int | None, int | None]]]:
        times = defaultdict(list)
        for r in rows:
            times[r["trip_id"]].append((int(r["stop_sequence"]), r["stop_id"], parse_time(r["arrival_time"]),
                                        parse_time(r["departure_time"])))
        return {tid: [(stop, arr, dep) for _, stop, arr, dep in sorted(seq)] for tid, seq in times.items()}

"""Clips a feed to an area and turns it into what the transit file holds: shapes in projected metres, and trips as
stop times at distances along their shape."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..core.area import Area
from .gtfs import Feed, parse_colour, parse_time

KEEP_MARGIN = 200.0          # metres beyond the area within which a shape still counts as being in it
DEFAULT_COLOUR = (60, 90, 160)
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


@dataclass
class Service:
    mask: int                      # bit 0 is Monday
    start: int                     # yyyymmdd, inclusive
    end: int
    added: list[int] = field(default_factory=list)
    removed: list[int] = field(default_factory=list)


@dataclass
class Trip:
    route: int
    shape: int
    service: int
    stops: list[tuple[int, int, float]]   # arrive and depart in seconds, and metres along the shape
    names: list[int] = field(default_factory=list)   # for each stop, an index into TransitData.stop_names (empty: none known)


@dataclass
class TransitData:
    origin: tuple[float, float]            # UTM east, north that shape points are relative to
    routes: list[tuple[str, tuple[int, int, int]]] = field(default_factory=list)
    shapes: list[np.ndarray] = field(default_factory=list)   # (n, 2) metres east, north of the origin
    services: list[Service] = field(default_factory=list)
    trips: list[Trip] = field(default_factory=list)
    stop_names: list[str] = field(default_factory=list)


def cumulative(line: np.ndarray) -> np.ndarray:
    steps = np.hypot(*np.diff(line, axis=0).T) if len(line) > 1 else np.zeros(0)
    return np.concatenate([[0.0], np.cumsum(steps)])


def project_stops(line: np.ndarray, along: np.ndarray, stops: np.ndarray) -> np.ndarray:
    """Metres along `line` of each stop, never going backwards, so a route that loops back past a stop still reads in order."""
    a, b = line[:-1], line[1:]
    seg = b - a
    length2 = np.maximum((seg ** 2).sum(axis=1), 1e-9)
    out, floor = [], 0.0
    for p in stops:
        t = np.clip(((p - a) * seg).sum(axis=1) / length2, 0.0, 1.0)
        dist = np.hypot(*(a + seg * t[:, None] - p).T)
        dist[along[1:] < floor] = np.inf
        i = int(np.argmin(dist))
        floor = max(floor, along[i] + t[i] * np.sqrt(length2[i]))
        out.append(floor)
    return np.array(out)


def fill_times(stops: list[tuple[str, int | None, int | None]], dist: np.ndarray) -> list[tuple[int, int]] | None:
    """Arrive and depart for every stop. Stops a feed leaves blank are interpolated by distance between timed ones."""
    arrive = [a if a is not None else d for _, a, d in stops]
    depart = [d if d is not None else a for _, a, d in stops]
    known = [i for i, t in enumerate(arrive) if t is not None]
    if len(known) < 2:
        return None
    guess = np.interp(dist, dist[known], [arrive[i] for i in known])
    return [(arrive[i] if arrive[i] is not None else int(round(guess[i])),
             depart[i] if depart[i] is not None else int(round(guess[i]))) for i in range(len(stops))]


class Builder:
    def __init__(self, feed: Feed, area: Area):
        self.feed = feed
        self.projection = area.projection
        west, south, east, north = area.bounds()
        self.keep = (west - KEEP_MARGIN, south - KEEP_MARGIN, east + KEEP_MARGIN, north + KEEP_MARGIN)
        self.data = TransitData(origin=(west, south))
        self.route_index: dict[str, int] = {}
        self.service_index: dict[str, int] = {}
        self.shape_index: dict[object, int | None] = {}
        self.name_index: dict[str, int] = {}

    def to_local(self, lonlat: list[tuple[float, float]]) -> np.ndarray:
        e, n = self.projection.to_projected(*np.array(lonlat).T)
        return np.column_stack([np.asarray(e) - self.data.origin[0], np.asarray(n) - self.data.origin[1]])

    def touches_area(self, line: np.ndarray) -> bool:
        west, south, east, north = self.keep
        x, y = line[:, 0] + self.data.origin[0], line[:, 1] + self.data.origin[1]
        return bool(((x >= west) & (x <= east) & (y >= south) & (y <= north)).any())

    def route(self, route_id: str) -> int:
        if route_id not in self.route_index:
            r = self.feed.routes.get(route_id, {})
            name = r.get("route_short_name") or r.get("route_long_name") or route_id
            self.route_index[route_id] = len(self.data.routes)
            self.data.routes.append((name, parse_colour(r.get("route_color", ""), DEFAULT_COLOUR)))
        return self.route_index[route_id]

    def service(self, service_id: str) -> int:
        if service_id not in self.service_index:
            row = self.feed.calendar.get(service_id)
            mask = sum(1 << i for i, day in enumerate(WEEKDAYS) if row and row[day] == "1")
            extra = self.feed.exceptions.get(service_id, [])
            service = Service(mask, int(row["start_date"]) if row else 0, int(row["end_date"]) if row else 0,
                              [d for d, kind in extra if kind == 1], [d for d, kind in extra if kind == 2])
            self.service_index[service_id] = len(self.data.services)
            self.data.services.append(service)
        return self.service_index[service_id]

    def shape(self, trip: dict, stop_ids: list[str]) -> int | None:
        """The index of the trip's shape in the output, or None when it never comes near the area. A trip without a
        shape follows straight lines from stop to stop."""
        key = trip.get("shape_id") if trip.get("shape_id") in self.feed.shapes else ("stops", tuple(stop_ids))
        if key not in self.shape_index:
            lonlat = self.feed.shapes[key] if isinstance(key, str) else [self.feed.stops[s] for s in stop_ids]
            line = self.to_local(lonlat)
            if self.touches_area(line):
                self.shape_index[key] = len(self.data.shapes)
                self.data.shapes.append(line)
            else:
                self.shape_index[key] = None
        return self.shape_index[key]

    def stop_name(self, stop_id: str) -> int:
        """Index of the stop's name in the file's table of names, adding it the first time."""
        name = self.feed.stop_names.get(stop_id, "")
        if name not in self.name_index:
            self.name_index[name] = len(self.data.stop_names)
            self.data.stop_names.append(name)
        return self.name_index[name]

    def trip(self, trip_id: str) -> Trip | None:
        trip = self.feed.trips[trip_id]
        stops = [s for s in self.feed.stop_times.get(trip_id, []) if s[0] in self.feed.stops]
        if len(stops) < 2:
            return None
        shape = self.shape(trip, [s[0] for s in stops])
        if shape is None:
            return None
        line = self.data.shapes[shape]
        dist = project_stops(line, cumulative(line), self.to_local([self.feed.stops[s[0]] for s in stops]))
        times = fill_times(stops, dist)
        if times is None:
            return None
        return Trip(self.route(trip["route_id"]), shape, self.service(trip["service_id"]),
                    [(a, d, float(m)) for (a, d), m in zip(times, dist)], [self.stop_name(s[0]) for s in stops])

    def run(self) -> TransitData:
        frequent = {f["trip_id"] for f in self.feed.frequencies}
        for trip_id in self.feed.trips:
            if trip_id not in frequent and (t := self.trip(trip_id)):
                self.data.trips.append(t)
        for f in self.feed.frequencies:
            base = self.trip(f["trip_id"]) if f["trip_id"] in self.feed.trips else None
            if base:
                self.data.trips.extend(self.repeats(base, f))
        return self.data

    @staticmethod
    def repeats(base: Trip, row: dict) -> list[Trip]:
        """A frequencies.txt row is a trip run again every headway, from the row's start time until just before its end."""
        start, end, headway = parse_time(row["start_time"]), parse_time(row["end_time"]), int(row["headway_secs"])
        first = base.stops[0][0]
        return [Trip(base.route, base.shape, base.service, [(a + t - first, d + t - first, m) for a, d, m in base.stops], base.names)
                for t in range(start, end, headway)]


def build_transit(feed_path: Path, area: Area) -> TransitData:
    return Builder(Feed(feed_path), area).run()

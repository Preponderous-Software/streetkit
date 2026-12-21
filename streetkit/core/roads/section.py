"""A road's cross-section read from its tags: carriageway width, lanes each way, which sides have a pavement."""

from __future__ import annotations

from dataclasses import dataclass

from ..buildings import parse_length
from .classes import DEFAULT_LANE_WIDTH, IMPLIED_ONEWAY, LANE_WIDTHS, ROAD_WIDTHS, UNPAINTED

SIDEWALK_WIDTH = 1.8


@dataclass(frozen=True)
class Section:
    highway: str
    width: float            # the whole carriageway
    forward: int            # lanes with the direction of the way, on its right
    backward: int           # lanes against it, on its left
    centre_lane: bool       # a shared turn lane between the two directions
    painted: bool
    left_pavement: bool
    right_pavement: bool

    @property
    def lane_width(self) -> float:
        return self.width / max(1, self.forward + self.backward + self.centre_lane)

    @property
    def two_way(self) -> bool:
        return self.forward > 0 and self.backward > 0

    def toward_end(self) -> tuple[float, float]:
        """The sideways band (offset to the left) of the lanes whose traffic runs toward the way's last node."""
        return -self.width / 2, -self.width / 2 + self.forward * self.lane_width

    def approach(self, at_start: bool) -> tuple[float, float]:
        """The band of lanes that bring traffic to the way's first (or last) node, as offsets to the left of the
        direction pointing away from that node."""
        if at_start:
            return self.toward_start()
        low, high = self.toward_end()
        return -high, -low

    def toward_start(self) -> tuple[float, float]:
        return self.width / 2 - self.backward * self.lane_width, self.width / 2


def _count(tags: dict, key: str) -> int | None:
    try:
        return int(tags[key])
    except (KeyError, ValueError):
        return None


def oneway_direction(tags: dict) -> int:
    """+1 when traffic runs with the way, -1 against it, 0 when it runs both ways."""
    value = tags.get("oneway")
    if value in ("yes", "true", "1"):
        return 1
    if value == "-1":
        return -1
    if value in ("no", "false", "0"):
        return 0
    return 1 if tags.get("highway") in IMPLIED_ONEWAY else 0


def pavements(tags: dict) -> tuple[bool, bool]:
    """(left, right) of the way's direction, from `sidewalk` and its `:left`/`:right`/`:both` forms. `separate` is a
    footway drawn on its own, so no kerb is added for it."""
    def side(name: str) -> bool:
        value = tags.get(f"sidewalk:{name}") or tags.get("sidewalk:both") or tags.get("sidewalk")
        return value in ("yes", "both", name)
    return side("left"), side("right")


def read_section(tags: dict) -> Section:
    highway = tags.get("highway", "")
    lane_width = LANE_WIDTHS.get(highway, DEFAULT_LANE_WIDTH)
    direction = oneway_direction(tags)
    lanes, forward, backward = _count(tags, "lanes"), _count(tags, "lanes:forward"), _count(tags, "lanes:backward")
    mapped_width = parse_length(tags.get("width"))
    total = lanes or (round(mapped_width / lane_width) if mapped_width else None)   # for a one-way road
    default_width = ROAD_WIDTHS.get(highway, 4.0)

    centre_lane = False
    if direction:
        total = max(1, total or round(default_width / lane_width))
        forward, backward = (total, 0) if direction > 0 else (0, total)
    else:
        if forward is not None or backward is not None:
            total = total or (forward or 0) + (backward or 0)
            forward = forward if forward is not None else total - backward
            backward = backward if backward is not None else total - forward
        else:
            total = lanes or max(2, 2 * round((mapped_width or 0) / (2 * lane_width)))
            forward = backward = total // 2
        centre_lane = total - forward - backward > 0
    width = mapped_width or (lanes * lane_width if lanes else default_width)
    painted = highway not in UNPAINTED and (highway in LANE_WIDTHS or lanes is not None)
    left, right = pavements(tags)
    return Section(highway, width, forward, backward, centre_lane, painted, left, right)


def turn_lanes(tags: dict) -> tuple[list, list]:
    """Per-lane turn values, left to right in each direction of travel: (with the way, against it)."""
    def read(*keys) -> list:
        value = next((tags[k] for k in keys if k in tags), "")
        return value.split("|") if value else []
    direction = oneway_direction(tags)
    if direction > 0:
        return read("turn:lanes", "turn:lanes:forward"), []
    if direction < 0:
        return [], read("turn:lanes", "turn:lanes:backward")
    return read("turn:lanes:forward"), read("turn:lanes:backward")

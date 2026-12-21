"""python -m streetkit.transit FEED.zip AREA.json OUT.transit"""

import argparse
from pathlib import Path

from ..adapters.utm_projection import UtmProjection
from ..core.area import Area
from .build import build_transit
from .writer import write_transit


def main() -> None:
    ap = argparse.ArgumentParser(prog="streetkit.transit", description="Clip a GTFS feed to an area and write a transit file.")
    ap.add_argument("feed", type=Path)
    ap.add_argument("area", type=Path)
    ap.add_argument("out", type=Path)
    args = ap.parse_args()
    data = build_transit(args.feed, Area.load(args.area, UtmProjection))
    write_transit(data, args.out)
    print(f"{len(data.routes)} routes, {len(data.shapes)} shapes, {len(data.trips)} trips -> {args.out}")


if __name__ == "__main__":
    main()

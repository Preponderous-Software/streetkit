"""Builds a small eras set for the tests and the C++ tests: the fixture's map twice, as two surveys saw it. A house
stands in both; a second building is bare ground in 2013 and a tall block in 2020. `python tests/make_eras_fixture.py OUT`
writes OUT/eras/<name>/, eras.txt and changes.txt, which `python -m streetkit.tiles_v2 OUT OUT_V2` turns into one v2 store."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from make_fixture import FixtureArea, SlopingDem   # noqa: E402

from streetkit.adapters.era_files import CHANGES_FILE, ERAS_FILE, write_changes, write_eras   # noqa: E402
from streetkit.adapters.streetkit_tiles import StreetkitTiles   # noqa: E402
from streetkit.build import build_all   # noqa: E402
from streetkit.core.eras import Era, as_built_then, changes_between, survey_standings   # noqa: E402
from streetkit.core.lidar import Chunk, Lidar   # noqa: E402
from streetkit.core.osm_model import Feature, OsmData   # noqa: E402

HOUSE = np.array([(950.0, 1950.0), (960.0, 1950.0), (960.0, 1956.0), (950.0, 1956.0)])
BLOCK = np.array([(1010.0, 2020.0), (1030.0, 2020.0), (1030.0, 2040.0), (1010.0, 2040.0)])
ERAS = (Era("2013", "survey-2013"), Era("2020", "survey-2020"))


def osm() -> OsmData:
    out = OsmData()
    out.areas.append(Feature("w1", {"building": "house"}, rings=[HOUSE]))
    out.areas.append(Feature("w4", {"building": "yes"}, rings=[BLOCK]))
    out.lines.append(Feature("w2", {"highway": "residential"}, line=np.array([(910.0, 2010.0), (1090.0, 2010.0)])))
    return out


def lidar(block_height: float) -> Lidar:
    """A one-metre grid over the fixture: the house a flat 4 m roof, the block `block_height` (0 where bare)."""
    west, north, size = 900.0, 2100.0, 200
    height = np.zeros((size, size), np.float32)
    for ring, roof in ((HOUSE, 4.0), (BLOCK, block_height)):
        height[int(north - ring[:, 1].max()):int(north - ring[:, 1].min()), int(ring[:, 0].min() - west):int(ring[:, 0].max() - west)] = roof
    chunk = Chunk(height, np.zeros_like(height), 1.0, west, north)
    return Lidar(chunk)


def main(out: Path) -> None:
    map_ = osm()
    grids = [(ERAS[0].name, lidar(0.0)), (ERAS[1].name, lidar(15.0))]
    standings = [(name, survey_standings(map_, grid)) for name, grid in grids]
    for (name, grid), (_, then) in zip(grids, standings):
        area = FixtureArea("fixture", 40.6, -105.0, 100.0, 2, 10.0)
        build_all(area, as_built_then(map_, then), SlopingDem(), StreetkitTiles(out / "eras" / name), lidar=grid)
    write_eras(out / ERAS_FILE, [(name, f"eras/{name}") for name, _ in standings])
    write_changes(out / CHANGES_FILE, changes_between(map_, *standings))


if __name__ == "__main__":
    main(Path(sys.argv[1]))

"""Compares streetkit's current roofs with plane roofs reconstructed from the lidar points, building by building.

    uv run --python 3.12 --extra city --group lidar python tools/roof_bench.py \
        --area ../old-town-walk/area.json --ndsm ../old-town-walk/data/raw/lidar-ndsm.tif --osm ../old-town-walk/data/raw/osm-sample.osm \
        --cache build/lidar-cache [--render build/roofs] [--half 150] [--lon L --lat L]

The point tiles of the patch (default 300 m square around Old Town Square, Fort Collins; --lon/--lat move it) are downloaded once from
the USGS open bucket. For every building the survey saw, roof heights are compared with the raw points inside the
footprint: RMSE of the vertical distance, the share of points within 0.3 m, and the number of roof faces.
`--render` writes a top-down picture of each building's height errors (needs matplotlib).
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from streetkit.adapters.ndsm_tiff import read_lidar
from streetkit.adapters.osm_xml_file import parse as parse_osm
from streetkit.adapters.urllib_http import UrllibHttp
from streetkit.adapters.usgs_lidar import UsgsLidar, _web_box
from streetkit.adapters.utm_projection import UtmProjection
from streetkit.core import buildings as B
from streetkit.core.area import Area
from streetkit.core.lidar import Lidar, edge_distance
from streetkit.core.mesh import clean_ring, points_in_ring, signed_area
from streetkit.core.osm_model import Feature
from streetkit.core.reconstruct import Score, reconstruct_roof
from streetkit.ports.projection import Projection

BUCKETS = "https://s3-us-west-2.amazonaws.com/usgs-lidar-public/"
OLD_TOWN_SQUARE = (-105.0761, 40.5877)
NOISE = (7, 18)
GROUND = 2
MIN_ROOF_HEIGHT = 1.8              # metres above the ground below which points are not roof


def load_points(cache: Path, projection: Projection, centre_lonlat: tuple, half: float) -> tuple[np.ndarray, np.ndarray]:
    """(x, y, z, is ground) of the patch's last-return points that are not noise, in the area's projection, and the
    projected centre. The only network use of the benchmark."""
    import laspy
    from pyproj import Transformer

    centre = np.array(projection.to_projected(*centre_lonlat))
    kept = cache / f"patch-{centre_lonlat[0]:.4f}-{centre_lonlat[1]:.4f}-{int(half)}.npy"
    if kept.exists():
        return np.load(kept), centre
    usgs = UsgsLidar(UrllibHttp())
    survey = usgs.find_survey(*centre_lonlat)
    bucket = f"{BUCKETS}{survey}/"
    box = _web_box((*(centre - half - 20), *(centre + half + 20)), projection.epsg)
    files = usgs._download(bucket, usgs._nodes(bucket, [box]), cache / survey)
    to_utm = Transformer.from_crs(3857, projection.epsg, always_xy=True)
    out = []
    for path in files:
        las = laspy.read(path)
        x, y = to_utm.transform(np.asarray(las.x), np.asarray(las.y))
        cls = np.asarray(las.classification)
        last = np.asarray(las.return_number) == np.asarray(las.number_of_returns)
        keep = last & ~np.isin(cls, NOISE) & (np.abs(x - centre[0]) < half + 20) & (np.abs(y - centre[1]) < half + 20)
        out.append(np.column_stack([x[keep], y[keep], np.asarray(las.z)[keep], cls[keep] == GROUND]))
    points = np.concatenate(out)
    np.save(kept, points)
    return points, centre


@dataclass
class Current:
    """What streetkit's own roof says about heights above the ground, for one planned building."""
    plan: B.Plan

    @property
    def faces(self) -> int:
        p = self.plan
        if p.style == "flat":
            return 1 + len(p.steps)
        if p.style == "skeleton":
            return len(p.ring) + 1
        return len(p.rects) * (2 if p.style == "gable" else 4) + 1 + len(p.steps)

    def height_at(self, east: np.ndarray, north: np.ndarray) -> np.ndarray:
        p = self.plan
        if p.style in ("gable", "hip") and p.rects:
            rise = B.roof_shape(p.rects, p.angle, np.zeros(2), p.pitch, p.style, east, north)
            h = p.eave + np.nan_to_num(rise, nan=0.0)
        elif p.style == "skeleton":
            h = p.eave + p.pitch * np.minimum(edge_distance(east, north, p.ring), self.skeleton_depth())
        else:
            h = np.full(east.shape, p.eave)
        for corners, top in p.steps:
            h = np.where(points_in_ring(east, north, clean_ring(corners)), np.maximum(h, top), h)
        return h

    def skeleton_depth(self) -> float:
        return next((d for d in (3.0, 2.4, 1.8, 1.2, 0.8) if B.inset_ring(self.plan.ring, d) is not None), 0.0)


@dataclass
class Case:
    name: str
    area: float
    points: int
    current: Current
    current_score: Score
    planes: Score | None
    faces: int
    guarded: bool           # the reconstruction beat the current roof by enough to be used


def ground_offset(x, y, z, ndsm: Lidar) -> float:
    """Metres to subtract from z so heights match the committed grid's: the median of each metre cell's top point
    minus the grid's height there."""
    cell = (np.floor(x).astype(np.int64) * 100003 + np.floor(y).astype(np.int64))
    order = np.lexsort((-z, cell))
    top = order[np.r_[True, np.diff(cell[order]) != 0]]
    return float(np.median(z[top] - ndsm.at(x[top], y[top])))


def building_cases(points: np.ndarray, centre: np.ndarray, ndsm: Lidar, features, half: float):
    surface = points[points[:, 3] == 0]
    for f in features:
        for ring_utm in f.rings:
            if np.abs(ring_utm.mean(axis=0) - centre).max() > half:
                continue
            case = bench_one(f, ring_utm, surface, centre, ndsm)
            if case is not None:
                yield case


def bench_one(f: Feature, ring_utm: np.ndarray, surface: np.ndarray, centre: np.ndarray, ndsm: Lidar):
    ring = clean_ring(ring_utm)
    plan = B.plan_building(ring, [], f.tags, f.osm_id, ndsm, lambda e, n: np.zeros_like(e), centre, 0.0)
    if plan.source != "lidar":
        return None
    near = (np.abs(surface[:, 0] - ring[:, 0].mean()) < 60) & (np.abs(surface[:, 1] - ring[:, 1].mean()) < 60)
    x, y, z = surface[near, 0], surface[near, 1], surface[near, 2]
    inside = points_in_ring(x, y, ring)
    if inside.sum() < 40:
        return None
    h = z - ground_offset(x[inside], y[inside], z[inside], ndsm)
    e, n = x - centre[0], y - centre[1]
    roof = (h >= MIN_ROOF_HEIGHT) & (ndsm.sample(x, y)[1] < B.LEAFY)   # not under a tree, as in the current build
    on = inside & roof
    current = Current(plan)
    local = ring - centre
    score = Score.of(current.height_at(e[on], n[on]), h[on])
    model = reconstruct_roof(local, e[roof], n[roof], h[roof])
    guarded = reconstruct_roof(local, e[roof], n[roof], h[roof], baseline=current.height_at)
    planes, faces = None, 0
    if model is not None:
        shown = model.height_at(e[on], n[on])
        covered = ~np.isnan(shown)
        planes, faces = Score.of(shown[covered], h[on][covered]), model.face_count
    case = Case(f.osm_id, abs(signed_area(ring)), int(on.sum()), current, score, planes, faces, guarded is not None)
    case.model, case.data = model, (e[on], n[on], h[on], local)
    return case


def is_complex(case: Case) -> bool:
    """Roofs with steps, several parts or dormers: three or more planes, or a step in the current model."""
    return case.faces >= 3 or bool(case.current.plan.steps)


def pooled(cases: list[Case], pick) -> tuple[float, float, float, int]:
    """Point-weighted RMSE, capped RMSE and share within 0.3 m over cases, and the number of points."""
    scores = [pick(c) for c in cases]
    n = sum(s.points for s in scores)
    rmse = math.sqrt(sum(s.rmse ** 2 * s.points for s in scores) / n)
    capped = math.sqrt(sum(s.capped ** 2 * s.points for s in scores) / n)
    return rmse, capped, sum(s.close * s.points for s in scores) / n, n


def final_choice(case: Case) -> Score:
    """The score of whichever roof the guarded build keeps."""
    return case.planes if case.guarded and case.planes else case.current_score


def report(cases: list[Case]) -> None:
    print("rmse is capped at 1.5 m per point; in.3 is the share of points within 0.3 m\n")
    print(f"{'id':>12} {'m2':>6} {'pts':>5} | {'now':>5} {'rmse':>5} {'in.3':>5} {'faces':>5} | "
          f"{'planes':>6} {'rmse':>5} {'in.3':>5} {'faces':>5} | use")
    for c in sorted(cases, key=lambda c: -c.current_score.capped):
        p = c.planes
        new = f"{'':>6} {'-':>5} {'-':>5} {'-':>5}" if p is None else f"{'':>6} {p.capped:5.2f} {p.close:5.2f} {c.faces:5d}"
        print(f"{c.name:>12} {c.area:6.0f} {c.points:5d} | {c.current.plan.style:>5} {c.current_score.capped:5.2f} "
              f"{c.current_score.close:5.2f} {c.current.faces:5d} | {new} | {'planes' if c.guarded else 'now'}")
    groups = {"all": cases, "complex": [c for c in cases if is_complex(c)], "simple": [c for c in cases if not is_complex(c)],
              "gable/hip": [c for c in cases if c.current.plan.style in ("gable", "hip")]}
    print(f"\n{'group':>8} {'bldgs':>5} {'pts':>7} | {'now rmse':>8} {'plain':>5} {'in.3':>5} | {'planes rmse':>11} {'plain':>5} "
          f"{'in.3':>5} | {'guarded rmse':>12} {'plain':>5} {'in.3':>5} | faces now/planes")
    for name, group in groups.items():
        both = [c for c in group if c.planes is not None]
        if not both:
            continue
        a, b, g = (pooled(both, pick) for pick in (lambda c: c.current_score, lambda c: c.planes, final_choice))
        print(f"{name:>8} {len(both):5d} {a[3]:7d} | {a[1]:8.3f} {a[0]:5.2f} {a[2]:5.2f} | {b[1]:11.3f} {b[0]:5.2f} "
              f"{b[2]:5.2f} | {g[1]:12.3f} {g[0]:5.2f} {g[2]:5.2f} | {np.mean([c.current.faces for c in both]):.1f}/{np.mean([c.faces for c in both]):.1f}")
    print(f"\nreconstruction declined for {sum(c.planes is None for c in cases)} of {len(cases)} buildings")


def render(cases: list[Case], folder: Path, only: list[str], count: int = 6) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    folder.mkdir(parents=True, exist_ok=True)
    gain = lambda c: c.current_score.capped - (c.planes.capped if c.planes else c.current_score.capped)
    picks = [c for c in cases if c.name in only] or sorted([c for c in cases if c.planes], key=gain, reverse=True)[:count]
    for c in picks:
        e, n, h, ring = c.data
        fig, axes = plt.subplots(1, 3, figsize=(15, 5))
        for ax, (title, shown) in zip(axes, [("lidar height", None), ("current roof error", c.current.height_at(e, n) - h),
                                             ("plane roof error", c.model.height_at(e, n) - h)]):
            art = ax.scatter(e, n, c=h if shown is None else shown, s=4, cmap="viridis" if shown is None else "coolwarm",
                             vmin=None if shown is None else -2, vmax=None if shown is None else 2)
            ax.plot(*np.append(ring, ring[:1], axis=0).T, "k-", lw=1)
            if shown is not None and c.model is not None and title.startswith("plane"):
                for step in c.model.steps:
                    ax.plot(*step.points.T, "k--", lw=0.8)
            ax.set_aspect("equal")
            ax.set_title(title)
            fig.colorbar(art, ax=ax, shrink=0.7)
        fig.suptitle(f"{c.name}: rmse {c.current_score.capped:.2f} -> {c.planes.capped:.2f} m (capped), faces {c.current.faces} -> {c.faces}")
        fig.savefig(folder / f"{c.name}.png", dpi=80, bbox_inches="tight")
        plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--area", type=Path, required=True, help="the area.json whose projection is used")
    ap.add_argument("--ndsm", type=Path, required=True)
    ap.add_argument("--osm", type=Path, required=True)
    ap.add_argument("--cache", type=Path, required=True)
    ap.add_argument("--lon", type=float, default=OLD_TOWN_SQUARE[0], help="centre of the patch")
    ap.add_argument("--lat", type=float, default=OLD_TOWN_SQUARE[1])
    ap.add_argument("--half", type=float, default=150.0, help="half the patch's side, metres")
    ap.add_argument("--render", type=Path, help="folder for pictures of the buildings the planes help most")
    ap.add_argument("--only", default="", help="comma-separated OSM ids to render instead")
    args = ap.parse_args()
    area = Area.load(args.area, UtmProjection)
    points, centre = load_points(args.cache, area.projection, (args.lon, args.lat), args.half)
    features = [f for f in parse_osm([args.osm], area.projection).areas if "building" in f.tags and f.rings]
    cases = list(building_cases(points, centre, read_lidar(args.ndsm), features, args.half))
    report(cases)
    if args.render:
        render(cases, args.render, args.only.split(","))


if __name__ == "__main__":
    main()

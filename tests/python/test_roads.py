import numpy as np
import pytest

from streetkit.core.area import Area
from streetkit.core.osm_model import Feature, OsmData
from streetkit.core.roads import draw_roads, marking_style
from streetkit.core.roads.classes import ASPHALT, ASPHALT_LIFT, CROSSING_LIFT, PAINT_LIFT, PAINT_WHITE, PAINT_YELLOW
from streetkit.core.roads.section import pavements, read_section, turn_lanes
from streetkit.core.tiles import build_tiles

US, EU = marking_style("us", 0, 0), marking_style("eu", 0, 0)


def flat(east, north):
    return np.zeros_like(np.asarray(east, dtype=np.float64))


def way(osm_id, tags, *points):
    return Feature(osm_id, tags, line=np.array(points, dtype=np.float64))


def drawn(*ways, points=(), ground=flat, style=US):
    osm = OsmData(lines=list(ways), points=list(points))
    return draw_roads(osm, ground, style)


def area_of(faces, rgb, lift=None):
    """Total flat area of the faces of one colour, optionally at one height above the ground."""
    total = 0.0
    for f in faces:
        if f.rgb != rgb or (lift is not None and not np.allclose(f.points[:, 2], lift)):
            continue
        p = f.points[:, :2]
        total += abs(0.5 * float(np.dot(p[:, 0], np.roll(p[:, 1], -1)) - np.dot(np.roll(p[:, 0], -1), p[:, 1])))
    return total


def test_width_comes_from_the_width_tag_then_the_lanes_then_the_class():
    assert read_section({"highway": "residential", "width": "9"}).width == 9
    assert read_section({"highway": "primary", "lanes": "4"}).width == pytest.approx(14.0)
    assert read_section({"highway": "residential"}).width == 7.5


def test_two_way_roads_split_their_lanes_and_odd_counts_get_a_turn_lane():
    plain = read_section({"highway": "secondary", "lanes": "4"})
    assert (plain.forward, plain.backward, plain.centre_lane) == (2, 2, False)
    turn = read_section({"highway": "secondary", "lanes": "3"})
    assert (turn.forward, turn.backward, turn.centre_lane) == (1, 1, True)
    uneven = read_section({"highway": "primary", "lanes": "3", "lanes:forward": "2"})
    assert (uneven.forward, uneven.backward) == (2, 1)


def test_one_way_roads_carry_every_lane_with_the_way_or_against_it():
    assert read_section({"highway": "tertiary", "oneway": "yes", "lanes": "2"}).forward == 2
    reversed_way = read_section({"highway": "tertiary", "oneway": "-1", "lanes": "2"})
    assert (reversed_way.forward, reversed_way.backward) == (0, 2)
    assert read_section({"highway": "motorway"}).forward == 3


def test_pavements_follow_the_sidewalk_tags():
    assert pavements({"sidewalk": "both"}) == (True, True)
    assert pavements({"sidewalk": "left"}) == (True, False)
    assert pavements({"sidewalk:right": "yes"}) == (False, True)
    assert pavements({"sidewalk": "separate"}) == (False, False)
    assert pavements({}) == (False, False)


def test_turn_lanes_are_read_per_direction():
    assert turn_lanes({"oneway": "yes", "turn:lanes": "left|through"}) == (["left", "through"], [])
    assert turn_lanes({"turn:lanes:backward": "through|right"}) == ([], ["through", "right"])


def test_marking_style_follows_the_country_unless_named():
    assert marking_style("", 40.5, -105.0).name == "us" and marking_style("", 52.4, 4.9).name == "eu"
    assert marking_style("eu", 40.5, -105.0).name == "eu"


def test_us_roads_get_double_yellow_and_eu_roads_dashed_white_centre_lines():
    road = way("w1", {"highway": "secondary", "lanes": "2"}, (0, 0), (60, 0))
    assert area_of(drawn(road), PAINT_YELLOW) == pytest.approx(2 * 0.12 * 60, rel=0.01)
    eu = drawn(road, style=EU)
    assert area_of(eu, PAINT_YELLOW) == 0 and area_of(eu, PAINT_WHITE, PAINT_LIFT) > 0


def test_lane_lines_lie_just_above_the_asphalt():
    faces = drawn(way("w1", {"highway": "primary", "lanes": "4"}, (0, 0), (60, 0)))
    heights = {round(float(f.points[0, 2]), 3) for f in faces}
    assert heights == {ASPHALT_LIFT, PAINT_LIFT}


def test_a_quiet_street_is_not_painted():
    faces = drawn(way("w1", {"highway": "residential"}, (0, 0), (60, 0)))
    assert {f.rgb for f in faces} == {ASPHALT}


def test_a_marked_crossing_is_zebra_bars_across_the_whole_carriageway():
    road = way("w1", {"highway": "residential", "width": "8"}, (-30, 0), (30, 0))
    crossing = Feature("n1", {"highway": "crossing", "crossing": "zebra"}, point=(0.0, 0.0))
    bars = [f for f in drawn(road, points=[crossing]) if np.allclose(f.points[:, 2], CROSSING_LIFT)]
    assert len(bars) == 7
    north = np.concatenate([f.points[:, 1] for f in bars])
    assert north.min() > -4 and north.max() < 4 and north.max() - north.min() > 6
    assert all(np.ptp(f.points[:, 0]) == pytest.approx(3.0) for f in bars)


def test_unmarked_crossings_are_left_unpainted():
    road = way("w1", {"highway": "residential"}, (-30, 0), (30, 0))
    for tags in ({"highway": "crossing", "crossing": "unmarked"}, {"highway": "crossing", "crossing:markings": "no"}):
        assert not [f for f in drawn(road, points=[Feature("n1", tags, point=(0.0, 0.0))]) if np.allclose(f.points[:, 2], CROSSING_LIFT)]


def test_a_crossing_way_and_the_node_on_it_make_one_crossing():
    road = way("w1", {"highway": "residential"}, (-30, 0), (30, 0))
    path = way("w2", {"highway": "footway", "footway": "crossing"}, (0.5, -5), (0.5, 5))
    node = Feature("n1", {"highway": "crossing"}, point=(0.5, 0.0))
    with_both = [f for f in drawn(road, path, points=[node]) if np.allclose(f.points[:, 2], CROSSING_LIFT)]
    alone = [f for f in drawn(road, path) if np.allclose(f.points[:, 2], CROSSING_LIFT)]
    assert len(with_both) == len(alone) > 0


def test_a_stop_line_is_set_across_the_approaching_lanes_at_a_signal():
    ways = [way("w1", {"highway": "secondary", "lanes": "2"}, (-60, 0), (0, 0)), way("w2", {"highway": "secondary", "lanes": "2"}, (0, 0), (60, 0)),
            way("w3", {"highway": "secondary", "lanes": "2"}, (0, 0), (0, 60))]
    lights = Feature("n1", {"highway": "traffic_signals"}, point=(0.0, 0.0))
    stops = [f for f in drawn(*ways, points=[lights]) if f.rgb == PAINT_WHITE and np.ptp(f.points[:, 0]) < 0.6 and np.ptp(f.points[:, 1]) > 3]
    assert len(stops) == 2     # the two arms along the east-west road; the northern one has its own, across x


def test_a_junction_is_filled_once_with_nothing_overlapping():
    arm = 80.0
    ways = [way(f"w{i}", {"highway": "residential", "width": "8"}, (0, 0), (arm * np.cos(a), arm * np.sin(a)))
            for i, a in enumerate(np.radians([0, 90, 180, 270]))]
    plus = drawn(*ways)
    fillets = 4 * 0.5 * 1.5 * 1.5     # each concave corner is rounded off with a chord, which adds a small triangle
    assert area_of(plus, ASPHALT) == pytest.approx(2 * 2 * arm * 8 - 64 + fillets, abs=0.01)


def test_a_t_junction_covers_the_through_road_without_doubling_it():
    through = [way("w1", {"highway": "residential", "width": "8"}, (-60, 0), (0, 0)), way("w2", {"highway": "residential", "width": "8"}, (0, 0), (60, 0))]
    side = way("w3", {"highway": "residential", "width": "6"}, (0, 0), (0, 60))
    area = area_of(drawn(*through, side), ASPHALT)
    sharp = 120 * 8 + 60 * 6 - 6 * 4
    assert area == pytest.approx(sharp + 2 * 0.5 * 1.5 * 2.5, abs=0.01)


def test_pavements_come_with_kerbs_that_rise_to_their_top():
    faces = drawn(way("w1", {"highway": "residential", "sidewalk": "both"}, (0, 0), (40, 0)))
    paths = [f for f in faces if f.kind == "paths"]
    tops = {round(float(f.points[:, 2].max()), 3) for f in paths}
    assert tops == {0.27}
    kerbs = [f for f in paths if f.facing[2] == 0.0]
    assert kerbs and all(np.ptp(f.points[:, 2]) == pytest.approx(0.15) for f in kerbs)
    assert {round(float(f.points[0, 1]), 2) for f in kerbs} == {-3.75, 3.75}


def test_tunnels_are_not_drawn_and_bridges_are_lifted_over_the_ground():
    valley = lambda east, north: -6.0 * np.exp(-((np.asarray(east, np.float64) - 50) / 15) ** 2)
    bridge = way("w1", {"highway": "residential", "bridge": "yes", "layer": "1"}, (0, 0), (100, 0))
    tunnel = way("w2", {"highway": "residential", "tunnel": "yes"}, (0, 40), (100, 40))
    faces = drawn(bridge, tunnel, ground=valley)
    assert all(f.points[:, 1].max() < 20 for f in faces)
    deck = [f for f in faces if f.rgb == ASPHALT]
    for f in deck:
        assert (f.points[:, 2] >= valley(f.points[:, 0], f.points[:, 1]) + ASPHALT_LIFT - 1e-9).all()
    middle = [f for f in deck if 40 < f.points[:, 0].mean() < 60]
    assert all((f.points[:, 2] > valley(f.points[:, 0], f.points[:, 1]) + 0.3).all() for f in middle)
    assert min(f.points[:, 2].min() for f in deck) == pytest.approx(ASPHALT_LIFT, abs=0.01)
    assert any(f.facing[2] < 0 for f in faces)                  # the underside
    piers = [f for f in faces if f.facing[2] == 0 and np.ptp(f.points[:, 2]) > 4]
    assert piers


def test_a_second_layer_bridge_rises_over_the_first():
    low = drawn(way("w1", {"highway": "residential", "bridge": "yes", "layer": "1"}, (0, 0), (100, 0)))
    high = drawn(way("w1", {"highway": "residential", "bridge": "yes", "layer": "2"}, (0, 0), (100, 0)))
    assert max(f.points[:, 2].max() for f in high) > max(f.points[:, 2].max() for f in low) + 4


class SlopeDem:
    def height(self, east, north):
        return 1500.0 + np.asarray(east, np.float64) * 0.0


def test_the_default_build_draws_ribbons_and_the_detailed_one_draws_roads_in_detail(monkeypatch):
    monkeypatch.setattr(Area, "centre_utm", lambda self: (1000.0, 2000.0))
    osm = OsmData(lines=[way("w1", {"highway": "residential", "lanes": "2", "sidewalk": "both"}, (910, 2010), (1090, 2010))])
    plain = Area("t", 40.0, -105.0, 100.0, 2, 10.0)
    detailed = Area("t", 40.0, -105.0, 100.0, 2, 10.0, roads="detailed")
    count = lambda area: sum(len(t.meshes["roads"].indices) + len(t.meshes["paths"].indices) for t in build_tiles(area, osm, SlopeDem())[0].values())
    assert 0 < count(plain) < count(detailed)


def test_area_json_switches_detailed_roads_on(tmp_path):
    path = tmp_path / "area.json"
    path.write_text('{"name": "a", "centre_lat": 1, "centre_lon": 2, "tile_size_m": 100, "tiles_across": 2, "cell_m": 10, "roads": "detailed", "marking_style": "eu"}')
    area = Area.load(path)
    assert (area.roads, area.marking_style) == ("detailed", "eu")
    path.write_text('{"name": "a", "centre_lat": 1, "centre_lon": 2, "tile_size_m": 100, "tiles_across": 2, "cell_m": 10}')
    assert Area.load(path).roads == ""

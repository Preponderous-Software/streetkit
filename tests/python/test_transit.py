import zipfile

import numpy as np
import pytest

from streetkit.geo import Area, lonlat_to_utm, utm_to_lonlat
from streetkit.transit import build_transit, read_summary, write_transit
from streetkit.transit.build import cumulative, project_stops

AREA = Area("test", 40.5877, -105.0761, 500.0, 2, 2.0)
LON, LAT = AREA.centre_lon, AREA.centre_lat


def east_of(metres: float) -> float:
    """Longitude `metres` east of the area's centre."""
    e, n = lonlat_to_utm(LON, LAT)
    return float(utm_to_lonlat(e + metres, n)[0])


def feed(tmp_path, trips, stop_times, shapes="", frequencies=""):
    stops = "stop_id,stop_name,stop_lat,stop_lon\n" + "".join(f"s{i},Stop {i},{LAT},{east_of(i * 100.0)}\n" for i in range(3))
    files = {
        "stops.txt": stops,
        "routes.txt": "route_id,route_short_name,route_color\nr1,10,FF8000\n",
        "trips.txt": "trip_id,route_id,service_id,shape_id\n" + trips,
        "stop_times.txt": "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n" + stop_times,
        "calendar.txt": "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
                        "wk,1,1,1,1,1,0,0,20261201,20261231\n",
        "calendar_dates.txt": "service_id,date,exception_type\nwk,20261225,2\n",
    }
    if shapes:
        files["shapes.txt"] = "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\n" + shapes
    if frequencies:
        files["frequencies.txt"] = "trip_id,start_time,end_time,headway_secs\n" + frequencies
    path = tmp_path / "feed.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return path


def test_stops_project_onto_the_shape_in_order():
    line = np.array([[0.0, 0.0], [100.0, 0.0], [100.0, 100.0]])
    along = project_stops(line, cumulative(line), np.array([[0.0, 5.0], [100.0, 50.0], [95.0, 100.0]]))
    assert along == pytest.approx([0.0, 150.0, 200.0])


def test_trip_times_past_midnight_and_a_straight_line_without_a_shape(tmp_path):
    rows = "t1,23:50:00,23:50:00,s0,1\nt1,24:00:00,24:01:00,s1,2\nt1,24:10:00,24:10:00,s2,3\n"
    data = build_transit(feed(tmp_path, "t1,r1,wk,\n", rows), AREA)
    assert [r[0] for r in data.routes] == ["10"] and data.routes[0][1] == (255, 128, 0)
    assert len(data.shapes) == 1 and len(data.shapes[0]) == 3
    (trip,) = data.trips
    assert [s[:2] for s in trip.stops] == [(85800, 85800), (86400, 86460), (87000, 87000)]
    assert [s[2] for s in trip.stops] == pytest.approx([0, 100, 200], abs=1.0)
    assert data.services[0].mask == 0b0011111 and data.services[0].removed == [20261225]


def test_blank_times_are_interpolated_by_distance(tmp_path):
    rows = "t1,08:00:00,08:00:00,s0,1\nt1,,,s1,2\nt1,08:10:00,08:10:00,s2,3\n"
    (trip,) = build_transit(feed(tmp_path, "t1,r1,wk,\n", rows), AREA).trips
    assert trip.stops[1][0] == pytest.approx(28800 + 300, abs=5)


def test_frequencies_become_one_trip_per_headway(tmp_path):
    rows = "t1,00:00:00,00:00:00,s0,1\nt1,00:10:00,00:10:00,s2,2\n"
    data = build_transit(feed(tmp_path, "t1,r1,wk,\n", rows, frequencies="t1,06:00:00,07:00:00,1200\n"), AREA)
    assert [t.stops[0][0] for t in data.trips] == [21600, 22800, 24000]
    assert data.trips[1].stops[1][0] == 22800 + 600


def test_a_shape_far_from_the_area_is_dropped(tmp_path):
    shapes = "far,10.0,10.0,1\nfar,10.1,10.1,2\n"
    rows = "t1,08:00:00,08:00:00,s0,1\nt1,08:10:00,08:10:00,s2,2\n"
    assert build_transit(feed(tmp_path, "t1,r1,wk,far\n", rows, shapes), AREA).trips == []


def test_file_header_and_size(tmp_path):
    rows = "t1,08:00:00,08:00:00,s0,1\nt1,08:10:00,08:10:00,s2,2\n"
    data = build_transit(feed(tmp_path, "t1,r1,wk,\n", rows), AREA)
    path = tmp_path / "a.transit"
    write_transit(data, path)
    summary = read_summary(path)
    assert (summary["routes"], summary["shapes"], summary["services"], summary["trips"]) == (1, 1, 1, 1)
    west, south, _, _ = AREA.bounds()
    assert summary["origin"] == (west, south)
    expected = 8 + 4 + 16 + 16 + (2 + 2 + 3) + (4 + 16) + (1 + 3 + 16 + 4) + (16 + 2 * 12) + (4 + 2 * (2 + 6) + 2 * 4)
    assert path.stat().st_size == expected
    assert summary["version"] == 2
    assert data.stop_names == ["Stop 0", "Stop 2"] and data.trips[0].names == [0, 1]

"""Run with:  cd backend && python -m unittest discover -s tests -v"""
import os
import tempfile
import unittest
from datetime import datetime

os.environ["LOCAL_STORE_PATH"] = os.path.join(tempfile.mkdtemp(), "store.json")
os.environ.pop("TABLE_NAME", None)
os.environ.pop("BEDROCK_MODEL_ID", None)

from barf import hazards as hz  # noqa: E402
from barf.advisories import parse_advisory  # noqa: E402
from barf.api import dispatch  # noqa: E402
from barf.assess import etas  # noqa: E402
from barf.route import Stretch, build_stretches, load_route  # noqa: E402


def stretch(**kw):
    base = dict(id=0, name="test", from_place="A", to_place="B", km_start=0, km_end=3, lat=32.3,
                lon=77.1, elev=3000, tunnel=False, shaded=False, avalanche_prone=False)
    return Stretch(**{**base, **kw})


def series(hours=50, **values):
    s = {"time": [f"2026-12-20T{h % 24:02d}:00" for h in range(hours)], "elevation": 3000}
    for var in ["temperature_2m", "dew_point_2m", "precipitation", "rain", "snowfall", "snow_depth",
                "freezing_level_height", "visibility", "wind_speed_10m", "wind_gusts_10m"]:
        s[var] = values.get(var, [None] * hours)
    return s


class RouteTests(unittest.TestCase):
    def test_stretches_cover_route_without_gaps(self):
        route = load_route()
        st = build_stretches(route)
        self.assertEqual(st[0].km_start, 0)
        self.assertEqual(st[-1].km_end, route["waypoints"][-1]["km"])
        for a, b in zip(st, st[1:]):
            self.assertAlmostEqual(a.km_end, b.km_start)

    def test_arrival_times_always_increase(self):
        st = build_stretches(load_route())
        times = etas(st, datetime(2026, 12, 20, 7), "2wd")
        self.assertEqual(times, sorted(times))


class HazardTests(unittest.TestCase):
    def test_clear_dry_weather_is_green(self):
        s = series(temperature_2m=[5] * 50, snowfall=[0] * 50, rain=[0] * 50, precipitation=[0] * 50,
                   dew_point_2m=[-5] * 50, visibility=[20000] * 50)
        self.assertEqual(hz.assess_stretch(stretch(), s, 30), [])

    def test_heavy_fresh_snow_is_red_for_2wd_but_yellow_for_4x4(self):
        s = series(temperature_2m=[-2] * 50, snowfall=[0.8] * 50)
        snow2 = [h for h in hz.assess_stretch(stretch(), s, 30, "2wd") if h["type"] == "snow"][0]
        snow4 = [h for h in hz.assess_stretch(stretch(), s, 30, "4x4") if h["type"] == "snow"][0]
        self.assertEqual(snow2["level"], "red")     # 4.8 cm in 6 h
        self.assertEqual(snow4["level"], "yellow")

    def test_refreeze_after_melt_gives_black_ice(self):
        temps = [4] * 25 + [-3] * 25          # warm afternoon, then a hard freeze
        s = series(temperature_2m=temps, snow_depth=[0.2] * 50, snowfall=[0] * 50,
                   rain=[0] * 50, precipitation=[0] * 50)
        ice = [h for h in hz.assess_stretch(stretch(), s, 30) if h["type"] == "black_ice"]
        self.assertEqual(ice[0]["level"], "red")

    def test_avalanche_only_on_prone_stretches_and_never_a_prediction(self):
        s = series(temperature_2m=[-5] * 50, snowfall=[1.5] * 50)
        self.assertFalse([h for h in hz.assess_stretch(stretch(), s, 40) if h["type"] == "avalanche"])
        av = [h for h in hz.assess_stretch(stretch(avalanche_prone=True), s, 40) if h["type"] == "avalanche"][0]
        self.assertEqual(av["level"], "red")
        self.assertIn("does not predict avalanches", av["message"])

    def test_tunnel_ignores_weather(self):
        s = series(temperature_2m=[-10] * 50, snowfall=[5] * 50)
        self.assertEqual(hz.worst(h["level"] for h in hz.assess_stretch(stretch(tunnel=True), s, 30)), "green")

    def test_wind_chill_matches_reference_value(self):
        # Environment Canada table: -10 °C with 20 km/h wind feels like about -18 °C
        self.assertAlmostEqual(hz.wind_chill(-10, 20), -17.9, delta=0.2)


class AdvisoryTests(unittest.TestCase):
    def test_highway_name_is_not_treated_as_the_closed_place(self):
        adv = parse_advisory(load_route(), "Manali-Leh highway closed beyond Solang Nala")
        self.assertEqual((adv["status"], adv["from_km"], adv["to_km"]), ("closed", 14, 74))

    def test_four_by_four_only(self):
        adv = parse_advisory(load_route(), "Only 4x4 vehicles allowed through Atal Tunnel")
        self.assertEqual(adv["status"], "4x4_only")
        self.assertEqual((adv["from_km"], adv["to_km"]), (25, 34))


class ApiTests(unittest.TestCase):
    def test_sample_storm_story(self):
        _, early = dispatch("POST", "/api/assess", {"departure": "2026-12-20T07:00", "vehicle": "2wd", "data": "sample"})
        self.assertEqual(early["status"], "wait")
        self.assertEqual(early["best_departure"], "2026-12-20T13:00")
        _, later = dispatch("POST", "/api/assess", {"departure": "2026-12-20T13:00", "vehicle": "2wd", "data": "sample"})
        self.assertEqual(later["status"], "go")

    def test_bad_input_is_rejected(self):
        self.assertEqual(dispatch("POST", "/assess", {"vehicle": "bike"})[0], 400)
        self.assertEqual(dispatch("POST", "/reports", {"place": "Paris", "kind": "snow"})[0], 400)
        self.assertEqual(dispatch("GET", "/nope", {})[0], 404)


if __name__ == "__main__":
    unittest.main()

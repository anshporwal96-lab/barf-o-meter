"""Run with:  cd backend && python -m unittest discover -s tests -v"""
import os
import tempfile
import unittest
from datetime import datetime

os.environ["LOCAL_STORE_PATH"] = os.path.join(tempfile.mkdtemp(), "store.json")
os.environ.pop("TABLE_NAME", None)
os.environ.pop("BEDROCK_MODEL_ID", None)

from barf import hazards as hz  # noqa: E402
from barf import vehicles  # noqa: E402
from barf.advisories import parse_advisory, ranges_on_trip  # noqa: E402
from barf.api import dispatch  # noqa: E402
from barf.assess import assess_trip, etas  # noqa: E402
from barf.news import read_headline  # noqa: E402
from barf.route import NoRoute, Stretch, all_corridors, build_stretches, load_route, plan_trip  # noqa: E402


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

    def test_stretches_follow_the_road(self):
        route = load_route()
        road = {(p[0], p[1]) for p in route["path"]}
        for s in build_stretches(route):
            if s.tunnel:
                continue
            inner = s.coords[1:-1]
            # Every point drawn between a stretch's two ends is a real road point.
            self.assertTrue(inner, s.name)
            self.assertTrue(all(tuple(c) in road for c in inner), s.name)

    def test_stretch_elevations_are_on_the_road_not_the_ridges(self):
        # Manali-Keylong stays between ~1,850 m (Manali) and ~3,250 m (Lahaul valley); the tunnel
        # avoids the pass. Straight lines across the mountains used to give 4,000 m+ stretches.
        for s in build_stretches(load_route()):
            self.assertTrue(1800 < s.elev < 3300, f"{s.name}: {s.elev} m")

    def test_arrival_times_always_increase(self):
        st = build_stretches(load_route())
        times = etas(st, datetime(2026, 12, 20, 7), vehicles.get("2wd"))
        self.assertEqual(times, sorted(times))


class TripTests(unittest.TestCase):
    def test_reverse_trip_is_the_same_road_backwards(self):
        fwd, back = build_stretches(plan_trip("Manali", "Keylong")), build_stretches(plan_trip("Keylong", "Manali"))
        self.assertAlmostEqual(fwd[-1].km_end, back[-1].km_end, places=1)
        self.assertEqual(back[0].from_place, "Keylong")
        self.assertEqual([s.tunnel for s in fwd], [s.tunnel for s in reversed(back)])

    def test_trip_can_join_two_roads(self):
        trip = plan_trip("Kullu", "Sissu")
        self.assertEqual(trip["corridors"], ["bhuntar-manali", "manali-keylong"])
        st = build_stretches(trip)
        for a, b in zip(st, st[1:]):
            self.assertAlmostEqual(a.km_end, b.km_start)
        self.assertTrue(any(s.tunnel and s.name == "Atal Tunnel" for s in st))

    def test_unconnected_places_have_no_route(self):
        with self.assertRaises(NoRoute):
            plan_trip("Shimla", "Gulmarg")

    def test_every_road_has_real_shape_and_tunnels_found(self):
        tunnels = {t["name"] for c in all_corridors() for t in c["tunnels"]}
        self.assertTrue({"Atal Tunnel", "Chenani–Nashri Tunnel", "Navyug Tunnel", "Z-Morh Tunnel"} <= tunnels)
        for c in all_corridors():
            self.assertGreater(len(c["path"]), 100, c["id"])

    def test_advisory_lands_on_the_right_part_of_a_reversed_trip(self):
        adv = parse_advisory("Manali-Leh highway closed beyond Solang Nala")
        back = plan_trip("Keylong", "Manali")
        [(a, b)] = ranges_on_trip(adv, back)
        self.assertAlmostEqual(a, 0, places=1)          # from Keylong...
        self.assertAlmostEqual(b, 69.83 - 13.25, places=1)   # ...back to Solang Nala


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
        adv = parse_advisory("Manali-Leh highway closed beyond Solang Nala")
        [span] = adv["spans"]
        self.assertEqual((adv["status"], span["corridor"], span["from_km"], span["to_km"]),
                         ("closed", "manali-keylong", 13.25, 69.83))

    def test_four_by_four_only(self):
        adv = parse_advisory("Only 4x4 vehicles allowed through Atal Tunnel")
        self.assertEqual(adv["status"], "4x4_only")
        self.assertEqual((adv["spans"][0]["from_km"], adv["spans"][0]["to_km"]), (24.19, 32.8))

    def test_road_section_and_time_words(self):
        adv = parse_advisory("Tangmarg-Gulmarg road closed due to snow")
        self.assertEqual((adv["spans"][0]["from_km"], adv["spans"][0]["to_km"]), (40.5, 52.06))
        adv = parse_advisory("Jammu-Srinagar highway closed after snowfall in Banihal")
        span = adv["spans"][0]
        self.assertLess(span["to_km"] - span["from_km"], 5)   # "after snowfall" is not "beyond Banihal"


class NewsTests(unittest.TestCase):
    def read(self, title):
        return read_headline(title, all_corridors())

    def test_headlines_are_read_and_placed(self):
        self.assertEqual(self.read("Snow shuts Atal Tunnel road")["status"], "closed")
        self.assertEqual(self.read("Traffic Advisory: NH-44 Open From Both Sides, Three Other Routes Remain Shut")["status"], "open")
        self.assertEqual(self.read("Atal Tunnel reopened after being closed for 3 days")["status"], "open")

    def test_state_wide_counts_and_other_roads_are_ignored(self):
        self.assertIsNone(self.read("Keylong shivers at minus 15.1 degrees, 150 roads closed in Himachal Pradesh"))
        self.assertIsNone(self.read("Landslide blocks Lahaul-Pangi link; Keylong freezes at -9.2C"))
        self.assertIsNone(self.read("Snow Blankets Atal Tunnel"))
        police = self.read("Jammu Kashmir Police Issue Winter Travel Advisory For Tourists Visiting Gulmarg")
        self.assertEqual(police["places"], ["Gulmarg"])      # the UT's name is not the town of Jammu
        self.assertEqual(police["topic"], "Travel advisory")

    def test_newest_news_wins_on_a_stretch(self):
        trip = load_route()
        st = [s for s in build_stretches(trip) if s.from_place == "Atal Tunnel"][:1]
        wx = [series(temperature_2m=[5] * 50, snowfall=[0] * 50)]
        old = {"source": "news", "status": "closed", "published": "2026-12-20T06:00", "title": "closed", "id": "a"}
        new = {"source": "news", "status": "open", "published": "2026-12-20T09:00", "title": "reopened", "id": "b"}
        span = [(0, 70)]
        res = assess_trip(trip, st, wx, datetime(2026, 12, 20, 10), vehicles.get("hatchback"),
                          [(old, span), (new, span)])
        news = [h for h in res[0]["hazards"] if h["type"] == "news"]
        self.assertEqual([h["data"]["status"] for h in news], ["open"])


class VehicleTests(unittest.TestCase):
    def test_four_by_four_only_order_depends_on_vehicle(self):
        from barf.advisories import advisory_hazard
        adv = {"status": "4x4_only", "text": "Only 4x4 allowed"}
        self.assertEqual(advisory_hazard(adv, vehicles.get("hatchback"))["level"], "red")
        self.assertEqual(advisory_hazard(adv, vehicles.get("4x4"))["level"], "yellow")
        self.assertEqual(advisory_hazard(adv, vehicles.get("4x4_chains"))["level"], "green")

    def test_ice_is_always_dangerous_on_two_wheels(self):
        temps = [2] * 25 + [-0.5] * 25
        s = series(temperature_2m=temps, dew_point_2m=[-1] * 50, snowfall=[0] * 50, rain=[0] * 50, precipitation=[0] * 50)
        car = [h for h in hz.assess_stretch(stretch(), s, 30, "hatchback") if h["type"] == "black_ice"][0]
        bike = [h for h in hz.assess_stretch(stretch(), s, 30, "bike") if h["type"] == "black_ice"][0]
        self.assertEqual((car["level"], bike["level"]), ("yellow", "red"))

    def test_tall_vehicles_feel_crosswinds_first(self):
        s = series(temperature_2m=[5] * 50, snowfall=[0] * 50, wind_gusts_10m=[60] * 50)
        self.assertFalse([h for h in hz.assess_stretch(stretch(), s, 30, "hatchback") if h["type"] == "wind"])
        self.assertTrue([h for h in hz.assess_stretch(stretch(), s, 30, "tempo") if h["type"] == "wind"])

    def test_better_vehicles_can_leave_sooner_in_the_sample_storm(self):
        best = {}
        for v in ("bike", "hatchback", "4x4_chains"):
            _, r = dispatch("POST", "/assess", {"departure": "2026-12-20T07:00", "vehicle": v, "data": "sample"})
            best[v] = r["best_departure"]
        self.assertLess(best["4x4_chains"], best["hatchback"])
        self.assertLess(best["hatchback"], best["bike"])


class ApiTests(unittest.TestCase):
    def test_sample_storm_story(self):
        _, early = dispatch("POST", "/api/assess", {"departure": "2026-12-20T07:00", "vehicle": "2wd", "data": "sample"})
        self.assertEqual(early["status"], "wait")
        self.assertEqual(early["best_departure"], "2026-12-20T13:00")
        _, later = dispatch("POST", "/api/assess", {"departure": "2026-12-20T13:00", "vehicle": "2wd", "data": "sample"})
        self.assertEqual(later["status"], "go")
        self.assertEqual(len(early["departure_options"]), 25)
        self.assertTrue(early["issues"])
        self.assertEqual(early["issues"][0]["level"], "red")

    def test_issue_cards_join_up_across_the_tunnel(self):
        _, r = dispatch("POST", "/assess", {"departure": "2026-12-20T07:00", "vehicle": "hatchback", "data": "sample"})
        snow = [i for i in r["issues"] if i["type"] == "snow"]
        self.assertEqual(len(snow), 1)
        self.assertEqual((snow[0]["from"], snow[0]["to"]), ("Manali", "Keylong"))

    def test_bad_input_is_rejected(self):
        self.assertEqual(dispatch("POST", "/assess", {"vehicle": "spaceship", "data": "sample"})[0], 400)
        self.assertEqual(dispatch("GET", "/trip", {}, {"from": "Manali", "to": "Gulmarg"})[0], 400)
        self.assertEqual(dispatch("POST", "/reports", {"place": "Paris", "kind": "snow"})[0], 400)
        self.assertEqual(dispatch("GET", "/nope", {})[0], 404)


if __name__ == "__main__":
    unittest.main()


class AccuracyTests(unittest.TestCase):
    """The fixes from comparing live results with measured temperatures (Dec 2026)."""

    def test_a_report_fades_by_the_time_you_get_there(self):
        from barf.advisories import report_hazard
        trip = load_route()
        st = [s for s in build_stretches(trip) if s.from_place == "Manali"][0]
        rep = {"place": "Manali", "kind": "blocked", "created_at": "2026-12-20T07:00:00"}
        now = datetime(2026, 12, 20, 7, 30)
        self.assertEqual(report_hazard(trip, rep, st, now, at=now)["level"], "red")
        self.assertIsNone(report_hazard(trip, rep, st, now, at=datetime(2026, 12, 20, 19, 0)))

    def test_forecast_is_the_average_of_the_models(self):
        from barf.weather import _to_blended_series, describe
        item = {"elevation": 2000, "hourly": {
            "time": ["2026-12-20T00:00", "2026-12-20T01:00"],
            "temperature_2m_a": [-6.0, -4.0], "temperature_2m_b": [-2.0, None], "temperature_2m_c": [-1.0, -2.0],
            "visibility_b": [300, 300]}}
        s = _to_blended_series(item, ["a", "b", "c"])
        self.assertEqual(s["temperature_2m"], [-3.0, -3.0])
        self.assertEqual(s["visibility"], [300, 300])      # only one model has it
        self.assertEqual(set(s["models"]), {"a", "b", "c"})
        self.assertIn("average of", describe([{"models": {"ecmwf_ifs025": {}, "gfs_seamless": {}}}], "forecast"))

    def _models(self, **per_model_snow):
        """A blended series whose models differ only in snowfall."""
        base = dict(temperature_2m=[-2] * 50, dew_point_2m=[-8] * 50, rain=[0] * 50, precipitation=[0] * 50,
                    snow_depth=[0] * 50)
        models = {m: series(**base, snowfall=[v] * 50) for m, v in per_model_snow.items()}
        mean = sum(per_model_snow.values()) / len(per_model_snow)
        blended = series(**base, snowfall=[mean] * 50)
        blended["models"] = models
        return blended

    def test_a_red_that_one_model_alone_shows_becomes_an_uncertain_caution(self):
        from barf.assess import weather_hazards
        # one model: 3 cm/h of snow; the others: none. The average (1 cm/h = 6 cm in 6 h) is "red" for a hatchback.
        found = weather_hazards(stretch(), self._models(a=3.0, b=0.0, c=0.0), 30, vehicles.get("hatchback"))
        snow = [h for h in found if h["type"] == "snow"][0]
        self.assertEqual(snow["level"], "yellow")
        self.assertTrue(snow["uncertain"])
        self.assertIn("1 of 3", snow["message"])

    def test_a_red_that_the_models_agree_on_stays_red(self):
        from barf.assess import weather_hazards
        found = weather_hazards(stretch(), self._models(a=1.5, b=1.2, c=1.0), 30, vehicles.get("hatchback"))
        snow = [h for h in found if h["type"] == "snow"][0]
        self.assertEqual(snow["level"], "red")
        self.assertFalse(snow.get("uncertain"))

    def test_visibility_from_a_single_model_is_only_a_caution(self):
        from barf.assess import weather_hazards
        base = dict(temperature_2m=[5] * 50, snowfall=[0] * 50)
        models = {"a": series(**base, visibility=[150] * 50), "b": series(**base), "c": series(**base)}
        blended = series(**base, visibility=[150] * 50)
        blended["models"] = models
        vis = [h for h in weather_hazards(stretch(), blended, 30, vehicles.get("hatchback")) if h["type"] == "visibility"][0]
        self.assertEqual((vis["level"], vis["uncertain"]), ("yellow", True))

    def test_lying_snow_on_a_freezing_day_is_not_black_ice(self):
        # Keylong-style: snow on the ground, the day never gets above -5 °C, dry air. No melt, no rain: no ice.
        s = series(temperature_2m=[-5] * 25 + [-12] * 25, dew_point_2m=[-20] * 50, rain=[0] * 50,
                   precipitation=[0] * 50, snowfall=[0] * 50, snow_depth=[0.4] * 50)
        self.assertFalse([h for h in hz.assess_stretch(stretch(), s, 30, "hatchback") if h["type"] == "black_ice"])

    def test_a_warm_day_then_a_hard_freeze_is_black_ice(self):
        s = series(temperature_2m=[5] * 25 + [-4] * 25, dew_point_2m=[-12] * 50, rain=[0] * 50,
                   precipitation=[0] * 50, snowfall=[0] * 50, snow_depth=[0.3] * 50)
        ice = [h for h in hz.assess_stretch(stretch(), s, 30, "hatchback") if h["type"] == "black_ice"][0]
        self.assertEqual(ice["level"], "red")

    def test_shade_guesses_no_longer_turn_frost_red(self):
        s = series(temperature_2m=[-8] * 50, dew_point_2m=[-8.5] * 50, rain=[0] * 50,
                   precipitation=[0] * 50, snowfall=[0] * 50, snow_depth=[0] * 50)
        ice = [h for h in hz.assess_stretch(stretch(shaded=True), s, 30, "hatchback") if h["type"] == "black_ice"][0]
        self.assertEqual(ice["level"], "yellow")

"""Run with:  cd backend && python -m unittest discover -s tests -v"""
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

os.environ["LOCAL_STORE_PATH"] = os.path.join(tempfile.mkdtemp(), "store.json")
os.environ.pop("TABLE_NAME", None)
os.environ.pop("BEDROCK_MODEL_ID", None)

from barf import hazards as hz  # noqa: E402
from barf import vehicles  # noqa: E402
from barf.advisories import parse_advisory, ranges_on_trip, seasonal_advisories  # noqa: E402
from barf.api import dispatch  # noqa: E402
from barf.assess import assess_trip, etas  # noqa: E402
from barf.news import read_headline  # noqa: E402
from barf.route import NoRoute, Stretch, all_corridors, build_stretches, load_corridor, load_route, plan_trip  # noqa: E402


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
            plan_trip("Shimla", "Atlantis")
        with self.assertRaises(NoRoute):
            plan_trip("Hunder", "Leh", avoid={"leh-nubra"})      # Nubra has one road in our data

    def test_every_road_has_real_shape_and_tunnels_found(self):
        tunnels = {t["name"] for c in all_corridors() for t in c["tunnels"]}
        self.assertTrue({"Atal Tunnel", "Chenani–Nashri Tunnel", "Navyug Tunnel", "Z-Morh Tunnel"} <= tunnels)
        for c in all_corridors():
            self.assertGreaterEqual(len(c["path"]), min(100, int(c["length_km"] / 0.25)), c["id"])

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
        spans = {s["corridor"]: (s["from_km"], s["to_km"]) for s in adv["spans"]}
        self.assertEqual(adv["status"], "closed")
        self.assertEqual(spans["manali-keylong"], (13.25, 69.83))     # from Solang Nala on, not all of it
        self.assertEqual(spans["keylong-leh"][0], 0.0)                 # and the highway beyond Keylong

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

    def test_closures_of_other_things_are_ignored(self):
        # found in three winters of real headlines: none of these is our road
        self.assertIsNone(self.read("Gulmarg Gondola Remains Shut for Third Day, Leaving Tourists Disappointed"))
        self.assertIsNone(self.read("Himachal Tourism Dept shuts down illegal ziplines in Narkanda"))
        self.assertIsNone(self.read("Mumbai tourist falls of mid-air, paragliding suspended at Kullu site"))
        self.assertIsNone(self.read("Himachal's Sissu village shuts doors to tourists for 40 days to protect traditions"))
        self.assertIsNone(self.read("Jammu and Kashmir: Train services on Banihal-Baramulla section halted due to heavy snowfall"))
        self.assertIsNone(self.read("DGP inaugurates new infrastructure blocks at Gulmarg Police Station"))
        self.assertNotEqual((self.read("Why Chains And 4x4 Matter on the Gulmarg road") or {}).get("status"), "4x4_only")

    def test_travel_guides_are_not_road_news(self):
        # seen live on 19 Dec 2026: a listicle about snowfall in Sissu showed as "Snowfall reported"
        self.assertIsNone(self.read("Planning A Trip To Sissu In December 2026? Best Places To Visit For Snowfall, "
                                    "Things To Do, How To Reach And Travel Tips"))
        self.assertIsNone(self.read("Manali in winter: 10 must-visit places and the best time to see snowfall"))
        # real reports that mention tourists still count
        self.assertEqual((self.read("Atal Tunnel closed after heavy snowfall, tourists stranded in Sissu") or {})
                         .get("status"), "closed")

    def test_only_a_road_opening_counts_as_open(self):
        # an "open" would cancel a real closure, so it must be about the road, and about today
        self.assertNotEqual((self.read("Villagers open homes to tourists stranded in Sonamarg snowfall") or {}).get("status"), "open")
        self.assertIsNone(self.read("Dharmarth Trust reopens Maharani Temple in Gulmarg for devotees"))
        self.assertIsNone(self.read("Two NH-44 tunnels on Ramban-Banihal stretch expected to open by Dec 31"))
        self.assertEqual(self.read("Jammu-Srinagar Highway to Remain Open for Traffic From Both Sides")["status"], "open")

    def test_closures_somewhere_else_do_not_close_our_road(self):
        self.assertIsNone(self.read("Rohtang Pass closed due to heavy snow, Solang Nullah emerges as top attraction"))
        self.assertIsNone(read_headline("Srinagar-Jammu highway closed for second day, over 3-ft snow in Gulmarg",
                                        [load_corridor("srinagar-gulmarg")]))
        self.assertEqual(self.read("Two-Way Traffic Allowed on Jammu-Srinagar Highway, Kishtwar-Sinthan Road Shut")["status"], "open")

    def test_a_longer_highway_closed_is_only_a_caution(self):
        # "Srinagar-Leh highway closed" is almost always Zojila: now that we have that road, it is closed there,
        # and Srinagar -> Sonamarg is left alone
        leh = self.read("Stranded drivers protest as Srinagar-Leh highway remains closed")
        self.assertEqual(leh["status"], "closed")
        self.assertEqual({s["corridor"] for s in leh["spans"]}, {"sonamarg-leh"})
        manali_leh = self.read("Leh-Manali National Highway closed for all vehicles due to winter conditions")
        self.assertEqual({s["corridor"] for s in manali_leh["spans"]}, {"keylong-leh"})
        # a highway we only know part of is still only a caution
        self.assertEqual(read_headline("Srinagar-Leh highway closed", [load_corridor("srinagar-sonamarg")])["status"],
                         "caution")
        # but a place on our road, or our road by name, is still a closure
        self.assertEqual(self.read("Manali-Leh highway closed beyond Solang Nala")["status"], "closed")
        self.assertEqual(self.read("Snowfall Cuts Off Jammu-Srinagar Highway, Vehicles Stranded")["status"], "closed")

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

    def test_trips_days_ahead_ask_for_enough_forecast(self):
        # seen live on 19 Dec 2026: trips 3+ days ahead showed only "No forecast data"
        from datetime import timedelta
        from unittest import mock
        from barf import api, samples
        asked = []
        def fake_forecast(points, days=3):
            asked.append(days)
            return samples.fetch(points, departure.date())
        departure = (api.now_ist() + timedelta(days=4)).replace(hour=10, minute=0, second=0, microsecond=0)
        with mock.patch.object(api.weather, "fetch_forecast", fake_forecast), \
             mock.patch.object(api.news, "for_trip", lambda trip, now: {"items": [], "errors": []}):
            status, r = dispatch("POST", "/assess", {"departure": departure.isoformat(), "vehicle": "4x4_chains"})
            too_far = dispatch("POST", "/assess", {"departure": (departure + timedelta(days=2)).isoformat()})[0]
        self.assertEqual(status, 200)
        self.assertGreaterEqual(asked[0], 6)          # today + 4 days + the next day's departure times
        self.assertFalse([i for i in r["issues"] if i["type"] == "data"])
        self.assertEqual(too_far, 400)                # more than 5 days ahead is refused, not guessed

    def test_bad_input_is_rejected(self):
        self.assertEqual(dispatch("POST", "/assess", {"vehicle": "spaceship", "data": "sample"})[0], 400)
        self.assertEqual(dispatch("GET", "/trip", {}, {"from": "Manali", "to": "Paris"})[0], 400)
        self.assertEqual(dispatch("POST", "/reports", {"place": "Paris", "kind": "snow"})[0], 400)
        self.assertEqual(dispatch("GET", "/nope", {})[0], 404)


class NorthIndiaTests(unittest.TestCase):
    """Roads across North India, passes shut every winter, and safer options when a road is blocked."""

    def test_the_whole_network_connects(self):
        from barf.route import places
        nets = {p["network"] for p in places()}
        self.assertEqual(len(nets), 1)                          # Delhi to Leh, Srinagar, Kaza, Munsiyari...
        self.assertGreaterEqual(len(all_corridors()), 30)
        for frm, to in [("Delhi", "Manali"), ("Delhi", "Srinagar"), ("Delhi", "Auli"), ("Chandigarh", "Kaza")]:
            self.assertGreater(plan_trip(frm, to)["length_km"], 100)

    def test_plains_are_driven_faster_than_mountains(self):
        from barf.assess import trip_stats
        car = vehicles.get("hatchback")
        t = plan_trip("Delhi", "Ambala")
        rows = [s.to_dict() | {"temperature": 5, "rating": "green", "elev": s.elev} for s in build_stretches(t)]
        hours = trip_stats(rows, car)["drive_minutes"] / 60
        self.assertLess(hours, 4.5)                              # ~200 km of highway, not 8 h at mountain speed
        self.assertGreater(hours, 2)

    def test_passes_shut_every_winter(self):
        from datetime import date
        from barf.advisories import in_winter_window, seasonal_advisories
        self.assertTrue(in_winter_window(date(2027, 1, 10), {"from": "11-15", "to": "05-31"}))
        self.assertFalse(in_winter_window(date(2027, 7, 1), {"from": "11-15", "to": "05-31"}))
        self.assertTrue(in_winter_window(date(2027, 2, 1), {"from": "01-01", "to": "03-31"}))
        trip = plan_trip("Keylong", "Leh")
        winter = seasonal_advisories(trip, date(2026, 12, 20))
        self.assertEqual(len(winter), 1)
        adv, ranges = winter[0]
        self.assertEqual(adv["status"], "closed")
        self.assertGreater(ranges[0][0], 10)                    # Keylong to Darcha stays open
        self.assertEqual(seasonal_advisories(trip, date(2027, 7, 1)), [])
        self.assertEqual(seasonal_advisories(plan_trip("Manali", "Keylong"), date(2026, 12, 20)), [])

    def test_winter_closure_means_dont_go_and_shows_where_to_wait(self):
        from unittest import mock
        from barf import api, samples
        with mock.patch.object(api.weather, "fetch", lambda pts, mode, day: samples.fetch(pts, day)), \
             mock.patch.object(api.news, "for_trip", lambda trip, now: {"items": [], "errors": []}):
            status, r = dispatch("POST", "/assess", {"from": "Manali", "to": "Leh", "data": "replay",
                                                     "replay_date": "2027-01-10", "departure": "2027-01-10T08:00"})
        self.assertEqual(status, 200)
        self.assertEqual(r["status"], "no_go")
        self.assertIn("Closed for winter", [i["title"] for i in r["issues"]])
        self.assertIsNotNone(r["wait_at"])
        self.assertIn(r["wait_at"]["place"], {"Keylong", "Jispa", "Manali"})

    def test_other_roads_avoid_part_of_the_usual_one(self):
        from barf import alternatives
        main = plan_trip("Shimla", "Aut")
        others = alternatives.other_roads("Shimla", "Aut", main)
        self.assertTrue(others)
        self.assertTrue(all(set(main["corridors"]) - set(o["corridors"]) for o in others))
        jalori = {"narkanda-aut"}
        self.assertTrue(any(jalori & set(t["corridors"]) for t in [main, *others]))   # over Jalori, or via Mandi
        self.assertTrue(any(not jalori & set(t["corridors"]) for t in [main, *others]))
        avoided = plan_trip("Jammu", "Srinagar", avoid={"jammu-srinagar"})
        self.assertIn("mughal-road", avoided["corridors"])

    def test_nearby_places_are_near_and_reachable(self):
        from barf import alternatives
        main = plan_trip("Srinagar", "Sonamarg")
        near = [t["to"] for t in alternatives.nearby_places("Srinagar", "Sonamarg", main)]
        self.assertIn("Gulmarg", near)
        self.assertNotIn("Sonamarg", near)

    def test_alternatives_endpoint_checks_each_option(self):
        from unittest import mock
        from barf import api, samples
        with mock.patch.object(api.weather, "fetch_forecast", lambda pts, days=3: samples.fetch(pts, api.now_ist().date())), \
             mock.patch.object(api.news, "for_trip", lambda trip, now: {"items": [], "errors": []}):
            status, a = dispatch("POST", "/alternatives", {"from": "Jammu", "to": "Srinagar", "main_status": "no_go",
                                                           "kinds": ["roads", "places"]})
        self.assertEqual(status, 200)
        self.assertTrue(a["roads"])
        road = a["roads"][0]
        self.assertIn("jammu-srinagar", road["avoid"])
        self.assertIn(road["status"], ("go", "wait", "no_go"))
        self.assertTrue(all(p["to"] != "Srinagar" for p in a["places"]))

    def test_news_of_an_early_opening_beats_the_usual_winter_dates(self):
        from datetime import date
        trip = plan_trip("Srinagar", "Leh")
        shut = seasonal_advisories(trip, date(2027, 3, 20))
        self.assertEqual([a["status"] for a, _ in shut], ["closed"])
        opened = {"status": "open", "active": True, "published": "2027-03-19T10:00:00+05:30",
                  "title": "Zojila Pass reopened for traffic", "ranges": shut[0][1]}
        now = seasonal_advisories(trip, date(2027, 3, 20), [opened])
        self.assertEqual([a["status"] for a, _ in now], ["caution"])
        self.assertIn("reported open", now[0][0]["title"])

    def test_long_trips_stop_for_the_night(self):
        from barf.assess import drive_plan
        stretches = build_stretches(plan_trip("Manali", "Leh"))
        times, halts = drive_plan(stretches, datetime(2027, 6, 10, 6, 0), vehicles.get("hatchback"))
        self.assertEqual(len(halts), 1)
        self.assertIn(halts[0]["place"], {"Keylong", "Jispa", "Sarchu", "Pang"})
        self.assertTrue(halts[0]["leave"].endswith("07:00"))
        self.assertGreater(times[-1], datetime(2027, 6, 11, 7, 0))   # the last stretch is driven the next day
        short = build_stretches(plan_trip("Delhi", "Manali"))
        self.assertEqual(drive_plan(short, datetime(2027, 1, 10, 6, 0), vehicles.get("hatchback"))[1], [])

    def test_news_on_the_new_roads_lands_at_the_right_place(self):
        cs = all_corridors()
        def where(title):
            f = read_headline(title, cs)
            return f and (f["status"], {(s["corridor"], round(s["from_km"]), round(s["to_km"])) for s in f["spans"]})
        status, spans = where("Kiratpur-Manali highway blocked at Pandoh after landslide")
        self.assertEqual(status, "closed")
        [(cid, a, b)] = spans
        self.assertEqual(cid, "chandigarh-bhuntar")
        self.assertLess(b - a, 10)                               # at Pandoh, not the whole 253 km
        self.assertEqual(where("Baralacha closed after snowfall")[0], "closed")
        self.assertLess(max(b - a for _, a, b in where("Jalori Pass closed after fresh snowfall")[1]), 10)
        self.assertEqual(where("Khardungla reopened")[0], "open")
        fog = read_headline("Dense fog: visibility drops to zero in Karnal; vehicles crawl", cs)
        self.assertEqual((fog["status"], fog["topic"]), ("caution", "Fog on the road"))
        self.assertIsNone(read_headline("Fog, falling mercury raise hopes of bumper wheat crop in Karnal", cs))

    def test_servers_share_forecasts(self):
        from unittest import mock
        from barf import weather, store

        class Shared:          # stands in for the DynamoDB table
            def __init__(self):
                self.items = {}
            def cache_get(self, keys):
                return {k: self.items[k] for k in keys if k in self.items}
            def cache_put(self, entries, keep_seconds):
                self.items.update(entries)

        shared, calls = Shared(), []
        def fake_fetch(points, mode, days):
            calls.append(len(points))
            return [{"time": [], "lat": p["lat"]} for p in points]
        pts = [{"lat": 32.0, "lon": 77.0, "elev": 2000}, {"lat": 32.2, "lon": 77.2, "elev": 3000}]
        with mock.patch.object(store, "get_store", return_value=shared), mock.patch.object(weather, "fetch", fake_fetch):
            weather._fc_cache.clear()
            weather.fetch_forecast(pts, days=4)            # server 1 fetches and shares
            weather._fc_cache.clear()                      # server 2 starts cold...
            got = weather.fetch_forecast(pts, days=4)      # ...and reuses server 1's forecast
            self.assertEqual(calls, [2])
            self.assertEqual([g["lat"] for g in got], [32.0, 32.2])
            weather._fc_cache.clear()
            weather.fetch_forecast(pts, days=10)           # a longer forecast than was shared is fetched again
            self.assertEqual(calls, [2, 2])
        weather._fc_cache.clear()

    def test_a_busy_weather_service_falls_back_to_the_last_forecast(self):
        from unittest import mock
        from barf import weather
        pts = [{"lat": 32.0, "lon": 77.0, "elev": 2000}]
        series = {"time": ["2026-12-20T08:00"], "elevation": 2100, "temperature_2m": [0.0], "dew_point_2m": [-2.0]}
        weather._fc_cache.clear()
        weather._fc_cache[weather._grid(pts[0])] = (time.time() - 3 * 3600, 8, series)   # 3 hours old
        def busy(*a, **k):
            raise weather.WeatherError("Daily API request limit exceeded")
        with mock.patch.object(weather, "fetch", busy), mock.patch.object(weather, "_shared_get", lambda *a, **k: {}):
            [got] = weather.fetch_forecast(pts, days=4)
            self.assertIn("stale_since", got)
            self.assertIn("busy", weather.describe([{**got, "models": {"ecmwf_ifs025": {}}}], "forecast"))
            self.assertAlmostEqual(got["temperature_2m"][0], 0.65)    # 100 m lower than the grid point: warmer
            self.assertEqual(series["temperature_2m"], [0.0])          # the cached forecast is untouched
            weather._fc_cache.clear()
            with self.assertRaises(weather.WeatherError):             # nothing to fall back on: say so
                weather.fetch_forecast(pts, days=4)
        weather._fc_cache.clear()

    def test_rain_is_worked_out_from_precipitation_and_snow(self):
        from barf import weather
        self.assertEqual(weather._rain_from([10.0, 5.0, None], [7.0, 0.0, 1.0]), [0.0, 5.0, None])
        self.assertNotIn("rain", weather.REQUEST_VARS)
        self.assertLessEqual(len(weather.REQUEST_VARS), 9)

    def test_fog_is_a_vote_of_the_models(self):
        def model(spread):
            return {"time": ["2026-12-20T05:00"], "temperature_2m": [9.0], "dew_point_2m": [9.0 - spread],
                    "wind_speed_10m": [3.0], "precipitation": [0.0]}
        # ECMWF and ICON nearly saturated, GFS far too dry: the average says no fog, the vote says fog
        series = {"time": ["2026-12-20T05:00"], "temperature_2m": [9.0], "dew_point_2m": [3.5], "wind_speed_10m": [3.0],
                  "precipitation": [0.0], "models": {"ecmwf": model(0.2), "icon": model(0.4), "gfs": model(15.0)}}
        self.assertTrue(hz.fog_likely(series, 0))
        series["models"]["icon"] = model(4.0)
        self.assertFalse(hz.fog_likely(series, 0))
        midday = {**model(0.0), "time": ["2026-12-20T14:00"]}
        self.assertFalse(hz.fog_likely(midday, 0))

    def test_towns_with_the_same_name_are_not_mixed_up(self):
        cs = all_corridors()
        def roads(title):
            found = read_headline(title, cs)
            return {s["corridor"] for s in found["spans"]} if found else set()
        self.assertEqual(roads("Srinagar-Jammu highway closed after heavy snowfall"), {"jammu-srinagar"})  # not Mughal Road
        self.assertEqual(roads("Badrinath highway blocked near Srinagar Garhwal after landslide"), {"rishikesh-badrinath"})
        self.assertEqual(roads("Mughal Road closed after fresh snowfall at Peer Ki Gali"), {"mughal-road"})
        self.assertEqual(roads("Rampur Bushahr: NH-5 blocked near Jeori after landslide"), {"narkanda-reckong-peo"})
        self.assertEqual(roads("Fog: accident on highway in Rampur, Moradabad"), set())

    def test_wait_point_is_the_last_town_before_trouble(self):
        from barf import alternatives
        trip = plan_trip("Jammu", "Srinagar")
        km = {w["name"]: w["km"] for w in trip["waypoints"]}
        rows = [{"name": "x", "km_start": k, "km_end": k + 5, "eta": "2026-12-20T10:00",
                 "rating": "red" if k >= km["Banihal"] + 2 else "green",
                 "hazards": [{"level": "red", "message": "Snow"}] if k >= km["Banihal"] + 2 else []}
                for k in range(0, int(trip["length_km"]), 5)]
        w = alternatives.wait_point(trip, {"stretches": rows, "departure": "2026-12-20T08:00"})
        self.assertEqual(w["place"], "Banihal")
        self.assertIsNone(alternatives.wait_point(trip, {"stretches": [dict(r, rating="green") for r in rows]}))


if __name__ == "__main__":
    unittest.main()


class AccuracyTests(unittest.TestCase):
    """The fixes from comparing live results with measured temperatures (Dec 2026)."""

    def test_a_report_fades_by_the_time_you_get_there(self):
        from barf.advisories import report_hazard
        trip = load_route()
        st = [s for s in build_stretches(trip) if s.from_place == "Manali"][0]
        rep = {"place": "Manali", "kind": "blocked", "created_at": "2026-12-20T07:00:00", "confirmed": True}
        now = datetime(2026, 12, 20, 7, 30)
        self.assertEqual(report_hazard(trip, rep, st, now, at=now)["level"], "red")
        self.assertIsNone(report_hazard(trip, rep, st, now, at=datetime(2026, 12, 20, 19, 0)))

    def test_one_person_cannot_close_a_road(self):
        from barf.advisories import confirm_reports, report_hazard
        trip = load_route()
        st = [s for s in build_stretches(trip) if s.from_place == "Manali"][0]
        now = datetime(2026, 12, 20, 7, 30)
        a = {"place": "Manali", "kind": "blocked", "created_at": "2026-12-20T07:00:00", "by": "a"}
        a2 = {**a, "created_at": "2026-12-20T07:10:00"}                    # the same browser again
        b = {**a, "created_at": "2026-12-20T07:20:00", "by": "b"}           # a second browser
        self.assertEqual(report_hazard(trip, confirm_reports([a, a2])[0], st, now)["level"], "yellow")
        self.assertEqual(report_hazard(trip, confirm_reports([a, b])[0], st, now)["level"], "red")

    def test_reports_are_limited_and_anonymous(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"LOCAL_STORE_PATH": os.path.join(d, "s.json")}):
            from barf import store
            store._store = None
            body = {"from": "Manali", "to": "Keylong", "place": "Manali", "kind": "snow"}
            codes = [dispatch("POST", "/reports", body, None, "browser-1")[0] for _ in range(4)]
            self.assertEqual(codes, [201, 201, 201, 400])
            self.assertEqual(dispatch("POST", "/reports", body, None, "browser-2")[0], 201)
            self.assertEqual(dispatch("POST", "/reports", body)[0], 400)          # no browser id
            self.assertTrue(all("by" not in r for r in dispatch("GET", "/reports", None)[1]))
            store._store = None

    def test_only_the_team_can_post_official_notices_on_aws(self):
        env = {"AWS_LAMBDA_FUNCTION_NAME": "api", "ADMIN_KEY": "right-key"}
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, {**env, "LOCAL_STORE_PATH": os.path.join(d, "s.json")}):
            from barf import store
            store._store = None
            body = {"text": "Manali-Leh highway closed beyond Solang Nala"}
            self.assertEqual(dispatch("POST", "/advisories", body)[0], 403)
            self.assertEqual(dispatch("POST", "/advisories", body, None, "w", "wrong-key")[0], 403)
            code, adv = dispatch("POST", "/advisories", body, None, "w", "right-key")
            self.assertEqual(code, 201)
            self.assertEqual(dispatch("DELETE", f"/advisories/{adv['id']}", None)[0], 403)
            self.assertEqual(dispatch("DELETE", f"/advisories/{adv['id']}", None, None, "w", "right-key")[0], 204)
            del os.environ["ADMIN_KEY"]                                          # on AWS with no key: nobody
            self.assertEqual(dispatch("POST", "/advisories", body, None, "w", "")[0], 403)
            store._store = None

    def test_a_one_off_check_refuses_a_time_that_has_passed(self):
        past = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        code, r = dispatch("POST", "/assess", {"from": "Manali", "to": "Keylong", "departure": past})
        self.assertEqual(code, 400)
        self.assertIn("already passed", r["error"])

    def test_a_slow_weather_service_is_an_error_message_not_a_crash(self):
        import socket
        from barf import weather
        def slow(*a, **k):
            raise socket.timeout("timed out")
        with mock.patch("urllib.request.urlopen", slow), mock.patch.object(weather, "_shared_get", lambda *a, **k: {}):
            weather._cache.clear(); weather._fc_cache.clear()
            with self.assertRaises(weather.WeatherError) as e:
                weather.fetch([{"lat": 32.1, "lon": 77.2, "elev": 2000}], "forecast", days=4)
            self.assertIn("too long", str(e.exception))

    def test_news_time_is_india_time_even_with_no_headlines(self):
        from barf import news
        with mock.patch.object(news, "_fetch_headlines", lambda q: []):
            news._cache.clear()
            r = news.for_trip(plan_trip("Manali", "Keylong"), datetime(2026, 12, 20, 9, 0))
            news._cache.clear()
        self.assertEqual(r["items"], [])
        from datetime import timezone
        india = datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%dT%H")
        self.assertEqual(r["fetched_at"][:13], india)

    def test_storm_buttons_need_no_weather_service(self):
        from barf import weather
        def offline(*a, **k):
            raise AssertionError("the storm buttons should not call the weather service")
        with mock.patch.object(weather, "_get_once", offline):
            for frm, to, day in [("Manali", "Keylong", "2026-12-05"), ("Jammu", "Srinagar", "2026-01-23")]:
                code, r = dispatch("POST", "/assess", {"from": frm, "to": to, "departure": f"{day}T09:00",
                                                       "data": "replay", "replay_date": day})
                self.assertEqual(code, 200, r)
                self.assertEqual(r["status"], "no_go")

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


class WinterBacktestFixes(unittest.TestCase):
    """The fixes from checking three winters (2024-25 to Dec 2026) against stations and road news."""

    def test_rain_on_a_road_near_freezing_counts_as_snow(self):
        # 28 Dec 2024: Srinagar got 20 mm of snow that the models called rain at 1-2 °C
        cold = series(temperature_2m=[0.5] * 50, rain=[1.0] * 50, snowfall=[0.0] * 50)
        warm = series(temperature_2m=[3.0] * 50, rain=[1.0] * 50, snowfall=[0.0] * 50)
        self.assertAlmostEqual(hz._snowfall_window(cold, 30, 6), 4.2)
        self.assertEqual(hz._snowfall_window(warm, 30, 6), 0)
        self.assertIn("snow", [h["type"] for h in hz.assess_stretch(stretch(), cold, 30, "hatchback")])

    def test_nh44_is_likely_closed_after_much_less_snow(self):
        # three winters: NH-44 was shut on 6 of 8 closure days with 10+ cm in a day, 15+ in two, or 60+ mm rain
        rule = load_corridor("jammu-srinagar")["closes_after"]
        nh44, lane = stretch(closes_after=rule), stretch()
        snowy = series(temperature_2m=[-1.0] * 50, snowfall=[0.5] * 50, rain=[0.0] * 50)       # 12 cm in a day
        wet = series(temperature_2m=[6.0] * 50, snowfall=[0.0] * 50, rain=[3.0] * 50)         # 72 mm in a day
        light = series(temperature_2m=[-1.0] * 50, snowfall=[0.1] * 50, rain=[0.0] * 50)      # 2.4 cm in a day
        def kinds(s, w, i=40):
            return {h["type"]: h["level"] for h in hz.assess_stretch(s, w, i, "4x4_chains")}
        self.assertEqual(kinds(nh44, snowy).get("likely_closed"), "red")      # shut for every vehicle
        self.assertEqual(kinds(nh44, wet).get("likely_closed"), "red")        # landslides
        self.assertNotIn("likely_closed", kinds(nh44, light))
        self.assertNotIn("likely_closed", kinds(lane, snowy))                 # other roads keep the general rules
        trip = plan_trip("Jammu", "Srinagar")
        self.assertTrue(all(s.closes_after for s in build_stretches(trip)))
        self.assertFalse(any(s.closes_after for s in build_stretches(plan_trip("Manali", "Keylong"))))

    def test_a_road_stays_risky_for_days_after_heavy_snow(self):
        # Jammu-Srinagar, Jan 2026: shut 24-26 Jan although the snow had stopped on the 24th
        hours = 120
        snow = [0.0] * hours
        for h in range(10, 30):
            snow[h] = 1.0          # 20 cm, then it stops
        s = series(hours, temperature_2m=[-3.0] * hours, dew_point_2m=[-10.0] * hours, rain=[0.0] * hours,
                   snowfall=snow, snow_depth=[0.0] * hours)
        types = lambda i, v="hatchback": {h["type"]: h["level"] for h in hz.assess_stretch(stretch(), s, i, v)}
        self.assertNotIn("snow", types(60))                 # a day after: no fresh snow any more...
        self.assertEqual(types(60)["snowed_in"], "yellow")   # ...but the road may still be being cleared
        self.assertNotIn("snowed_in", types(110))           # 3 days later: forgotten
        for h in range(30, 40):
            snow[h] = 1.5           # 35 cm in two days: red for 2WD, a caution for 4×4
        self.assertEqual(types(45)["snowed_in"], "red")
        self.assertEqual(types(45, "4x4")["snowed_in"], "yellow")

    def test_temperatures_are_corrected_near_stations_with_a_known_error(self):
        from barf import weather
        times = [f"2026-12-20T{h:02d}:00" for h in range(24)]
        def point_series():
            models = {m: {"time": times, "temperature_2m": [-5.0] * 24, "dew_point_2m": [-9.0] * 24}
                      for m in weather.MODELS}
            return {"time": times, "temperature_2m": [-5.0] * 24, "dew_point_2m": [-9.0] * 24, "models": models}
        shimla = {"lat": 31.10, "lon": 77.167, "elev": 2202}
        far = {"lat": 33.0, "lon": 76.0, "elev": 3000}
        a, b = weather.calibrate([shimla, far], [point_series(), point_series()])
        station = weather.nearest_station(shimla)[0]
        night = sum(station["night"].values()) / 3
        self.assertAlmostEqual(a["temperature_2m"][3], round(-5.0 - night, 2), places=1)   # models ran too cold at night
        self.assertGreater(a["temperature_2m"][3], -5.0)
        self.assertEqual(a["calibrated"]["station"], "Shimla")
        self.assertEqual(b["temperature_2m"][3], -5.0)                # nothing known there: unchanged
        self.assertNotIn("calibrated", b)

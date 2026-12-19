"""Watched trips: is the right thing said, at the right time, and otherwise nothing?

Run with:  cd backend && python -m unittest discover -s tests -v
"""
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

os.environ.setdefault("LOCAL_STORE_PATH", os.path.join(tempfile.mkdtemp(), "store.json"))
os.environ.pop("TABLE_NAME", None)
os.environ.pop("BEDROCK_MODEL_ID", None)

from barf import api, demo, samples, store, watch, weather  # noqa: E402
from barf.advisories import ranges_on_trip  # noqa: E402
from barf.news import read_headline  # noqa: E402
from barf.route import load_corridor  # noqa: E402

DAY = datetime(2026, 12, 20)
TEN = DAY + timedelta(hours=10)
NO_STORM, EARLY, LATER = (40, 50), (4, 9), (6, 11)
CLOSED = "Manali-Leh highway closed beyond Solang Nala after snowfall"
OPEN = "Manali-Leh highway reopened beyond Solang Nala"


class World:
    """A road whose forecast and headlines we control."""
    def __init__(self, storm=NO_STORM):
        self.storm, self.headlines, self.news_down, self.broken = storm, [], False, False

    def __call__(self, trip, stretches, planned, now):
        if self.broken:
            raise weather.WeatherError("Could not reach the weather service")
        points = [{"lat": s.lat, "lon": s.lon, "elev": s.elev} for s in stretches]
        items = []
        for title, published in self.headlines:
            item = {**read_headline(title, [load_corridor("manali-keylong")]), "id": title, "title": title,
                    "source": "news", "published": watch.iso(published)}
            items.append((item, ranges_on_trip(item, trip)))
        return samples.fetch(points, DAY.date(), self.storm), items, [], self.news_down


class AlertTests(unittest.TestCase):
    def setUp(self):
        self.world, self.now = World(), DAY - timedelta(hours=6)

    def start(self, storm=NO_STORM, vehicle="hatchback", departure=TEN):
        self.world.storm = storm
        self.trip = watch.begin({"from": "Manali", "to": "Keylong", "vehicle": vehicle,
                                 "departure": watch.iso(departure), "alerts": []}, self.now, self.world)

    def later(self, minutes=30):
        """Let time pass and check again. Returns the kind of alert sent, if any."""
        self.now += timedelta(minutes=minutes)
        a = watch.check(self.trip, self.now, self.world)
        self.last = a
        return a and a["kind"]

    def test_quiet_while_nothing_changes(self):
        self.start()
        self.assertEqual([self.later() for _ in range(10)], [None] * 10)
        self.assertEqual(self.trip["checks"], 11)

    def test_bad_news_is_sent_at_once_with_a_new_time_and_only_once(self):
        self.start()
        self.world.storm = EARLY
        self.assertEqual(self.later(), "unsafe")
        self.assertEqual(self.last["leave_at"], "2026-12-20T13:00")
        self.assertIn("13:00", self.last["body"])
        self.assertEqual([self.later() for _ in range(4)], [None] * 4)

    def test_good_news_waits_an_hour(self):
        self.start(EARLY)
        self.world.storm = NO_STORM
        self.assertIsNone(self.later())
        self.assertTrue(watch.public({**self.trip, "id": "x"})["improving"])
        self.assertIsNone(self.later())
        self.assertEqual(self.later(), "clear")

    def test_a_wobbling_forecast_does_not_send_people_back_and_forth(self):
        self.start(EARLY)
        sent = []
        for storm in [NO_STORM, EARLY] * 4:
            self.world.storm = storm
            sent.append(self.later())
        self.assertEqual(sent, [None] * 8)

    def test_safe_time_that_stops_working_is_replaced(self):
        self.start(EARLY)
        self.world.storm = LATER
        self.assertEqual(self.later(), "moved")
        self.assertGreater(self.last["leave_at"], "2026-12-20T13:00")

    def test_warns_when_the_safe_window_is_closing(self):
        self.start()
        self.world.storm = (14, 24)
        self.assertEqual(self.later(), "leave_by")
        self.assertEqual(self.last["title"], "Leave by 11:00")
        self.assertIsNone(self.later())

    def test_one_closure_is_one_alert_however_many_articles(self):
        self.start()
        self.world.headlines = [(CLOSED, self.now)]
        self.assertEqual(self.later(), "closure")
        self.world.headlines.append((CLOSED + ", say police", self.now))
        self.assertIsNone(self.later())

    def test_reopening_is_told_after_it_holds(self):
        self.start()
        self.world.headlines = [(CLOSED, self.now)]
        self.later()
        self.world.headlines.append((OPEN, self.now))
        self.assertEqual([self.later(), self.later(), self.later()], [None, None, "clear"])
        self.assertIn("reopened", self.last["body"])

    def test_a_closure_does_not_vanish_because_the_news_is_down(self):
        self.start()
        self.world.headlines = [(CLOSED, self.now)]
        self.later()
        self.world.headlines, self.world.news_down = [], True
        self.assertEqual([self.later() for _ in range(4)], [None] * 4)
        self.assertEqual(self.trip["told"]["state"], "stop")

    def test_a_closure_that_just_expires_is_not_called_reopened(self):
        self.start()
        self.world.headlines = [(CLOSED, self.now)]
        self.later()
        self.world.headlines = []
        self.assertEqual([self.later(), self.later(), self.later()], [None, None, "clear"])
        self.assertIn("Call 112", self.last["body"])

    def test_one_final_check_before_leaving(self):
        self.start()
        self.now = TEN - timedelta(minutes=120)
        self.assertEqual([self.later(), self.later(), self.later(), self.later(29)], [None, "reminder", None, None])

    def test_no_repeat_reminders_once_a_later_window_is_open(self):
        self.start(EARLY)
        self.now = DAY + timedelta(hours=11, minutes=30)
        self.assertEqual([self.later() for _ in range(7)], ["reminder"] + [None] * 6)

    def test_on_the_road_only_new_dangers_ahead_count_then_it_ends(self):
        self.start()
        self.now = TEN
        self.assertIsNone(self.later())
        self.assertEqual(self.trip["told"]["state"], "on_road")
        self.world.headlines = [(CLOSED, self.now)]
        self.assertEqual(self.later(), "closure")
        self.assertIsNone(self.later(180))
        self.assertEqual(self.trip["stage"], "done")

    def test_silence_is_never_passed_off_as_safe(self):
        self.start()
        self.world.broken = True
        self.assertIsNone(self.later(60))
        self.assertTrue(self.trip["error"])
        self.assertEqual(self.later(130), "blind")
        self.assertIsNone(self.later())            # said once, not every time
        self.world.broken = False
        self.assertIsNone(self.later())
        self.assertIsNone(self.trip["error"])

    def test_hours_without_a_forecast_are_not_called_safe(self):
        self.start(departure=DAY + timedelta(days=2, hours=10))    # the sample data ends that night
        self.assertTrue(all(t < "2026-12-23" for t in self.trip["told"]["safe"]))


class SavedTripTests(unittest.TestCase):
    """Through the API, with the network replaced by a made-up world."""
    def setUp(self):
        store._store = store.JsonFileStore(os.path.join(tempfile.mkdtemp(), "store.json"))
        self.world, self.now = World(), DAY - timedelta(hours=6)
        for p in (mock.patch.object(watch.begin, "__defaults__", (self.world,)),
                  mock.patch.object(watch.check, "__defaults__", (self.world,)),
                  mock.patch.object(api, "now_ist", lambda: self.now)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(setattr, store, "_store", None)

    def call(self, method, path, body=None, who="me"):
        return api.dispatch(method, path, body or {}, None, who)

    def save(self, who="me", **kw):
        return self.call("POST", "/watches", {"from": "Manali", "to": "Keylong", "vehicle": "hatchback",
                                              "departure": watch.iso(TEN), **kw}, who)

    def test_save_watch_switch_and_stop(self):
        status, trip = self.save()
        self.assertEqual((status, trip["state"], trip["alerts"][0]["kind"]), (201, "clear", "start"))
        self.world.storm, self.now = EARLY, self.now + timedelta(minutes=31)
        self.assertEqual(watch.run_due(self.now), {"checked": 1, "alerts": 1, "telegram": 0})
        self.assertEqual(watch.run_due(self.now)["checked"], 0)     # not due again yet
        [trip] = self.call("GET", "/watches")[1]["watches"]
        self.assertEqual((trip["state"], trip["alerts"][0]["kind"]), ("move", "unsafe"))
        _, trip = self.call("POST", f"/watches/{trip['id']}/move", {"departure": trip["leave_at"]})
        self.assertEqual((trip["state"], trip["departure"]), ("clear", "2026-12-20T13:00"))
        self.assertEqual(self.call("DELETE", f"/watches/{trip['id']}")[0], 204)
        self.assertEqual(self.call("GET", "/watches")[1]["watches"], [])

    def test_a_trip_on_another_road_is_watched_on_that_road(self):
        status, usual = self.save(**{"from": "Jammu", "to": "Srinagar"})
        status2, other = self.save(**{"from": "Jammu", "to": "Srinagar", "avoid": ["jammu-srinagar"]})
        self.assertEqual((status, status2), (201, 201))     # a different road is a different trip
        self.assertEqual(usual["avoid"], [])
        self.assertIn("Pir Ki Gali", other["road"])     # Mughal Road
        self.assertGreater(other["length_km"], usual["length_km"] + 50)
        self.assertEqual(self.save(**{"from": "Jammu", "to": "Srinagar", "avoid": "jammu-srinagar"})[0], 400)  # already

    def test_people_only_see_and_change_their_own_trips(self):
        _, trip = self.save()
        self.assertEqual(self.call("GET", "/watches", who="someone else")[1]["watches"], [])
        self.assertEqual(self.call("DELETE", f"/watches/{trip['id']}", who="someone else")[0], 400)
        self.assertEqual(self.call("GET", "/watches", who=None)[0], 400)
        self.assertNotIn("owner", trip)

    def test_bad_trips_are_refused(self):
        self.assertEqual(self.save(departure=watch.iso(self.now - timedelta(hours=1)))[0], 400)
        self.assertEqual(self.save(departure=watch.iso(self.now + timedelta(days=9)))[0], 400)
        self.assertEqual(self.save(departure="soon")[0], 400)
        self.assertEqual(self.save(vehicle="spaceship")[0], 400)
        self.assertEqual(self.save(to="Atlantis")[0], 400)
        self.save()
        self.assertEqual(self.save()[0], 400)      # already watching it

    def test_a_new_official_notice_makes_every_trip_due_at_once(self):
        self.save()
        self.now += timedelta(minutes=2)
        self.assertEqual(watch.run_due(self.now)["checked"], 0)
        self.call("POST", "/advisories", {"text": "Manali-Leh highway closed beyond Solang Nala"})
        self.assertEqual(watch.run_due(self.now)["checked"], 1)

    def test_a_trip_removed_during_a_check_stays_removed(self):
        _, trip = self.save()
        saved = store.get_store().get("watch", trip["id"])
        self.call("DELETE", f"/watches/{trip['id']}")
        self.assertFalse(store.get_store().update("watch", saved))
        self.assertEqual(self.call("GET", "/watches")[1]["watches"], [])


class DemoTests(unittest.TestCase):
    def test_the_storm_night_tells_the_whole_story(self):
        d = demo.play(datetime(2026, 12, 18, 15, 0))
        self.assertEqual([f["alert"]["kind"] for f in d["frames"] if f["alert"]],
                         ["leave_by", "unsafe", "closure", "window_open"])
        self.assertEqual(d["frames"][0]["trip"]["state"], "clear")


if __name__ == "__main__":
    unittest.main()

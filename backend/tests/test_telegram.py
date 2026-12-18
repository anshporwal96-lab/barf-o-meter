"""Telegram: connecting a chat, answering it, and sending each alert once, to the right person.

Run with:  cd backend && python -m unittest discover -s tests -v
"""
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

os.environ.setdefault("LOCAL_STORE_PATH", os.path.join(tempfile.mkdtemp(), "store.json"))
os.environ.pop("TABLE_NAME", None)

from barf import api, store, telegram, watch  # noqa: E402
from test_watch import DAY, EARLY, LATER, TEN, World  # noqa: E402

REAL_CALL = telegram._call


class FakeBot:
    """Stands in for the Telegram Bot API."""
    def __init__(self):
        self.updates, self.sent, self.fail, self.next_id = [], [], None, 1

    def __call__(self, method, **p):
        if method == "getMe":
            return {"username": "BarfTestBot"}
        if method == "getUpdates":
            return [u for u in self.updates if u["update_id"] >= p["offset"]]
        if method == "sendMessage":
            if self.fail:
                raise self.fail
            self.sent.append((p["chat_id"], p["text"]))
            return {}
        raise AssertionError(method)

    def write(self, chat_id, text, kind="private", name="Asha"):
        self.updates.append({"update_id": self.next_id, "message": {
            "text": text, "chat": {"id": chat_id, "type": kind}, "from": {"first_name": name}}})
        self.next_id += 1

    def to(self, chat_id):
        return [t for c, t in self.sent if c == chat_id]


class TelegramTests(unittest.TestCase):
    def setUp(self):
        store._store = store.JsonFileStore(os.path.join(tempfile.mkdtemp(), "store.json"))
        self.addCleanup(setattr, store, "_store", None)
        self.bot, self.world, self.now = FakeBot(), World(), DAY - timedelta(hours=6)
        telegram._state.update(synced=0.0, error=None, bot={}, demo={})
        for p in (mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "test-token"}),
                  mock.patch.object(telegram, "_call", self.bot),
                  mock.patch.object(watch.begin, "__defaults__", (self.world,)),
                  mock.patch.object(watch.check, "__defaults__", (self.world,)),
                  mock.patch.object(api, "now_ist", lambda: self.now)):
            p.start()
            self.addCleanup(p.stop)

    def call(self, method, path, body=None, who="me"):
        return api.dispatch(method, path, body or {}, None, who)

    def connect(self, who="me", chat=111):
        _, link = self.call("POST", "/telegram/link", who=who)
        self.assertTrue(link["url"].startswith("https://t.me/BarfTestBot?start="))
        self.bot.write(chat, "/start " + link["url"].rsplit("=", 1)[1])
        telegram.sync(self.now, force=True)

    def save_trip(self, who="me"):
        return self.call("POST", "/watches", {"from": "Manali", "to": "Keylong", "vehicle": "hatchback",
                                              "departure": watch.iso(TEN)}, who)[1]

    def storm_arrives(self):
        self.world.storm, self.now = EARLY, self.now + timedelta(minutes=31)
        return watch.run_due(self.now)

    def test_connect_with_the_link_and_get_alerts_once(self):
        self.assertFalse(self.call("GET", "/telegram")[1]["linked"])
        self.connect()
        self.assertEqual(self.call("GET", "/telegram")[1]["linked"]["name"], "Asha")
        self.assertIn("Connected, Asha", self.bot.to(111)[0])
        self.save_trip()
        self.assertEqual(len(self.bot.to(111)), 1)          # "we're watching" is not a message
        self.assertEqual(self.storm_arrives()["telegram"], 1)
        msg = self.bot.to(111)[-1]
        self.assertIn("<b>Don't leave at 10:00</b>", msg)
        self.assertIn("Manali → Keylong · Sun 10:00 · Hatchback", msg)
        self.now += timedelta(minutes=31)
        watch.run_due(self.now)
        self.assertEqual(len(self.bot.to(111)), 2)          # nothing new, nothing sent

    def test_a_link_works_once_and_only_for_a_while(self):
        _, link = self.call("POST", "/telegram/link")
        code = link["url"].rsplit("=", 1)[1]
        self.now += timedelta(minutes=telegram.LINK_MINUTES + 1)
        self.bot.write(111, f"/start {code}")
        telegram.sync(self.now, force=True)
        self.assertIn("expired", self.bot.to(111)[-1])
        self.assertFalse(self.call("GET", "/telegram")[1]["linked"])
        self.connect(chat=222)
        self.bot.write(333, self.bot.updates[-1]["message"]["text"])    # the same code, from someone else
        telegram.sync(self.now, force=True)
        self.assertNotIn("Connected", self.bot.to(333)[-1])

    def test_each_person_gets_only_their_own_alerts(self):
        self.connect("me", 111)
        self.connect("you", 222)
        self.save_trip("me")
        self.storm_arrives()
        self.assertEqual(len(self.bot.to(111)), 2)
        self.assertEqual(len(self.bot.to(222)), 1)          # just "Connected"

    def test_stop_in_the_chat_disconnects(self):
        self.connect()
        self.save_trip()
        self.bot.write(111, "/stop")
        telegram.sync(self.now, force=True)
        self.assertFalse(self.call("GET", "/telegram")[1]["linked"])
        self.storm_arrives()
        self.assertIn("Stopped", self.bot.to(111)[-1])

    def test_status_command_lists_trips(self):
        self.connect()
        self.save_trip()
        self.bot.write(111, "/status")
        telegram.sync(self.now, force=True)
        self.assertIn("Leave at 10:00 as planned", self.bot.to(111)[-1])

    def test_group_chats_are_ignored(self):
        self.bot.write(-500, "/status", kind="group")
        telegram.sync(self.now, force=True)
        self.assertEqual(self.bot.sent, [])

    def test_failed_sends_are_retried_and_blocking_the_bot_disconnects(self):
        self.connect()
        self.save_trip()
        self.bot.fail = telegram.TelegramError("Bad Gateway", 502)
        self.assertEqual(self.storm_arrives()["telegram"], 0)
        self.bot.fail = None
        self.now += timedelta(minutes=1)
        self.assertEqual(watch.run_due(self.now), {"checked": 0, "alerts": 0, "telegram": 1})
        self.bot.fail = telegram.TelegramError("Forbidden: bot was blocked by the user", 403)
        self.world.storm, self.now = LATER, self.now + timedelta(minutes=30)
        self.assertEqual(watch.run_due(self.now), {"checked": 1, "alerts": 1, "telegram": 0})
        self.assertFalse(self.call("GET", "/telegram")[1]["linked"])

    def test_alerts_from_before_connecting_are_not_sent_late(self):
        self.save_trip()
        self.storm_arrives()
        self.now += timedelta(minutes=1)
        self.connect()
        watch.run_due(self.now)
        self.assertEqual(len(self.bot.to(111)), 1)          # just "Connected"

    def test_headlines_cannot_inject_formatting(self):
        trip = {"from": "Manali", "to": "Keylong", "departure": watch.iso(TEN), "vehicle_label": "Hatchback"}
        alert = {"kind": "closure", "title": "Road <b>closed</b>", "body": "A & B <a href='x'>", "link": 'https://x.y/"z'}
        text = telegram.format_alert(trip, alert)
        self.assertIn("Road &lt;b&gt;closed&lt;/b&gt;", text)
        self.assertIn("A &amp; B &lt;a href='x'&gt;", text)
        self.assertIn('href="https://x.y/&quot;z"', text)

    def test_demo_messages_are_labelled_and_not_repeated(self):
        self.connect()
        self.call("POST", "/telegram/demo", {"n": 2})
        self.call("POST", "/telegram/demo", {"n": 2})
        self.assertEqual(len(self.bot.to(111)), 2)
        self.assertIn("Storm demo: made-up weather", self.bot.to(111)[-1])
        self.assertIn("Reported closed", self.bot.to(111)[-1])
        self.assertEqual(self.call("POST", "/telegram/demo", {"n": 99})[0], 502)

    def test_off_without_a_token(self):
        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": ""}):
            self.assertEqual(self.call("GET", "/telegram")[1], {"enabled": False})
            self.assertEqual(self.call("POST", "/telegram/link")[0], 400)

    def test_errors_never_show_the_token(self):
        with mock.patch.dict(os.environ, {"TELEGRAM_API_BASE": "http://127.0.0.1:9"}):   # nothing listens there
            with self.assertRaises(telegram.TelegramError) as e:
                REAL_CALL("getMe")
        self.assertNotIn("test-token", str(e.exception))
        self.assertIsNone(e.exception.__cause__)


if __name__ == "__main__":
    unittest.main()

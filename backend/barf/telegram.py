"""Messages on Telegram, so alerts reach your phone when the page is closed.

Set TELEGRAM_BOT_TOKEN (from @BotFather) to turn it on. No public web address is needed: instead of a
webhook, we ask Telegram for new messages to the bot (getUpdates) on every checker tick, and every few
seconds while someone is connecting. That works the same on a laptop and on AWS.

Connecting a chat:
  1. the page asks for a link code (random, single use, valid for LINK_MINUTES),
  2. the traveller opens t.me/<bot>?start=<code> and presses Start,
  3. the bot receives "/start <code>" and links that chat to the traveller's browser id.
In the chat, /status lists your watched trips and /stop disconnects. Blocking the bot disconnects too.

Each alert is sent once, and only if it happened after the chat was connected. A failed send is retried
on the next tick for SEND_WITHIN_H hours.
"""
import html
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta

from .store import get_store

LINK_MINUTES = 15
SEND_WITHIN_H = 3
SYNC_EVERY_S = 2          # at most this often, however many pages are waiting for a connection
DEMO_EVERY_S = 20         # the same demo message at most this often
QUIET = {"start", "switched"}
EMOJI = {
    "closure": "⛔", "no_window": "⛔", "unsafe": "🔴", "moved": "⏰", "leave_by": "⏰", "clear": "🟢",
    "window_open": "🟢", "sooner": "🟢", "ahead": "⚠️", "reminder": "🔔", "blind": "👁️",
}
FMT = "%Y-%m-%dT%H:%M"
HELP = ("Barf-o-Meter watches your mountain road trips and messages you here when your plan should change.\n\n"
        "To connect: open Barf-o-Meter, save a trip, tap <b>Connect Telegram</b>, and press Start from there.\n"
        "/status: your watched trips\n/stop: stop messages in this chat")

_sync_lock = threading.Lock()
_state = {"synced": 0.0, "error": None, "bot": {}, "demo": {}}


class TelegramError(Exception):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _token():
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


def enabled():
    return bool(_token())


def _call(method, **params):
    """One Bot API call. Errors never include the token or the request URL."""
    base = os.environ.get("TELEGRAM_API_BASE", "https://api.telegram.org").rstrip("/")
    req = urllib.request.Request(f"{base}/bot{_token()}/{method}", data=json.dumps(params).encode("utf-8"),
                                 headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            data = json.loads(e.read().decode("utf-8"))
        except Exception:
            raise TelegramError(f"Telegram error (HTTP {e.code})", e.code) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise TelegramError(f"Couldn't reach Telegram ({getattr(e, 'reason', e)})") from None
    if not data.get("ok"):
        raise TelegramError(data.get("description") or "Telegram error", data.get("error_code"))
    return data["result"]


def _iso(t):
    return t.strftime(FMT)


def _esc(text):
    """Text for Telegram's HTML mode, which only knows &lt; &gt; &amp; and &quot;."""
    return html.escape(str(text or ""), quote=False)


def _href(url):
    return html.escape(str(url or ""), quote=False).replace('"', "&quot;")


def _send(chat_id, text):
    return _call("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML",
                 link_preview_options={"is_disabled": True})


def _put(kind, item):
    store = get_store()
    if not store.update(kind, item):
        store.add(kind, item)


def bot_name():
    """The bot's @username, needed for the t.me link. Cached per token."""
    tok = _token()
    if tok not in _state["bot"]:
        _state["bot"] = {tok: _call("getMe")["username"]}
    return _state["bot"][tok]


# ---------- connecting a chat ----------

def status(watcher):
    if not enabled():
        return {"enabled": False}
    out = {"enabled": True, "bot": None, "linked": None, "error": _state["error"]}
    try:
        out["bot"] = bot_name()
    except TelegramError as e:
        out["error"] = f"Telegram didn't accept the bot token: {e}"
    chat = get_store().get("tgchat", watcher)
    if chat:
        out["linked"] = {"name": chat["name"], "since": chat["linked_at"]}
    return out


def start_link(watcher, now):
    if not enabled():
        raise TelegramError("Telegram isn't set up on this server")
    store = get_store()
    for old in store.list("tglink"):
        if old["expires"] < _iso(now) or old["watcher"] == watcher:
            store.delete("tglink", old["id"])
    code = secrets.token_urlsafe(12)
    expires = now + timedelta(minutes=LINK_MINUTES)
    store.add("tglink", {"id": code, "watcher": watcher, "expires": _iso(expires)})
    return {"url": f"https://t.me/{bot_name()}?start={code}", "expires": _iso(expires)}


def unlink(watcher):
    store = get_store()
    chat = store.get("tgchat", watcher)
    if chat:
        store.delete("tgchat", watcher)
        try:
            _send(chat["chat_id"], "Disconnected. You won't get Barf-o-Meter messages here any more.")
        except TelegramError:
            pass


def send_test(watcher):
    chat = get_store().get("tgchat", watcher)
    if not chat:
        raise TelegramError("Connect Telegram first")
    _send(chat["chat_id"], "👋 <b>Test from Barf-o-Meter</b>\nThis is where messages about your watched trips "
                           "will arrive. We stay quiet unless your plan should change.")


# ---------- messages to the bot ----------

def sync(now, force=False):
    """Read new messages to the bot and answer them. Safe to call often: it's rate-limited."""
    if not enabled():
        return 0
    with _sync_lock:
        if not force and time.time() - _state["synced"] < SYNC_EVERY_S:
            return 0
        _state["synced"] = time.time()
        store = get_store()
        saved = store.get("tgstate", "offset") or {"id": "offset", "value": 0}
        try:
            updates = _call("getUpdates", offset=saved["value"], timeout=0, allowed_updates=["message"])
            _state["error"] = None
        except TelegramError as e:
            _state["error"] = ("Another copy of this bot is reading its messages (a webhook, or the same token "
                               "running elsewhere). Use one bot per running copy." if e.code == 409
                               else f"Couldn't read the bot's messages: {e}")
            return 0
        if not updates:
            return 0
        # Remember how far we got before acting, so a crash can't answer the same message twice.
        _put("tgstate", {**saved, "value": max(u["update_id"] for u in updates) + 1})
        for u in updates:
            try:
                _handle(u.get("message") or {}, now)
            except TelegramError:
                pass    # e.g. they blocked the bot straight after writing to it
        return len(updates)


def _handle(msg, now):
    chat = msg.get("chat") or {}
    if chat.get("type") != "private":
        return      # never act on group chats
    text, chat_id = (msg.get("text") or "").strip(), chat["id"]
    store = get_store()
    command, _, arg = text.partition(" ")
    command = command.split("@")[0].lower()
    if command == "/start":
        link = store.get("tglink", arg.strip()) if arg.strip() else None
        if not link or link["expires"] < _iso(now):
            return _send(chat_id, ("That link has expired. " if link else "") + HELP)
        store.delete("tglink", link["id"])
        name = ((msg.get("from") or {}).get("first_name") or "you")[:40]
        _put("tgchat", {"id": link["watcher"], "chat_id": chat_id, "name": name, "linked_at": _iso(now)})
        return _send(chat_id, f"✅ <b>Connected, {_esc(name)}.</b>\nWe'll message you here when a watched trip's "
                              "plan should change, plus one final check before you leave.\n\n"
                              "/status: your watched trips\n/stop: stop messages")
    mine = [c for c in store.list("tgchat") if c["chat_id"] == chat_id]
    if command == "/stop":
        for c in mine:
            store.delete("tgchat", c["id"])
        return _send(chat_id, "Stopped. You won't get Barf-o-Meter messages here. Connect again from the page any time.")
    if command in ("/status", "/trips") and mine:
        from .watch import list_for    # here, to avoid a circular import
        trips = [w for c in mine for w in list_for(c["id"]) if w["stage"] == "active"]
        if not trips:
            return _send(chat_id, "You're not watching any trips right now.")
        lines = [f"<b>{_esc(w['from'])} → {_esc(w['to'])}</b> · {datetime.fromisoformat(w['departure']):%a %H:%M}\n"
                 f"{_esc(w['headline'])}. {_esc(w['detail'])}" for w in trips]
        return _send(chat_id, "\n\n".join(lines))
    return _send(chat_id, HELP)


# ---------- alerts ----------

def format_alert(watch, alert, demo=False):
    when = datetime.fromisoformat(watch["departure"])
    lines = [f"{EMOJI.get(alert['kind'], '🔔')} <b>{_esc(alert['title'])}</b>",
             f"{_esc(watch['from'])} → {_esc(watch['to'])} · {when:%a %H:%M} · {_esc(watch.get('vehicle_label', ''))}",
             "", _esc(alert["body"])]
    if alert.get("link"):
        lines.append(f'<a href="{_href(alert["link"])}">{_esc(alert.get("publisher") or "Read the report")}</a>')
    app = os.environ.get("APP_URL", "").strip()
    if app.startswith("https://") or app.startswith("http://"):
        lines.append(f'<a href="{_href(app)}">Open Barf-o-Meter</a>')
    if demo:
        lines.insert(0, "🧪 <i>Storm demo: made-up weather</i>")
    return "\n".join(lines)


def _pending(watch, chat, now):
    oldest = _iso(now - timedelta(hours=SEND_WITHIN_H))
    return [a for a in reversed(watch.get("alerts", []))       # oldest first
            if a["kind"] not in QUIET and not a.get("telegram") and a["at"] >= max(chat["linked_at"], oldest)]


def deliver(watch, now):
    """Send the watch's new alerts to its owner's Telegram chat. Marks them sent; the caller saves the watch."""
    if not enabled():
        return 0
    chat = get_store().get("tgchat", watch["owner"])
    if not chat:
        return 0
    from .vehicles import get as vehicle
    sent = 0
    for alert in _pending(watch, chat, now):
        try:
            _send(chat["chat_id"], format_alert({**watch, "vehicle_label": vehicle(watch["vehicle"])["label"]}, alert))
        except TelegramError as e:
            if e.code == 403:                    # they blocked the bot: that's a "stop"
                get_store().delete("tgchat", watch["owner"])
            break                                # anything else: try again on the next tick
        alert["telegram"] = "sent"
        sent += 1
    return sent


def has_pending(watch, now):
    chat = enabled() and get_store().get("tgchat", watch["owner"])
    return bool(chat and _pending(watch, chat, now))


def send_demo(watcher, n, now):
    """One of the storm demo's messages, clearly labelled, to your own chat while the demo plays."""
    from . import demo
    chat = get_store().get("tgchat", watcher)
    if not chat:
        raise TelegramError("Connect Telegram first")
    played = demo.play(now)
    alerts = [f for f in played["frames"] if f["alert"]]
    if not isinstance(n, int) or not 0 <= n < len(alerts):
        raise TelegramError("No such demo message")
    last = _state["demo"].get((watcher, n), 0)
    if time.time() - last < DEMO_EVERY_S:
        return
    _state["demo"][(watcher, n)] = time.time()
    trip = {**demo.TRIP, "departure": played["planned"], "vehicle_label": "Hatchback"}
    _send(chat["chat_id"], format_alert(trip, alerts[n]["alert"], demo=True))

"""Watched trips: save a trip once, and hear from us only when the plan needs to change.

Every CHECK_EVERY_MIN minutes each watched trip is assessed again and compared with what the
traveller was last *told* (not with the previous check). An alert is sent only if the answer changed:

  closure      the road is newly reported closed, or 4×4 only and you don't have one
  unsafe       your departure time was fine, and now it isn't
  moved        the safe time we gave you no longer works, here is the new one
  no_window    there is no safe time left to leave
  leave_by     your time still works, but the safe window is closing soon after it
  clear        your own departure time is fine again
  window_open  there was no safe time, and now there is
  sooner       a safe time closer to the one you wanted has opened up
  ahead        you're on the road and something new and dangerous is in front of you
  reminder     one final check about an hour before you leave
  blind        we haven't been able to check for hours, so don't read silence as "safe"

Bad news goes out straight away. Good news must hold for GOOD_NEWS_HOLD_MIN first, so a forecast that
wobbles around a threshold doesn't send people back and forth.
"""
import threading
import uuid
from datetime import datetime, timedelta

from . import news, telegram, vehicles, weather
from .advisories import ranges_on_trip, seasonal_advisories
from .assess import assess_trip, group_issues, trip_stats
from .route import build_stretches, plan_trip
from .store import get_store

CHECK_EVERY_MIN = 30
RETRY_MIN = 10
GOOD_NEWS_HOLD_MIN = 60
REMIND_MIN = 75
BLIND_AFTER_MIN = 180
EARLIER_H, LATER_H = 12, 24      # how far either side of the planned time we look for a safe one
REPORTS_WITHIN_H = 6             # traveller reports fade in ~6 h, so they say nothing about tomorrow
MAX_DAYS_AHEAD = 5
MAX_ACTIVE = 8                   # per traveller, to stay inside the free weather limits
KEEP_ALERTS = 40

CLEAR, MOVE, STOP, ON_ROAD, DONE = "clear", "move", "stop", "on_road", "done"
RANK = {CLEAR: 0, MOVE: 1, STOP: 2}
FMT = "%Y-%m-%dT%H:%M"

_locks, _locks_guard = {}, threading.Lock()


class WatchError(ValueError):
    pass


def iso(t):
    return t.strftime(FMT)


def at(text):
    return datetime.fromisoformat(text)


def _clock(text):
    return f"{at(text):%H:%M}"


def _day_clock(text):
    return f"{at(text):%a %H:%M}"


# ---------- 1. look at the road ----------

def _safe(results):
    """No red or closed stretch, and a forecast for all of it. No data is not the same as safe."""
    return all(r["rating"] in ("green", "yellow") and not any(h["type"] == "data" for h in r["hazards"])
               for r in results)


def _brief(issue):
    return {k: issue.get(k) for k in ("type", "level", "title", "from", "to", "km_from", "km_to", "summary",
                                      "advice", "link", "publisher")}


def _reds(results, vehicle):
    return [_brief(i) for i in group_issues(results, vehicle) if i["level"] in ("red", "closed")]


def _window(times, safe, t):
    """The unbroken run of safe departure times around t."""
    i = j = times.index(t)
    while i > 0 and times[i - 1] in safe:
        i -= 1
    while j < len(times) - 1 and times[j + 1] in safe:
        j += 1
    return i, j


def look(trip, stretches, wx, vehicle, advisories, reports, planned, now, on_road=False):
    """What the road looks like right now for this trip: a snapshot we can compare with later ones."""
    def rate(t):
        return assess_trip(trip, stretches, wx, t, vehicle, advisories, reports, now)

    times = []
    if not on_road:
        for h in range(-EARLIER_H, LATER_H + 1):
            t = planned + timedelta(hours=h)
            # an earlier start needs an hour's notice to be any use
            if t >= now + timedelta(hours=1 if h < 0 else 0):
                times.append(t)
    rated = {t: rate(t) for t in times}
    safe = {t for t in times if _safe(rated[t])}

    leave_at, window, after = None, None, []
    if on_road:
        state, ref = ON_ROAD, planned
    elif planned in safe:
        state, ref, leave_at = CLEAR, planned, planned
    else:
        ref = planned if planned in rated else (times[0] if times else planned)
        if safe:      # the closest safe time to the one they wanted; later wins a tie
            leave_at = min(safe, key=lambda t: (abs(t - planned), t < planned))
        state = MOVE if leave_at else STOP
    if leave_at:
        i, j = _window(times, safe, leave_at)
        window = [iso(times[i]), iso(times[j])]
        if j + 1 < len(times):
            after = _reds(rated[times[j + 1]], vehicle)

    results = rated.get(ref) or rate(ref)
    issues = group_issues(results, vehicle)
    if on_road:       # what's behind you no longer matters
        issues = [i for i in issues if i["eta_to"] >= iso(now)]
    reds = [_brief(i) for i in issues if i["level"] in ("red", "closed")]
    return {
        "state": state,
        "planned": iso(planned),
        "leave_at": iso(leave_at) if leave_at else None,
        "window": window,
        "window_told": window[1] if window else None,
        "search_end": iso(planned + timedelta(hours=LATER_H)),
        "safe": [iso(t) for t in times if t in safe],
        "next_slot": iso(times[0]) if times else None,
        "reds": reds,
        "after_window": after,
        "cautions": [_brief(i) for i in issues if i["level"] == "yellow"],
        "closures": [r for r in reds if r["type"] in ("news", "official")],
        "reopened": next((_brief(i) for i in issues if i["level"] == "green" and i["type"] == "news"), None),
        "ratings": [r["rating"] for r in results],
        "drive_minutes": trip_stats(results, vehicle)["drive_minutes"],
        # door to door, with any overnight stop: the last stretch's arrival time is when the trip ends
        "trip_minutes": round((at(results[-1]["eta"]) - planned).total_seconds() / 60) if results else 0,
    }


# ---------- 2. say it in words ----------

def _join(words):
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _why(reds):
    """'fresh snow on the road and whiteout (Solang Nala → Keylong)'"""
    hazards = [r for r in reds if r["type"] not in ("news", "official")] or reds
    if not hazards:
        return "dangerous conditions"
    names = list(dict.fromkeys(r["title"][0].lower() + r["title"][1:] for r in hazards))[:3]
    first, last = min(hazards, key=lambda r: r["km_from"]), max(hazards, key=lambda r: r["km_to"])
    return f"{_join(names)} ({first['from']} → {last['to']})"


def _what_now(snap):
    if snap["state"] == MOVE:
        return f"New safe time: {_day_clock(snap['leave_at'])}."
    if snap["state"] == STOP:
        return f"No safe time up to {_day_clock(snap['search_end'])}. We'll tell you when one opens."
    return ""


def status_text(snap):
    """(headline, detail) for the trip card."""
    planned = _clock(snap["planned"])
    if snap["state"] == CLEAR:
        a, b = snap["window"]
        head = f"Leave at {planned} as planned"
        when = f"any time from {_day_clock(a)} to {_day_clock(b)}" if a != b else f"only around {_day_clock(a)}"
        detail = f"No dangerous stretches. Safe to leave {when}."
        if snap["cautions"]:
            detail += f" Take care: {_why(snap['cautions'])}."
        return head, detail
    if snap["state"] == MOVE:
        return f"Leave at {_day_clock(snap['leave_at'])}, not {planned}", f"At {planned}: {_why(snap['reds'])}."
    if snap["state"] == STOP:
        closed = snap["closures"]
        why = f"{closed[0]['title']} ({closed[0]['from']} → {closed[0]['to']})" if closed else _why(snap["reds"])
        return "Don't go yet", f"{why[0].upper() + why[1:]}. No safe time up to {_day_clock(snap['search_end'])}."
    if snap["state"] == ON_ROAD:
        if snap["reds"]:
            return "Take care ahead", f"{_why(snap['reds'])[0].upper() + _why(snap['reds'])[1:]}."
        return "Drive safe", "Nothing dangerous ahead of you that we know of. We're still watching."
    return "Trip finished", "We've stopped watching this one."


def _alert(kind, level, title, body, now, **extra):
    return {"id": uuid.uuid4().hex[:12], "at": iso(now), "kind": kind, "level": level,
            "title": title, "body": body.strip(), **{k: v for k, v in extra.items() if v}}


# ---------- 3. decide whether it's worth a message ----------

def _new_closures(told, snap):
    """Closures the traveller hasn't been told about. A second article on the same stretch isn't new."""
    def known(c):
        return any(o["title"] == c["title"] and o["km_from"] < c["km_to"] and o["km_to"] > c["km_from"]
                   for o in told["closures"])
    return [c for c in snap["closures"] if not known(c)]


def _bad_news(told, snap, now):
    fresh = _new_closures(told, snap)
    if fresh:
        c = fresh[0]
        return _alert("closure", "danger", f"{c['title']}: {c['from']} → {c['to']}",
                      f"“{c['summary']}” {_what_now(snap)}", now,
                      link=c["link"], publisher=c["publisher"], leave_at=snap["leave_at"])

    if snap["state"] == ON_ROAD:
        known = {r["type"] for r in told["reds"]}
        new = [r for r in snap["reds"] if r["type"] not in known]
        if new:
            r = new[0]
            return _alert("ahead", "danger", f"Ahead of you: {r['title'][0].lower() + r['title'][1:]}",
                          f"{r['from']} → {r['to']}. {r['summary']}. {r['advice']}", now)
        return None

    planned = _clock(snap["planned"])
    if RANK[snap["state"]] > RANK[told["state"]]:
        if snap["state"] == MOVE:
            return _alert("unsafe", "danger", f"Don't leave at {planned}",
                          f"Now expecting {_why(snap['reds'])}. {_what_now(snap)}", now, leave_at=snap["leave_at"])
        return _alert("no_window", "danger", "Don't go: no safe time to leave",
                      f"Now expecting {_why(snap['reds'])}. {_what_now(snap)}", now)

    if snap["state"] == told["state"] == MOVE and not _still_works(told, snap, now):
        old = told["leave_at"]
        why = (f"The {_day_clock(old)} window has passed." if at(old) < now
               else f"{_day_clock(old)} no longer works.")
        return _alert("moved", "warn", f"Safe time moved to {_day_clock(snap['leave_at'])}",
                      f"{why} {planned} is still not safe: {_why(snap['reds'])}.", now, leave_at=snap["leave_at"])

    if snap["state"] == told["state"] == CLEAR:
        end = at(snap["window"][1])
        spare, lost = end - at(snap["planned"]), at(told["window_told"]) - end
        hour = timedelta(hours=1)
        if (spare <= 3 * hour and lost >= 2 * hour) or (spare <= hour and lost >= hour):
            by = "now" if spare <= timedelta(0) else _clock(snap["window"][1])
            title = f"Don't leave later than {planned}" if by == "now" else f"Leave by {by}"
            return _alert("leave_by", "warn", title,
                          f"Your {planned} start still works, but the safe window is closing sooner than expected. "
                          f"After that: {_why(snap['after_window'])}.", now)
    return None


def _still_works(told, snap, now):
    """Is the safe time we gave them still good (or, if it has just passed, is that window still open)?"""
    if told["leave_at"] in snap["safe"]:
        return True
    return at(told["leave_at"]) <= now and snap["next_slot"] in snap["safe"]


def _good_news(told, snap, now):
    if snap["state"] == ON_ROAD:
        return None
    if told["closures"] and not snap["closures"]:
        if snap["reopened"]:
            why = f"“{snap['reopened']['summary']}”"
        else:
            why = "No new closure reports in the last 24 hours. Call 112 or 1077 to confirm before you set off."
        extra = {"link": (snap["reopened"] or {}).get("link"), "publisher": (snap["reopened"] or {}).get("publisher")}
    else:
        why, extra = "Conditions have improved and held for an hour.", {}
    planned = _clock(snap["planned"])
    if RANK[snap["state"]] < RANK[told["state"]]:
        if snap["state"] == CLEAR:
            return _alert("clear", "good", f"{planned} is safe again", f"{why} You can leave as planned.", now, **extra)
        return _alert("window_open", "good", f"Safe to leave from {_day_clock(snap['leave_at'])}", why, now,
                      leave_at=snap["leave_at"], **extra)
    if snap["state"] == told["state"] == MOVE and told["leave_at"] in snap["safe"]:
        wanted = at(snap["planned"])
        if abs(at(snap["leave_at"]) - wanted) < abs(at(told["leave_at"]) - wanted):
            return _alert("sooner", "good", f"You can now leave at {_day_clock(snap['leave_at'])}",
                          f"That's closer to your {planned} plan than {_day_clock(told['leave_at'])}. "
                          "It has held for an hour.", now, leave_at=snap["leave_at"])
    return None


def _refresh(told, snap):
    """Same answer as before: take the new details, but keep comparing with the window they were told about."""
    if told["state"] == snap["state"] == CLEAR:
        return {**snap, "window_told": max(told["window_told"], snap["window"][1])}
    return snap


def apply(watch, snap, now, news_down=False):
    """Compare a new snapshot with what the traveller was told. Updates the watch; returns the alert, if any."""
    told = watch["told"]
    watch["checks"] = watch.get("checks", 0) + 1
    watch["checked_at"] = iso(now)
    watch["next_check_at"] = iso(now + timedelta(minutes=CHECK_EVERY_MIN))
    watch["error"], watch["blind"] = None, False

    alert = _bad_news(told, snap, now)
    if alert:
        watch["told"], watch["good_since"] = snap, None
    else:
        good = _good_news(told, snap, now)
        if good and news_down and told["closures"]:
            good = None      # the closure only "went away" because we couldn't read the news
        elif good:
            since = at(watch["good_since"]) if watch.get("good_since") else now
            watch["good_since"] = iso(since)
            if now - since >= timedelta(minutes=GOOD_NEWS_HOLD_MIN):
                alert = good
                watch["told"], watch["good_since"] = snap, None
            # else: looks better, wait and see if it holds
        else:
            if told["leave_at"] and at(told["leave_at"]) <= now:
                watch["reminded_for"] = snap["leave_at"]   # same window, already open: no new reminder
            watch["told"], watch["good_since"] = _refresh(told, snap), None

    leave_at = watch["told"]["leave_at"]
    if not alert and leave_at in snap["safe"] and watch.get("reminded_for") != leave_at:
        if timedelta(0) <= at(leave_at) - now <= timedelta(minutes=REMIND_MIN):
            care = watch["told"]["cautions"] if watch["told"]["state"] == CLEAR else []
            alert = _alert("reminder", "good", f"Final check: {_clock(leave_at)} still looks safe",
                           (f"Take care: {_why(care)}. " if care else "")
                           + "Full tank, warm layers and a charged phone before you set off.", now, leave_at=leave_at)
    if alert:
        if leave_at and at(leave_at) - now <= timedelta(minutes=REMIND_MIN):
            watch["reminded_for"] = leave_at      # they've just heard from us: no separate reminder
        _log(watch, alert)
    return alert


def _log(watch, alert):
    watch["alerts"] = ([alert] + watch.get("alerts", []))[:KEEP_ALERTS]


# ---------- 4. check a watched trip ----------

def live_world(trip, stretches, planned, now):
    """Everything we know right now: forecast, road news, official notices, traveller reports."""
    points = [{"lat": s.lat, "lon": s.lon, "elev": s.elev} for s in stretches]
    last_arrival = planned + timedelta(hours=LATER_H + 8)
    days = (last_arrival.date() - now.date()).days + 1
    wx = weather.fetch_forecast(points, days)
    store = get_store()
    advisories = [(a, ranges_on_trip(a, trip)) for a in store.list("advisory")]
    headlines = news.for_trip(trip, now)
    advisories += [(n, n["ranges"]) for n in headlines["items"] if n["active"]]
    advisories += seasonal_advisories(trip, planned.date(), headlines["items"])
    reports = store.list("report") if planned - now <= timedelta(hours=REPORTS_WITHIN_H) else []
    return wx, [(a, r) for a, r in advisories if r], reports, bool(headlines["errors"])


def _trip(watch):
    """The road they chose: the usual one, or another one picked from "Safer options" (kept as roads to avoid)."""
    return plan_trip(watch["from"], watch["to"], avoid=set(watch.get("avoid") or ()))


def begin(watch, now, world=live_world):
    """First look at a new trip (or one moved to another time): this is what they've been told so far."""
    trip = _trip(watch)
    stretches = build_stretches(trip)
    planned = at(watch["departure"])
    wx, advisories, reports, _ = world(trip, stretches, planned, now)
    snap = look(trip, stretches, wx, vehicles.get(watch["vehicle"]), advisories, reports, planned, now)
    watch.update(told=snap, stage="active", good_since=None, error=None, blind=False, reminded_for=None,
                 checks=watch.get("checks", 0) + 1, checked_at=iso(now),
                 next_check_at=iso(now + timedelta(minutes=CHECK_EVERY_MIN)), length_km=trip["length_km"])
    if snap["leave_at"] and at(snap["leave_at"]) - now <= timedelta(minutes=REMIND_MIN):
        watch["reminded_for"] = snap["leave_at"]
    return watch


def check(watch, now, world=live_world):
    """Check a trip again. Updates the watch in place and returns the alert, if the answer changed."""
    planned, told = at(watch["departure"]), watch["told"]
    left = told["state"] in (CLEAR, ON_ROAD) and now > planned
    ends = planned + (timedelta(minutes=told.get("trip_minutes") or told["drive_minutes"]) + timedelta(minutes=30)
                      if left else timedelta(hours=LATER_H))
    if now > ends:
        watch.update(stage=DONE, told={**told, "state": DONE}, good_since=None, checked_at=iso(now), next_check_at=None)
        return None
    trip = _trip(watch)
    stretches = build_stretches(trip)
    try:
        wx, advisories, reports, news_down = world(trip, stretches, planned, now)
    except weather.WeatherError as e:
        watch["error"] = str(e)
        watch["next_check_at"] = iso(now + timedelta(minutes=RETRY_MIN))
        if not watch.get("blind") and now - at(watch["checked_at"]) >= timedelta(minutes=BLIND_AFTER_MIN):
            watch["blind"] = True
            alert = _alert("blind", "warn", "We can't check your road right now",
                           f"The last good check was {_day_clock(watch['checked_at'])}. Don't read our silence as "
                           "“safe”: call the police control room (112) before you set off.", now)
            _log(watch, alert)
            return alert
        return None
    snap = look(trip, stretches, wx, vehicles.get(watch["vehicle"]), advisories, reports, planned, now, on_road=left)
    return apply(watch, snap, now, news_down)


# ---------- 5. saved trips ----------

def _lock(watch_id):
    with _locks_guard:
        return _locks.setdefault(watch_id, threading.Lock())


def _departure(text, now):
    try:
        t = datetime.fromisoformat(text or "").replace(tzinfo=None, second=0, microsecond=0)
    except (TypeError, ValueError):
        raise WatchError("departure must look like 2026-12-18T07:00")
    if t <= now:
        raise WatchError("Pick a departure time in the future, so there's something to watch")
    if t > now + timedelta(days=MAX_DAYS_AHEAD):
        raise WatchError(f"Mountain forecasts aren't reliable more than {MAX_DAYS_AHEAD} days ahead. "
                         "Save the trip closer to the day")
    return t


def _mine(owner, watch_id):
    w = get_store().get("watch", watch_id)
    if not w or w["owner"] != owner:
        raise WatchError("That trip isn't being watched any more")
    return w


def create(owner, body, now):
    departure = _departure(body.get("departure"), now)
    vehicle = body.get("vehicle") or vehicles.DEFAULT
    if vehicle not in vehicles.VEHICLES:
        raise WatchError(f"vehicle must be one of {', '.join(vehicles.VEHICLES)}")
    avoid = body.get("avoid") or []
    if isinstance(avoid, str):
        avoid = [a for a in avoid.split(",") if a]
    avoid = sorted(set(avoid))
    active = [w for w in get_store().list("watch") if w["owner"] == owner and w["stage"] == "active"]
    if any((w["from"], w["to"], w["departure"], w["vehicle"], sorted(w.get("avoid") or [])) ==
           (body.get("from"), body.get("to"), iso(departure), vehicle, avoid) for w in active):
        raise WatchError("You're already watching this trip")
    if len(active) >= MAX_ACTIVE:
        raise WatchError(f"You can watch {MAX_ACTIVE} trips at a time. Stop watching one first")
    trip = plan_trip(body.get("from"), body.get("to"), avoid=set(avoid))
    watch = begin({"owner": owner, "from": trip["from"], "to": trip["to"], "vehicle": vehicle, "avoid": avoid,
                   "road": trip["name"], "departure": iso(departure), "created_at": iso(now), "alerts": []}, now)
    head, detail = status_text(watch["told"])
    _log(watch, _alert("start", "info", "We're watching this trip", f"Right now: {head}. {detail}", now))
    return public(get_store().add("watch", watch))


def move(owner, watch_id, body, now):
    """The traveller takes a new departure time."""
    with _lock(watch_id):
        watch = _mine(owner, watch_id)
        watch["departure"] = iso(_departure(body.get("departure"), now))
        begin(watch, now)
        head, detail = status_text(watch["told"])
        _log(watch, _alert("switched", "info", f"Plan changed to {_day_clock(watch['departure'])}",
                           f"Right now: {head}. {detail}", now))
        get_store().update("watch", watch)
    return public(watch)


def _tell(watch, now):
    """Send new alerts to the traveller's phone. A failure never stops the checking."""
    try:
        return telegram.deliver(watch, now)
    except Exception as e:
        print(f"Telegram delivery failed: {e}")
        return 0


def check_now(owner, watch_id, now):
    with _lock(watch_id):
        watch = _mine(owner, watch_id)
        if watch["stage"] == "active":
            check(watch, now)
            _tell(watch, now)
            get_store().update("watch", watch)
    return public(watch)


def remove(owner, watch_id):
    _mine(owner, watch_id)
    get_store().delete("watch", watch_id)


def list_for(owner):
    mine = [w for w in get_store().list("watch") if w["owner"] == owner]
    mine.sort(key=lambda w: (w["stage"] == DONE, w["departure"]))
    return [public(w) for w in mine]


def make_all_due(now):
    """Something changed on the roads (e.g. a new official notice): check every trip at the next tick."""
    store = get_store()
    for w in store.list("watch"):
        if w["stage"] == "active":
            with _lock(w["id"]):
                w = store.get("watch", w["id"])
                if w:
                    w["next_check_at"] = iso(now)
                    store.update("watch", w)


def run_due(now):
    """Check every trip whose turn it is, and send any messages still waiting to go out.

    Called on a timer: a thread locally, EventBridge on AWS.
    """
    store, sent, checked, phoned = get_store(), 0, 0, 0
    for w in store.list("watch"):
        due = w["stage"] == "active" and (w["next_check_at"] or "") <= iso(now)
        if not due and not telegram.has_pending(w, now):
            continue
        with _lock(w["id"]):
            w = store.get("watch", w["id"])     # it may have been moved or removed meanwhile
            if not w:
                continue
            if due and w["stage"] == "active":
                try:
                    sent += bool(check(w, now))
                    checked += 1
                except Exception as e:          # one broken trip must not stop the others
                    w["error"] = f"Check failed: {e}"[:200]
                    w["next_check_at"] = iso(now + timedelta(minutes=RETRY_MIN))
            phoned += _tell(w, now)
            store.update("watch", w)
    return {"checked": checked, "alerts": sent, "telegram": phoned}


def public(watch):
    told = watch["told"]
    head, detail = status_text(told)
    v = vehicles.get(watch["vehicle"])
    return {
        **{k: watch.get(k) for k in ("id", "from", "to", "vehicle", "departure", "created_at", "stage", "checks",
                                     "checked_at", "next_check_at", "error", "length_km", "avoid", "road")},
        "vehicle_label": v["label"], "state": told["state"], "headline": head, "detail": detail,
        "leave_at": told["leave_at"], "window": told["window"], "ratings": told["ratings"],
        "drive_minutes": told["drive_minutes"], "improving": bool(watch.get("good_since")),
        "alerts": watch.get("alerts", []),
    }

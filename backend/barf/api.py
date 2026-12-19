"""HTTP API. The same code runs on AWS Lambda (handler) and locally (scripts/dev_server.py).

Watched trips (the browser sends a random id in the x-watcher header, so people only see their own):
  GET    /watches                    your saved trips, each with its current answer and alerts
  POST   /watches                    {from, to, departure, vehicle}: start watching a trip
  POST   /watches/{id}/check         check it now
  POST   /watches/{id}/move          {departure}: take a new departure time
  DELETE /watches/{id}               stop watching
  GET    /demo                       a made-up storm night played through the real alert logic

Telegram (only when TELEGRAM_BOT_TOKEN is set):
  GET    /telegram                   is it set up, and is this browser connected (also reads new bot messages)
  POST   /telegram/link              a one-time t.me link to connect a chat
  POST   /telegram/test              send a test message
  POST   /telegram/demo              {n}: send the storm demo's n-th message, labelled as a demo
  DELETE /telegram                   disconnect

Roads and one-off checks:
  GET  /places                       every town, grouped into connected road networks
  GET  /vehicles                     vehicle types and their tips
  GET  /trip?from=&to=               the road between two towns, split into stretches
  GET  /route                        the default trip (Manali → Keylong)
  POST /assess                       {from, to, departure, vehicle, data: forecast|replay|sample, replay_date?, avoid?}
  POST /alternatives                 the same body + kinds: [roads, places]: other roads and nearby safer places
  GET  /news?from=&to=&refresh=1     road-status updates read automatically from news headlines
  GET  /advisories                   POST /advisories {text, valid_until?}      DELETE /advisories/{id}
                                     (adding or removing a notice needs the x-admin-key header on AWS)
  GET  /reports                      POST /reports {place, kind, note?}  (at most 3 an hour from one browser)
"""
import base64
import hashlib
import hmac
import json
import os
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from . import alternatives, demo, news, samples, telegram, vehicles, watch, weather
from .advisories import confirm_reports, parse_advisory, ranges_on_trip, seasonal_advisories
from .assess import verdict
from .route import DEFAULT_FROM, DEFAULT_TO, NoRoute, build_stretches, load_corridor, place_km, places, plan_trip
from .store import get_store

IST = timezone(timedelta(hours=5, minutes=30))
REPORT_KINDS = ["snow", "ice", "blocked", "clear", "other"]
REPORTS_PER_HOUR = 3               # from one browser
REPORT_KEEP_S = 12 * 3600          # reports fade within ~6 hours; DynamoDB deletes them after 12
NOTICE_KEEP_S = 30 * 86400         # notices with no end date are deleted after 30 days
PAST_GRACE_MIN = 60                # "leave now" on a page left open for a while still works
DATA_LABELS = {
    "forecast": "Live forecast (Open-Meteo)",
    "replay": "Replay of real past weather (Open-Meteo archive)",
    "sample": "SAMPLE scenario: synthetic storm data for demo only",
}
PROFILE_POINTS = 160   # elevation profile points sent to the page


class BadRequest(Exception):
    pass


class Forbidden(Exception):
    pass


def _admin_ok(key):
    """Official notices override the forecast for everyone, so on AWS only someone with the admin key may add or
    remove them. Locally (no ADMIN_KEY and not on Lambda) anyone may, so the app still runs with no setup."""
    expected = os.environ.get("ADMIN_KEY", "")
    if expected:
        return bool(key) and hmac.compare_digest(key.encode(), expected.encode())
    return not os.environ.get("AWS_LAMBDA_FUNCTION_NAME")


def _reporter(watcher):
    """Who sent a report, as a one-way hash of the browser's random id (never shown)."""
    return hashlib.sha256(("report:" + watcher).encode()).hexdigest()[:16]


def now_ist():
    return datetime.now(IST).replace(tzinfo=None, second=0, microsecond=0)


def _trip(params):
    avoid = params.get("avoid") or []
    if isinstance(avoid, str):
        avoid = [a for a in avoid.split(",") if a]
    try:
        return plan_trip(params.get("from") or DEFAULT_FROM, params.get("to") or DEFAULT_TO, avoid=set(avoid))
    except NoRoute as e:
        raise BadRequest(str(e))


def _trip_payload(trip, stretches):
    path = trip["path"]
    step = max(1, len(path) // PROFILE_POINTS)
    profile = [[p[2], p[3]] for p in path[::step]]
    if profile[-1][0] != path[-1][2]:
        profile.append([path[-1][2], path[-1][3]])
    return {"id": trip["id"], "name": trip["name"], "from": trip["from"], "to": trip["to"], "via": trip["via"],
            "region": trip["region"], "note": trip["note"], "source": trip["source"],
            "length_km": trip["length_km"], "waypoints": trip["waypoints"], "tunnels": trip["tunnels"],
            "profile": profile, "stretches": [s.to_dict() for s in stretches]}


def _vehicle(vid):
    try:
        return vehicles.get(vid or vehicles.DEFAULT)
    except KeyError:
        raise BadRequest(f"vehicle must be one of {', '.join(vehicles.VEHICLES)}")


def _forecast_days(departure, now):
    """Cover the departure day, the next 24 hours of other departure times, and the drive itself."""
    return (departure.date() - now.date()).days + 3


OPTION_STRETCHES = 30   # safer options are compared on coarser stretches, to stay inside the weather service's limits


def assess(body, max_stretches=None):
    trip = _trip(body)
    stretches = build_stretches(trip, max_stretches) if max_stretches else build_stretches(trip)
    vehicle = _vehicle(body.get("vehicle"))
    mode = body.get("data", "forecast")
    try:
        departure = datetime.fromisoformat(body["departure"]) if body.get("departure") else now_ist()
    except ValueError:
        raise BadRequest("departure must look like 2026-12-18T07:00")
    departure = departure.replace(tzinfo=None, second=0, microsecond=0)
    now = now_ist()

    points = [{"lat": s.lat, "lon": s.lon, "elev": s.elev} for s in stretches]
    if mode == "sample":
        wx = samples.fetch(points, departure.date())
    elif mode == "replay":
        try:
            day = date.fromisoformat(body.get("replay_date", ""))
        except ValueError:
            raise BadRequest("replay_date must look like 2025-01-05")
        departure = datetime.combine(day, departure.time())
        now = departure   # in a replay, "now" is the moment you would have left
        wx = weather.fetch(points, "replay", day)
    elif mode == "forecast":
        if departure < now - timedelta(minutes=PAST_GRACE_MIN):
            raise BadRequest("That time has already passed. Pick a time from now on, "
                             "or use a storm replay to look at a past day.")
        if departure > now + timedelta(days=watch.MAX_DAYS_AHEAD):
            raise BadRequest(f"Mountain forecasts aren't reliable more than {watch.MAX_DAYS_AHEAD} days ahead. "
                             "Pick a closer departure time.")
        wx = weather.fetch_forecast(points, days=_forecast_days(departure, now))
    else:
        raise BadRequest("data must be forecast, replay or sample")

    store = get_store()
    advisories = [(a, ranges_on_trip(a, trip)) for a in store.list("advisory")]
    news_info = None
    if mode == "forecast":   # news and traveller reports describe today, not a replayed or sample day
        news_info = news.for_trip(trip, now)
        advisories += [(n, n["ranges"]) for n in news_info["items"] if n["active"]]
        reports = confirm_reports(store.list("report"))
    else:
        reports = []
    advisories += seasonal_advisories(trip, departure.date(), news_info["items"] if news_info else ())
    advisories = [(a, r) for a, r in advisories if r]
    result = verdict(trip, stretches, wx, departure, vehicle, advisories, reports, now)
    result["wait_at"] = alternatives.wait_point(trip, result)
    return {**result, "trip": {**_trip_payload(trip, stretches), "corridors": trip["corridors"]}, "vehicle": vehicle,
            "data_source": weather.describe(wx, mode) or DATA_LABELS[mode], "data_mode": mode,
            "news_used": sum(1 for a, _ in advisories if a.get("source") == "news"),
            "news_errors": news_info["errors"] if news_info else []}


def find_alternatives(body):
    """Other roads to the same place and nearby safer places, each checked like a normal trip (in parallel).

    body: the same fields as /assess, plus kinds: ["roads", "places"] and main_status (the main trip's answer).
    """
    kinds = set(body.get("kinds") or ["roads", "places"])
    main = _trip(body)
    frm, to = main["from"], main["to"]
    options = []
    if "roads" in kinds:
        main_set = set(main["corridors"])
        options += [("road", t, sorted(main_set - set(t["corridors"]))) for t in alternatives.other_roads(frm, to, main)]
    if "places" in kinds:
        options += [("place", t, []) for t in alternatives.nearby_places(frm, to, main)]

    # One weather request for every option's road (most of it is shared), before checking them in parallel.
    if body.get("data", "forecast") == "forecast" and options:
        pts = [{"lat": s.lat, "lon": s.lon, "elev": s.elev}
               for _, t, _ in options for s in build_stretches(t, OPTION_STRETCHES)]
        try:
            dep = datetime.fromisoformat(body["departure"]) if body.get("departure") else now_ist()
            weather.fetch_forecast(pts, days=_forecast_days(dep, now_ist()))
        except (weather.WeatherError, ValueError):
            pass    # each option then reports its own error

    def check(opt):
        kind, t, avoid = opt
        try:
            res = assess({**body, "from": t["from"], "to": t["to"], "avoid": avoid}, OPTION_STRETCHES)
        except Exception as e:      # one failed option shouldn't hide the others
            return {"kind": kind, "from": t["from"], "to": t["to"], "name": t["name"], "error": str(e)[:200]}
        using = [load_corridor(c)["name"] for c in dict.fromkeys(t["corridors"]) if c not in main["corridors"]]
        return {**alternatives.summary(kind, res, body.get("main_status", "no_go"), using if kind == "road" else ()),
                "avoid": avoid}

    with ThreadPoolExecutor(max_workers=5) as pool:
        found = list(pool.map(check, options))
    rank = lambda o: (o.get("error") is not None, alternatives.STATUS_RANK.get(o.get("status"), 3), o.get("red", 99))
    return {"from": frm, "to": to,
            "roads": sorted([o for o in found if o["kind"] == "road"], key=rank),
            "places": sorted([o for o in found if o["kind"] == "place"], key=rank),
            "checked": len(found)}


def add_advisory(body):
    text = (body.get("text") or "").strip()
    if not text:
        raise BadRequest("Paste the advisory text")
    adv = parse_advisory(text[:2000], body.get("valid_until") or None)
    adv["created_at"] = now_ist().isoformat()
    if not adv["spans"]:
        adv["warning"] = "No place on our roads was recognised, so this advisory is saved but not used."
    keep = NOTICE_KEEP_S
    if adv.get("valid_until"):
        try:
            keep = (datetime.fromisoformat(adv["valid_until"]) - now_ist()).total_seconds() + 86400
        except ValueError:
            raise BadRequest("valid_until must look like 2026-12-18T07:00")
    saved = get_store().add("advisory", adv, expires_in=max(3600, min(keep, 90 * 86400)))
    if adv["spans"]:
        watch.make_all_due(now_ist())    # travellers shouldn't wait half an hour to hear about a closure
    return saved


def list_advisories(params):
    items = get_store().list("advisory")
    if params.get("from") or params.get("to"):
        trip = _trip(params)
        items = [{**a, "ranges": ranges_on_trip(a, trip)} for a in items]
    return items


def add_report(body, watcher):
    if not watcher:
        raise BadRequest("Missing the x-watcher header")
    trip = _trip(body)
    names = [w["name"] for w in trip["waypoints"]] + [t["name"] for t in trip["tunnels"]]
    place, kind = body.get("place"), body.get("kind")
    if place not in names or not place_km(trip, place):
        raise BadRequest("Pick a place on the route")
    if kind not in REPORT_KINDS:
        raise BadRequest(f"kind must be one of {REPORT_KINDS}")
    by, now = _reporter(watcher), now_ist()
    recent = [r for r in get_store().list("report") if r.get("by") == by
              and now - datetime.fromisoformat(r["created_at"]) < timedelta(hours=1)]
    if len(recent) >= REPORTS_PER_HOUR:
        raise BadRequest(f"Thanks! You've sent {REPORTS_PER_HOUR} reports in the last hour. "
                         "Please wait a little before sending another.")
    saved = get_store().add("report", {"place": place, "kind": kind, "note": (body.get("note") or "")[:200],
                                       "created_at": now.isoformat(), "by": by}, expires_in=REPORT_KEEP_S)
    return _public_report(saved)


def _public_report(r):
    return {k: v for k, v in r.items() if k != "by"}


def _watches(method, path, body, watcher):
    """Everything under /watches."""
    if not watcher:
        raise BadRequest("Missing the x-watcher header")
    parts, now = path.strip("/").split("/"), now_ist()
    try:
        if len(parts) == 1 and method == "GET":
            return 200, {"watches": watch.list_for(watcher), "every_min": watch.CHECK_EVERY_MIN,
                         "max_days": watch.MAX_DAYS_AHEAD}
        if len(parts) == 1 and method == "POST":
            return 201, watch.create(watcher, body, now)
        if len(parts) == 2 and method == "DELETE":
            watch.remove(watcher, parts[1])
            return 204, None
        if len(parts) == 3 and method == "POST" and parts[2] == "check":
            return 200, watch.check_now(watcher, parts[1], now)
        if len(parts) == 3 and method == "POST" and parts[2] == "move":
            return 200, watch.move(watcher, parts[1], body, now)
    except (watch.WatchError, NoRoute) as e:
        raise BadRequest(str(e))
    return 404, {"error": f"No route for {method} {path}"}


def _telegram(method, path, body, watcher):
    """Everything under /telegram."""
    if not watcher:
        raise BadRequest("Missing the x-watcher header")
    now = now_ist()
    try:
        if path == "/telegram" and method == "GET":
            telegram.sync(now)          # someone may have just pressed Start
            return 200, telegram.status(watcher)
        if not telegram.enabled():
            raise BadRequest("Telegram isn't set up on this server. See the README, section Telegram.")
        if path == "/telegram" and method == "DELETE":
            telegram.unlink(watcher)
            return 204, None
        if path == "/telegram/link" and method == "POST":
            return 200, telegram.start_link(watcher, now)
        if path == "/telegram/test" and method == "POST":
            telegram.send_test(watcher)
            return 200, {"sent": True}
        if path == "/telegram/demo" and method == "POST":
            telegram.send_demo(watcher, body.get("n"), now)
            return 200, {"sent": True}
    except telegram.TelegramError as e:
        return 502, {"error": str(e)}
    return 404, {"error": f"No route for {method} {path}"}


def dispatch(method, path, body, query=None, watcher=None, admin_key=None):
    """Returns (status_code, payload). watcher: the browser's random id, from the x-watcher header;
    admin_key: the x-admin-key header, needed on AWS to add or remove official notices."""
    path = "/" + path.strip("/")
    if path.startswith("/api/") or path == "/api":
        path = path[4:] or "/"
    params = query or {}
    try:
        if method == "GET" and path == "/places":
            return 200, {"places": places(), "default": {"from": DEFAULT_FROM, "to": DEFAULT_TO}}
        if method == "GET" and path == "/vehicles":
            return 200, {"vehicles": vehicles.public_list(), "default": vehicles.DEFAULT}
        if method == "GET" and path in ("/trip", "/route"):
            trip = _trip(params)
            return 200, _trip_payload(trip, build_stretches(trip))
        if path == "/watches" or path.startswith("/watches/"):
            return _watches(method, path, body, (watcher or "")[:64])
        if path == "/telegram" or path.startswith("/telegram/"):
            return _telegram(method, path, body, (watcher or "")[:64])
        if method == "GET" and path == "/demo":
            return 200, demo.play(now_ist())
        if method == "POST" and path == "/assess":
            return 200, assess(body)
        if method == "POST" and path == "/alternatives":
            return 200, find_alternatives(body)
        if method == "GET" and path == "/news":
            return 200, news.for_trip(_trip(params), now_ist(), force=params.get("refresh") == "1")
        if method == "GET" and path == "/advisories":
            return 200, list_advisories(params)
        if method in ("POST", "DELETE") and path.startswith("/advisories") and not _admin_ok(admin_key):
            raise Forbidden("Only the Barf-o-Meter team can add or remove official notices.")
        if method == "POST" and path == "/advisories":
            return 201, add_advisory(body)
        if method == "DELETE" and path.startswith("/advisories/"):
            get_store().delete("advisory", path.rsplit("/", 1)[1])
            watch.make_all_due(now_ist())
            return 204, None
        if method == "GET" and path == "/reports":
            return 200, [_public_report(r) for r in get_store().list("report")]
        if method == "POST" and path == "/reports":
            return 201, add_report(body, (watcher or "")[:64])
        return 404, {"error": f"No route for {method} {path}"}
    except BadRequest as e:
        return 400, {"error": str(e)}
    except Forbidden as e:
        return 403, {"error": str(e)}
    except weather.WeatherError as e:
        reason = str(e).rstrip(". ")
        return 502, {"error": f"{reason}. Try again in a few minutes. The storm demo works offline."}


def parse_query(qs):
    return {k: v[-1] for k, v in urllib.parse.parse_qs(qs or "").items()}


def handler(event, context):
    """AWS Lambda entry point (API Gateway HTTP API, payload format 2.0)."""
    http = event.get("requestContext", {}).get("http", {})
    method = http.get("method", "GET")
    if method == "OPTIONS":
        return {"statusCode": 204, "headers": {}, "body": ""}
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    try:
        body = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return {"statusCode": 400, "headers": {"content-type": "application/json"},
                "body": json.dumps({"error": "Body must be JSON"})}
    headers = event.get("headers") or {}
    try:
        status, payload = dispatch(method, event.get("rawPath", "/"), body, parse_query(event.get("rawQueryString")),
                                   headers.get("x-watcher"), headers.get("x-admin-key"))
    except Exception:              # never a bare "500": log the details, tell the person what to do
        import traceback
        traceback.print_exc()
        status, payload = 500, {"error": "Something went wrong on our side. Please try again in a minute."}
    return {"statusCode": status, "headers": {"content-type": "application/json"},
            "body": "" if payload is None else json.dumps(payload, ensure_ascii=False)}


def scheduled_handler(event, context):
    """AWS Lambda entry point for the timer (EventBridge): check every watched trip whose turn it is."""
    telegram.sync(now_ist(), force=True)     # answer /stop and /status sent to the bot
    result = watch.run_due(now_ist())
    print(json.dumps(result))
    return result

"""HTTP API. The same code runs on AWS Lambda (handler) and locally (scripts/dev_server.py).

Routes:
  GET  /places                       every town, grouped into connected road networks
  GET  /vehicles                     vehicle types and their tips
  GET  /trip?from=&to=               the road between two towns, split into stretches
  GET  /route                        the default trip (Manali → Keylong)
  POST /assess                       {from, to, departure, vehicle, data: forecast|replay|sample, replay_date?}
  GET  /news?from=&to=&refresh=1     road-status updates read automatically from news headlines
  GET  /advisories                   POST /advisories {text, valid_until?}      DELETE /advisories/{id}
  GET  /reports                      POST /reports {place, kind, note?}
"""
import base64
import json
import urllib.parse
from datetime import date, datetime, timedelta, timezone

from . import news, samples, vehicles, weather
from .advisories import parse_advisory, ranges_on_trip
from .assess import verdict
from .route import DEFAULT_FROM, DEFAULT_TO, NoRoute, build_stretches, place_km, places, plan_trip
from .store import get_store

IST = timezone(timedelta(hours=5, minutes=30))
REPORT_KINDS = ["snow", "ice", "blocked", "clear", "other"]
DATA_LABELS = {
    "forecast": "Live forecast (Open-Meteo)",
    "replay": "Replay of real past weather (Open-Meteo archive)",
    "sample": "SAMPLE scenario: synthetic storm data for demo only",
}
PROFILE_POINTS = 160   # elevation profile points sent to the page


class BadRequest(Exception):
    pass


def now_ist():
    return datetime.now(IST).replace(tzinfo=None, second=0, microsecond=0)


def _trip(params):
    try:
        return plan_trip(params.get("from") or DEFAULT_FROM, params.get("to") or DEFAULT_TO)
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


def assess(body):
    trip = _trip(body)
    stretches = build_stretches(trip)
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
        wx = weather.fetch(points, "forecast")
    else:
        raise BadRequest("data must be forecast, replay or sample")

    store = get_store()
    advisories = [(a, ranges_on_trip(a, trip)) for a in store.list("advisory")]
    news_info = None
    if mode == "forecast":   # news and traveller reports describe today, not a replayed or sample day
        news_info = news.for_trip(trip, now)
        advisories += [(n, n["ranges"]) for n in news_info["items"] if n["active"]]
        reports = store.list("report")
    else:
        reports = []
    advisories = [(a, r) for a, r in advisories if r]
    result = verdict(trip, stretches, wx, departure, vehicle, advisories, reports, now)
    return {**result, "trip": _trip_payload(trip, stretches), "vehicle": vehicle,
            "data_source": weather.describe(wx, mode) or DATA_LABELS[mode], "data_mode": mode,
            "news_used": sum(1 for a, _ in advisories if a.get("source") == "news"),
            "news_errors": news_info["errors"] if news_info else []}


def add_advisory(body):
    text = (body.get("text") or "").strip()
    if not text:
        raise BadRequest("Paste the advisory text")
    adv = parse_advisory(text[:2000], body.get("valid_until") or None)
    adv["created_at"] = now_ist().isoformat()
    if not adv["spans"]:
        adv["warning"] = "No place on our roads was recognised, so this advisory is saved but not used."
    return get_store().add("advisory", adv)


def list_advisories(params):
    items = get_store().list("advisory")
    if params.get("from") or params.get("to"):
        trip = _trip(params)
        items = [{**a, "ranges": ranges_on_trip(a, trip)} for a in items]
    return items


def add_report(body):
    trip = _trip(body)
    names = [w["name"] for w in trip["waypoints"]] + [t["name"] for t in trip["tunnels"]]
    place, kind = body.get("place"), body.get("kind")
    if place not in names or not place_km(trip, place):
        raise BadRequest("Pick a place on the route")
    if kind not in REPORT_KINDS:
        raise BadRequest(f"kind must be one of {REPORT_KINDS}")
    return get_store().add("report", {"place": place, "kind": kind,
                                      "note": (body.get("note") or "")[:200],
                                      "created_at": now_ist().isoformat()})


def dispatch(method, path, body, query=None):
    """Returns (status_code, payload)."""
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
        if method == "POST" and path == "/assess":
            return 200, assess(body)
        if method == "GET" and path == "/news":
            return 200, news.for_trip(_trip(params), now_ist(), force=params.get("refresh") == "1")
        if method == "GET" and path == "/advisories":
            return 200, list_advisories(params)
        if method == "POST" and path == "/advisories":
            return 201, add_advisory(body)
        if method == "DELETE" and path.startswith("/advisories/"):
            get_store().delete("advisory", path.rsplit("/", 1)[1])
            return 204, None
        if method == "GET" and path == "/reports":
            return 200, get_store().list("report")
        if method == "POST" and path == "/reports":
            return 201, add_report(body)
        return 404, {"error": f"No route for {method} {path}"}
    except BadRequest as e:
        return 400, {"error": str(e)}
    except weather.WeatherError as e:
        reason = str(e).rstrip(". ")
        return 502, {"error": f"{reason}. Tip: switch 'Weather data' to 'Sample storm' to demo offline."}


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
    status, payload = dispatch(method, event.get("rawPath", "/"), body, parse_query(event.get("rawQueryString")))
    return {"statusCode": status, "headers": {"content-type": "application/json"},
            "body": "" if payload is None else json.dumps(payload, ensure_ascii=False)}

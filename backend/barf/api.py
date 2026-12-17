"""HTTP API. The same code runs on AWS Lambda (handler) and locally (scripts/dev_server.py).

Routes:
  GET  /route                 the route and its stretches
  POST /assess                {departure, vehicle, data: forecast|replay|sample, replay_date?}
  GET  /advisories            POST /advisories {text, valid_until?}      DELETE /advisories/{id}
  GET  /reports               POST /reports {place, kind, note?}
"""
import base64
import json
from datetime import date, datetime, timedelta, timezone

from . import samples, weather
from .advisories import parse_advisory
from .assess import verdict
from .route import build_stretches, load_route
from .store import get_store

IST = timezone(timedelta(hours=5, minutes=30))
REPORT_KINDS = ["snow", "ice", "blocked", "clear", "other"]
DATA_LABELS = {
    "forecast": "Live forecast (Open-Meteo)",
    "replay": "Replay of real past weather (Open-Meteo archive)",
    "sample": "SAMPLE scenario: synthetic storm data for demo only",
}


class BadRequest(Exception):
    pass


def now_ist():
    return datetime.now(IST).replace(tzinfo=None, second=0, microsecond=0)


def _route_payload(route, stretches):
    return {"id": route["id"], "name": route["name"], "note": route["note"],
            "waypoints": route["waypoints"], "stretches": [s.to_dict() for s in stretches]}


def assess(body):
    route = load_route(body.get("route", "manali-keylong"))
    stretches = build_stretches(route)
    vehicle = body.get("vehicle", "2wd")
    if vehicle not in ("2wd", "4x4"):
        raise BadRequest("vehicle must be 2wd or 4x4")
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
    advisories = store.list("advisory")
    reports = store.list("report") if mode == "forecast" else []
    result = verdict(route, stretches, wx, departure, vehicle, advisories, reports, now)
    return {**result, "route": {"id": route["id"], "name": route["name"]}, "vehicle": vehicle,
            "data_source": DATA_LABELS[mode], "data_mode": mode}


def add_advisory(body):
    text = (body.get("text") or "").strip()
    if not text:
        raise BadRequest("Paste the advisory text")
    route = load_route(body.get("route", "manali-keylong"))
    adv = parse_advisory(route, text[:2000], body.get("valid_until") or None)
    adv["created_at"] = now_ist().isoformat()
    if adv["from_km"] is None:
        adv["warning"] = "No place on this route was recognised, so this advisory is saved but not shown on the map."
    return get_store().add("advisory", adv)


def add_report(body):
    route = load_route(body.get("route", "manali-keylong"))
    names = [w["name"] for w in route["waypoints"]]
    place, kind = body.get("place"), body.get("kind")
    if place not in names:
        raise BadRequest("Pick a place on the route")
    if kind not in REPORT_KINDS:
        raise BadRequest(f"kind must be one of {REPORT_KINDS}")
    return get_store().add("report", {"place": place, "kind": kind,
                                      "note": (body.get("note") or "")[:200],
                                      "created_at": now_ist().isoformat()})


def dispatch(method, path, body):
    """Returns (status_code, payload)."""
    path = "/" + path.strip("/")
    if path.startswith("/api/") or path == "/api":
        path = path[4:] or "/"
    try:
        if method == "GET" and path == "/route":
            route = load_route()
            return 200, _route_payload(route, build_stretches(route))
        if method == "POST" and path == "/assess":
            return 200, assess(body)
        if method == "GET" and path == "/advisories":
            return 200, get_store().list("advisory")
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
    status, payload = dispatch(method, event.get("rawPath", "/"), body)
    return {"statusCode": status, "headers": {"content-type": "application/json"},
            "body": "" if payload is None else json.dumps(payload, ensure_ascii=False)}

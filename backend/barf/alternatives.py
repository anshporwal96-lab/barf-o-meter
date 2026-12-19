"""Safer options when a road is blocked or risky.

  - other roads to the same place  (NH-44 shut -> Mughal Road; Jalori snowed in -> via Mandi)
  - nearby places that are safer   (Sonamarg snowed in -> Gulmarg)
  - where to wait                  (the last town with hotels and fuel before the first red stretch)

Safer times are the existing "when to leave" search in assess.verdict.
"""
import json
import math
import os

from .route import NoRoute, all_corridors, plan_trip

HERE = os.path.dirname(os.path.abspath(__file__))
MAX_ROADS = 2
MAX_PLACES = 3
NEAR_KM = 110            # a "nearby" place is within this straight-line distance of where you were going
STATUS_RANK = {"go": 0, "wait": 1, "no_go": 2}

_towns = None


def towns():
    global _towns
    if _towns is None:
        with open(os.path.join(HERE, "towns.json"), encoding="utf-8") as f:
            raw = json.load(f)
        _towns = {"spots": set(raw["spots"]), "stays": set(raw["stays"]), "camps": set(raw.get("camps", []))}
    return _towns


def _dist_km(a, b):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    h = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2)
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def _coords():
    out = {}
    for c in all_corridors():
        for w in c["waypoints"]:
            out.setdefault(w["name"], (w["lat"], w["lon"]))
    return out


def other_roads(frm, to, main, limit=MAX_ROADS):
    """Different roads between the same two towns: leave out each road of the main trip in turn.

    Only routes that avoid at least one road of the main trip and are at most about twice as long count.
    """
    found, seen = [], {tuple(main["corridors"])}
    for cid in dict.fromkeys(main["corridors"]):
        try:
            t = plan_trip(frm, to, avoid={cid})
        except NoRoute:
            continue
        key = tuple(t["corridors"])
        if key in seen or t["length_km"] > max(2.2 * main["length_km"], main["length_km"] + 250):
            continue
        seen.add(key)
        found.append(t)
    found.sort(key=lambda t: t["length_km"])
    return found[:limit]


def nearby_places(frm, to, main, limit=MAX_PLACES):
    """Other holiday spots near where you were going that you can reach from where you start."""
    xy = _coords()
    if to not in xy:
        return []
    out = []
    for spot in towns()["spots"]:
        if spot in (frm, to) or spot not in xy:
            continue
        near = _dist_km(xy[spot], xy[to])
        if near > NEAR_KM:
            continue
        try:
            t = plan_trip(frm, spot)
        except NoRoute:
            continue
        if t["length_km"] > max(1.8 * main["length_km"], main["length_km"] + 150):
            continue
        if to in {w["name"] for w in t["waypoints"]}:
            continue      # going through the place you can't reach (Kargil, past Sonamarg) is no alternative
        out.append((near, t))
    out.sort(key=lambda x: x[0])
    return [t for _, t in out[:limit]]


def wait_point(trip, result):
    """The last town with hotels and fuel before the first red or closed stretch, or None if nothing is red.

    Uses the stretch ratings of this departure; the place is where to stop and wait for the road to clear.
    """
    stretches = result.get("stretches") or []
    bad = next((s for s in stretches if s["rating"] in ("red", "closed")), None)
    if not bad:
        return None
    stays = towns()["stays"]
    before = [w for w in trip["waypoints"] if w["km"] <= bad["km_start"] + 0.5 and w["name"] in stays]
    stop = before[-1] if before else None
    eta = None
    if stop:
        passed = [s for s in stretches if s["km_end"] <= stop["km"] + 0.01]
        eta = passed[-1]["eta"] if passed else result.get("departure")
    return {"place": stop["name"] if stop else None, "km": stop["km"] if stop else None, "eta": eta,
            "blocked_at": bad["name"], "blocked_km": bad["km_start"],
            "why": next((h["message"] for h in bad["hazards"] if h["level"] in ("red", "closed")), "")}


def summary(kind, result, main_status, using=()):
    """What the page shows for one option. `using`: names of the roads it takes that the usual trip doesn't."""
    trip, stats = result["trip"], result["stats"]
    return {
        "using": list(using),
        "kind": kind, "from": trip["from"], "to": trip["to"], "name": trip["name"], "via": trip["via"],
        "length_km": trip["length_km"], "drive_minutes": stats["drive_minutes"],
        "status": result["status"], "headline": result["headline"],
        "best_departure": result.get("best_departure"),
        "red": stats["counts"].get("red", 0) + stats["counts"].get("closed", 0),
        "top_issues": [i["title"] for i in result["issues"] if i["level"] in ("red", "closed")][:2]
                      or [i["title"] for i in result["issues"] if i["level"] == "yellow"][:2],
        "safer": STATUS_RANK[result["status"]] < STATUS_RANK.get(main_status, 2),
    }

"""Combine everything into a verdict: Go / Wait until X / Don't go."""
from datetime import timedelta

from . import hazards as hz
from .advisories import advisory_applies, advisory_hazard, report_hazard

SPEED_KMH = {"2wd": 25, "4x4": 30}   # slow mountain driving in winter
TUNNEL_SPEED_KMH = 40
SEARCH_HOURS = 24


def _time_index(series):
    return {t: i for i, t in enumerate(series.get("time", []))}


def etas(stretches, departure, vehicle):
    """Time you reach the middle of each stretch, adding up the time spent on every stretch before it."""
    out, t = [], departure
    for s in stretches:
        speed = TUNNEL_SPEED_KMH if s.tunnel else SPEED_KMH.get(vehicle, 25)
        hours = (s.km_end - s.km_start) / speed
        out.append(t + timedelta(hours=hours / 2))
        t += timedelta(hours=hours)
    return out


def assess_trip(route, stretches, weather, departure, vehicle, advisories=(), reports=(), now=None):
    """Rate every stretch for one departure time."""
    now = now or departure
    results = []
    for s, series, eta in zip(stretches, weather, etas(stretches, departure, vehicle)):
        key = eta.replace(minute=0, second=0, microsecond=0).strftime("%Y-%m-%dT%H:00")
        i = _time_index(series).get(key)
        found = hz.assess_stretch(s, series, i, vehicle)
        for adv in advisories:
            if advisory_applies(adv, s, eta):
                found.append(advisory_hazard(adv, vehicle))
        for rep in reports:
            h = report_hazard(route, rep, s, now)
            if h:
                found.append(h)
        rating = hz.worst(h["level"] for h in found)
        temp = series["temperature_2m"][i] if i is not None and series.get("temperature_2m") else None
        results.append({**s.to_dict(), "elev": series.get("elevation") or s.elev,
                        "eta": eta.strftime("%Y-%m-%dT%H:%M"), "rating": rating,
                        "temperature": temp, "hazards": found})
    return results


def _is_safe(results):
    return all(r["rating"] in ("green", "yellow") for r in results)


def verdict(route, stretches, weather, departure, vehicle, advisories=(), reports=(), now=None):
    results = assess_trip(route, stretches, weather, departure, vehicle, advisories, reports, now)
    cautions = [f"{r['name']}: {h['message']}" for r in results for h in r["hazards"] if h["level"] == "yellow"]

    if _is_safe(results):
        status = "go"
        headline = "Go. No red flags on your route." if not cautions else "Go, carefully. Watch the yellow stretches."
        best = departure
        reasons = cautions[:5]
    else:
        reasons = [f"{r['name']}: {h['message']}" for r in results for h in r["hazards"]
                   if h["level"] in ("red", "closed")]
        best = None
        for hours in range(1, SEARCH_HOURS + 1):
            candidate = departure + timedelta(hours=hours)
            if _is_safe(assess_trip(route, stretches, weather, candidate, vehicle, advisories, reports, now)):
                best = candidate
                break
        if best:
            status = "wait"
            headline = f"Don't leave at {departure:%H:%M}. Best to leave at {best:%a %H:%M}."
        else:
            status = "no_go"
            headline = f"Don't go. No safe window in the next {SEARCH_HOURS} hours."
        reasons = reasons[:6]

    return {
        "status": status,
        "headline": headline,
        "departure": departure.strftime("%Y-%m-%dT%H:%M"),
        "best_departure": best.strftime("%Y-%m-%dT%H:%M") if best else None,
        "reasons": reasons,
        "stretches": results,
    }

"""Combine everything into a verdict: Go / Wait until X / Don't go.

Also turns the stretch-by-stretch hazards into a few easy-to-read *issues* (one per hazard,
merged over neighbouring stretches), a 24-hour "when to leave" strip and a packing list.
"""
from datetime import timedelta

from . import hazards as hz
from .advisories import advisory_applies, advisory_hazard, report_hazard

TUNNEL_SPEED_KMH = 40
SEARCH_HOURS = 24
LEVEL_RANK = {"green": 0, "yellow": 1, "red": 2, "closed": 3}

ISSUE_INFO = {
    # type: (icon, title, advice)
    "official": ("📢", "Official advisory", "Official orders override any forecast. Follow police instructions at checkpoints."),
    "news": ("📰", "In the news", "Read the report and call the local police control room (112) before you set off."),
    "snow": ("❄️", "Fresh snow on the road", "Fit chains before this stretch, or wait for the snow to stop and the plough to pass."),
    "likely_closed": ("⛔", "Road likely closed", "This highway is usually shut after this much snow or rain. Check the traffic police advisory before you set off, and plan for a day's delay."),
    "snowed_in": ("🚧", "May still be snowed in", "Heavy snow fell in the last few days. Check the traffic police advisory or call 112 before you set off, and carry chains."),
    "black_ice": ("🧊", "Black ice", "Low gear, gentle throttle, no sudden braking. Ice eases late morning once sun reaches the road."),
    "visibility": ("🌫️", "Poor visibility", "Fog lights on, slow down and keep a long gap. Don't overtake."),
    "fog": ("🌫️", "Fog likely", "Leave after the fog lifts (usually by 10–11 am), or drive slowly with fog lights on and a long gap."),
    "whiteout": ("🌨️", "Whiteout", "Don't drive into a whiteout. Wait somewhere safe until the snow and wind ease."),
    "wind": ("💨", "Strong crosswinds", "Slow down on exposed bends and bridges; hold the wheel (or bars) firmly."),
    "avalanche": ("🏔️", "Heavy snow on steep slopes", "Don't stop under steep slopes. Which stretches are avalanche-prone is our own estimate, not an official list. Follow official avalanche warnings; we don't predict avalanches."),
    "cold": ("🥶", "Severe cold", "Carry blankets, warm water, food and a full tank in case you're stuck for hours."),
    "report": ("🚗", "Traveller report", "Recent report from someone on the road. Reports fade after a few hours."),
    "data": ("❔", "No forecast data", "We have no forecast for this time. Treat it with caution."),
}
VEHICLE_ADVICE = {
    ("snow", "bike"): "Don't ride on fresh snow. Wait until the road is cleared and dry.",
    ("black_ice", "bike"): "Ice is a no-go on two wheels. Wait until the sun has been on the road for a few hours.",
    ("black_ice", "heavy"): "Heavy vehicles can't stop on icy gradients. Wait, or fit chains and crawl.",
    ("snow", "4x4_chains"): "Chains on, under 30 km/h, and keep well behind other vehicles.",
    ("wind", "tempo"): "Tall vans catch the wind: slow right down on exposed bends and bridges.",
    ("wind", "heavy"): "High-sided vehicles: slow right down on exposed bends and bridges.",
    ("cold", "bike"): "Frostbite risk at riding speed: cover all skin, take breaks somewhere warm.",
}


def _time_index(series):
    return {t: i for i, t in enumerate(series.get("time", []))}


DAY_DRIVE_HOURS = 11       # most a driver should do in a day on these roads
SPLIT_OVER_HOURS = 14      # trips longer than this are split into days with an overnight stop
RESUME_HOUR = 7            # set off again at 07:00, once it's light


def _hours(s, vehicle):
    speed = TUNNEL_SPEED_KMH if s.tunnel else vehicle["speed_kmh"] * getattr(s, "speed_factor", 1.0)
    return (s.km_end - s.km_start) / speed


def overnight_stops(stretches, vehicle):
    """Where to sleep on a trip too long for one day: [index of the stretch you stop after].

    Each day ends at the last town with hotels before DAY_DRIVE_HOURS of driving (or the first one after, if
    there is none in reach). Trips under SPLIT_OVER_HOURS are one day.
    """
    from .alternatives import towns
    hours = [_hours(s, vehicle) for s in stretches]
    if sum(hours) <= SPLIT_OVER_HOURS:
        return []
    stays = towns()["stays"] | towns()["camps"]      # tent camps at Sarchu and Pang are where Leh trips sleep
    # A stop is possible after stretch i when it ends at a town (not halfway along a split stretch).
    ends, cum = [], 0.0
    for i, s in enumerate(stretches[:-1]):
        cum += hours[i]
        nxt = stretches[i + 1]
        if not s.tunnel and s.to_place in stays and nxt.from_place == s.to_place:
            ends.append((i, cum))
    stops, start, total = [], 0.0, sum(hours)
    while total - start > DAY_DRIVE_HOURS:
        reach = [(i, c) for i, c in ends if start + 2 < c <= start + DAY_DRIVE_HOURS]
        later = [(i, c) for i, c in ends if c > start + DAY_DRIVE_HOURS]
        pick = reach[-1] if reach else (later[0] if later else None)
        if not pick or total - pick[1] < 1:
            break
        stops.append(pick[0])
        start = pick[1]
    return stops


def _resume_time(arrive):
    """07:00 the next morning, or the same morning if you arrive after midnight with a night's sleep left."""
    t = arrive.replace(hour=RESUME_HOUR, minute=0, second=0, microsecond=0)
    while t < arrive + timedelta(hours=7):
        t += timedelta(days=1)
    return t


def drive_plan(stretches, departure, vehicle):
    """(time you reach the middle of each stretch, overnight stops [{place, km, arrive, leave}])."""
    stops = set(overnight_stops(stretches, vehicle))
    out, halts, t = [], [], departure
    for i, s in enumerate(stretches):
        h = _hours(s, vehicle)
        out.append(t + timedelta(hours=h / 2))
        t += timedelta(hours=h)
        if i in stops:
            leave = _resume_time(t)
            halts.append({"place": s.to_place, "km": s.km_end, "after": i,
                          "arrive": t.strftime("%Y-%m-%dT%H:%M"), "leave": leave.strftime("%Y-%m-%dT%H:%M")})
            t = leave
    return out, halts


def etas(stretches, departure, vehicle):
    """Time you reach the middle of each stretch, with a night's stop on trips too long for one day."""
    return drive_plan(stretches, departure, vehicle)[0]


WEATHER_TYPES = {"snow", "snowed_in", "likely_closed", "black_ice", "visibility", "fog", "whiteout", "wind", "avalanche", "cold"}
NEEDS = {"fog": "dew_point_2m"}   # the input a model must have to judge this hazard


def weather_hazards(stretch, series, i, vehicle):
    """Hazards from the averaged forecast, checked against each model on its own.

    A red warning that only one model (or none) supports on its own is shown as a caution,
    marked uncertain, instead of a firm red. So is a red that only one model can forecast at all
    (visibility comes from GFS alone, so it counts as backed up by any model that has fog).
    """
    found = hz.assess_stretch(stretch, series, i, vehicle)
    models = series.get("models")
    if not models or i is None or stretch.tunnel:
        return found
    per_model = {m: {h["type"]: h["level"] for h in hz.assess_stretch(stretch, ms, i, vehicle)}
                 for m, ms in models.items()}

    def supports(m, h):
        if LEVEL_RANK[per_model[m].get(h["type"], "green")] >= LEVEL_RANK[h["level"]]:
            return True
        # Low visibility (GFS only) is backed up by any model that has fog: dense fog for a red.
        if h["type"] == "visibility":
            return hz.fog_likely(models[m], i, dense=h["level"] == "red")
        return False

    for h in found:
        if h["type"] not in WEATHER_TYPES:
            continue
        need = NEEDS.get(h["type"], "dew_point_2m" if h["type"] == "visibility" else "temperature_2m")
        able = [m for m, ms in models.items() if 0 <= i < len(ms.get(need) or []) and ms[need][i] is not None]
        agree = [m for m in able if supports(m, h)]
        h["data"]["models_agree"], h["data"]["models_total"] = len(agree), len(able)
        weak = len(able) < 2 or len(agree) * 2 <= len(able)
        if weak:
            h["uncertain"] = True
            h["message"] += (f" Only {len(agree)} of {len(able)} weather models show this."
                             if len(able) > 1 else " Only one weather model forecasts this.")
            if h["level"] == "red":
                h["level"] = "yellow"
    return found


def assess_trip(route, stretches, weather, departure, vehicle, advisories=(), reports=(), now=None):
    """Rate every stretch for one departure time.

    advisories: [(advisory, [(from_km, to_km), ...] on this trip)]. News items: newest wins per stretch.
    """
    now = now or departure
    results = []
    for s, series, eta in zip(stretches, weather, etas(stretches, departure, vehicle)):
        key = eta.replace(minute=0, second=0, microsecond=0).strftime("%Y-%m-%dT%H:00")
        i = _time_index(series).get(key)
        found = weather_hazards(s, series, i, vehicle)
        newest_news = None
        for adv, ranges in advisories:
            if not advisory_applies(ranges, s, eta, adv):
                continue
            if adv.get("source") == "news":
                if newest_news is None or adv["published"] > newest_news["published"]:
                    newest_news = adv
            else:
                found.append(advisory_hazard(adv, vehicle))
        if newest_news:
            found.append(advisory_hazard(newest_news, vehicle))
        for rep in reports:
            h = report_hazard(route, rep, s, now, at=eta)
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


def _overall(results):
    return hz.worst(r["rating"] for r in results)


# ---------- easy-to-read summaries ----------

def _range_text(values, unit, fmt="{:.0f}"):
    lo, hi = min(values), max(values)
    if fmt.format(lo) == fmt.format(hi):
        return f"{fmt.format(lo)}{unit}"
    return f"{fmt.format(lo)} to {fmt.format(hi)}{unit}"


def _summary(kind, hazards):
    data = [h.get("data", {}) for h in hazards]
    if kind == "snow":
        return f"{_range_text([d['snow_cm'] for d in data], ' cm', '{:.1f}')} of fresh snow in the 6 hours before you get there"
    if kind == "snowed_in":
        return f"{max(d['snow72_cm'] for d in data)} cm of snow in the last 3 days; the road may still be being cleared"
    if kind == "likely_closed":
        d = max(data, key=lambda d: (d["snow48_cm"], d["snow24_cm"], d["rain24_mm"]))
        return f"{d['reason'][:1].upper()}{d['reason'][1:]}: {d['who']} usually close the road"
    if kind == "black_ice":
        why = list(dict.fromkeys(w for d in data for w in d.get("why", [])))
        return f"{_range_text([d['temp'] for d in data], ' °C')}; " + ", ".join(why[:3])
    if kind == "visibility":
        return f"Visibility down to about {min(d['visibility_m'] for d in data):,} m"
    if kind == "fog":
        return ("Dense fog" if any(d.get("dense") for d in data) else "Fog") + \
            f" likely: {_range_text([d['temp'] for d in data], ' °C')}, air nearly saturated, little wind"
    if kind in ("whiteout", "wind"):
        return f"Gusts up to {max(d['gust_kmh'] for d in data)} km/h" + (" with snow falling" if kind == "whiteout" else "")
    if kind == "avalanche":
        return (f"{max(d['snow48_cm'] for d in data)} cm of fresh snow in 48 h"
                + (", with rain on snow" if any(d.get("rain_on_snow") for d in data) else "")
                + " on slopes we estimate are avalanche-prone")
    if kind == "cold":
        return f"Feels like {_range_text([d['feels_like'] for d in data], ' °C')}"
    if kind in ("official", "news"):
        d = data[0]
        return d.get("detail", "")
    if kind == "report":
        kinds = {}
        for d in data:
            kinds[d["kind"]] = kinds.get(d["kind"], 0) + 1
        places = list(dict.fromkeys(d["place"] for d in data))
        newest = min(d["age_min"] for d in data)
        what = ", ".join(f"{k} ×{n}" if n > 1 else k for k, n in kinds.items())
        notes = [d["note"] for d in data if d.get("note")]
        return (f"Reported by travellers near {', '.join(places)}: {what}. Latest {newest} min ago."
                + (f" “{notes[0]}”" if notes else ""))
    return hazards[0]["message"]


def group_issues(results, vehicle):
    """One card per hazard, merged over neighbouring stretches. Most serious first."""
    runs = {}   # key -> list of runs; a run is [stretch indices], [hazards]
    prev = {}   # stretch index -> the previous stretch index that isn't a tunnel
    last_open = None
    for idx, r in enumerate(results):
        prev[idx] = last_open
        if not r["tunnel"]:
            last_open = idx
    for idx, r in enumerate(results):
        for h in r["hazards"]:
            if h["level"] == "green" and h["type"] not in ("official", "news"):
                continue
            d = h.get("data", {})
            key = (h["type"], d.get("id") or d.get("status") or "")
            lst = runs.setdefault(key, [])
            # neighbours join up, also across a tunnel (no weather inside it)
            if lst and lst[-1][0][-1] in (idx - 1, idx, prev[idx]):
                if lst[-1][0][-1] != idx:
                    lst[-1][0].append(idx)
                lst[-1][1].append(h)
            else:
                lst.append([[idx], [h]])

    issues = []
    for (kind, _), lst in runs.items():
        for idxs, hs in lst:
            first, last = results[idxs[0]], results[idxs[-1]]
            icon, title, advice = ISSUE_INFO.get(kind, ("⚠️", kind.title(), ""))
            data = hs[0].get("data", {})
            if kind in ("official", "news"):
                title = data.get("title") or title
            level = hz.worst(h["level"] for h in hs)
            issues.append({
                "type": kind, "level": level, "icon": icon, "title": title,
                "from": first["from_place"], "to": last["to_place"],
                "km_from": first["km_start"], "km_to": last["km_end"],
                "eta_from": first["eta"], "eta_to": last["eta"],
                "stretch_ids": [results[i]["id"] for i in idxs],
                "summary": _summary(kind, hs),
                "advice": VEHICLE_ADVICE.get((kind, vehicle["id"]), advice),
                "source": data.get("source"), "link": data.get("link"), "publisher": data.get("publisher"),
                "published": data.get("published"),
                "uncertain": all(h.get("uncertain") for h in hs),
                "uncertain_some": any(h.get("uncertain") for h in hs),
            })
    issues.sort(key=lambda x: (-LEVEL_RANK[x["level"]], x["km_from"]))
    return issues


def trip_stats(results, vehicle):
    minutes = sum((r["km_end"] - r["km_start"]) / (TUNNEL_SPEED_KMH if r["tunnel"] else vehicle["speed_kmh"] * r.get("speed_factor", 1.0)) * 60
                  for r in results)
    temps = [r["temperature"] for r in results if r["temperature"] is not None]
    counts = {lvl: sum(1 for r in results if r["rating"] == lvl) for lvl in LEVEL_RANK}
    return {"distance_km": round(results[-1]["km_end"], 1) if results else 0,
            "drive_minutes": round(minutes), "max_elev": max(round(r["elev"]) for r in results),
            "min_temp": min(temps) if temps else None, "counts": counts}


def _pack_list(results, issues, vehicle):
    kinds = {i["type"] for i in issues if i["level"] != "green"}
    items = [("fuel", "⛽", "Full tank", "you may idle for hours")]
    if kinds & {"snow", "snowed_in", "likely_closed", "black_ice"} and vehicle["id"] != "bike":
        items.append(("chains", "⛓️", "Snow chains", "and practise fitting them"))
    if kinds & {"cold", "snow", "snowed_in", "likely_closed", "black_ice", "avalanche", "whiteout"} or any(r["rating"] == "red" for r in results):
        items += [("layers", "🧣", "Blankets & warm layers", "for everyone in the vehicle"),
                  ("food", "🍫", "Food & warm water", "enough for a long wait")]
    if any(r["tunnel"] for r in results):
        items.append(("tunnel", "🚇", "Tunnel status", "check it's open before leaving"))
    if kinds & {"visibility", "fog", "whiteout"}:
        items.append(("light", "🔦", "Fog lights & torch", "check they work"))
    if vehicle["id"] == "bike":
        items.append(("gloves", "🧤", "Windproof gloves", "face cover, spare socks"))
    items += [("battery", "🔋", "Phone & power bank", "fully charged"),
              ("glasses", "🕶️", "Sunglasses", "snow glare is blinding"),
              ("sos", "☎️", "Emergency 112", "district disaster helpline 1077")]
    return [{"id": i, "icon": e, "text": t, "detail": d} for i, e, t, d in items]


def _arrival(stretches, departure, vehicle, halts):
    t = departure + timedelta(hours=sum(_hours(s, vehicle) for s in stretches))
    for h in halts:
        t += timedelta(minutes=(_parse(h["leave"]) - _parse(h["arrive"])).total_seconds() / 60)
    return t.strftime("%Y-%m-%dT%H:%M")


def _parse(text):
    from datetime import datetime
    return datetime.strptime(text, "%Y-%m-%dT%H:%M")


def verdict(route, stretches, weather, departure, vehicle, advisories=(), reports=(), now=None):
    results = assess_trip(route, stretches, weather, departure, vehicle, advisories, reports, now)
    cautions = [f"{r['name']}: {h['message']}" for r in results for h in r["hazards"] if h["level"] == "yellow"]

    # The next 24 hours of departures, for the "when to leave" strip (and the best-time search).
    options, best = [], None
    for hours in range(0, SEARCH_HOURS + 1):
        candidate = departure + timedelta(hours=hours)
        res = results if hours == 0 else assess_trip(route, stretches, weather, candidate, vehicle,
                                                      advisories, reports, now)
        overall = _overall(res)
        options.append({"time": candidate.strftime("%Y-%m-%dT%H:%M"),
                        "level": overall, "safe": overall in ("green", "yellow")})
        if hours and best is None and _is_safe(res) and not _is_safe(results):
            best = candidate

    if _is_safe(results):
        status = "go"
        headline = "Go. No red flags on your route." if not cautions else "Go, carefully. Watch the yellow stretches."
        best = departure
        reasons = cautions[:5]
    else:
        reasons = [f"{r['name']}: {h['message']}" for r in results for h in r["hazards"]
                   if h["level"] in ("red", "closed")][:6]
        if best:
            status = "wait"
            headline = f"Don't leave at {departure:%H:%M}. Best to leave at {best:%a %H:%M}."
        else:
            status = "no_go"
            headline = f"Don't go. No safe window in the next {SEARCH_HOURS} hours."

    issues = group_issues(results, vehicle)
    halts = drive_plan(stretches, departure, vehicle)[1]
    return {
        "overnight": halts,
        "arrival": (_arrival(stretches, departure, vehicle, halts)),
        "status": status,
        "headline": headline,
        "departure": departure.strftime("%Y-%m-%dT%H:%M"),
        "best_departure": best.strftime("%Y-%m-%dT%H:%M") if best else None,
        "reasons": reasons,
        "issues": issues,
        "departure_options": options,
        "stats": trip_stats(results, vehicle),
        "pack": _pack_list(results, issues, vehicle),
        "uncertain_count": sum(1 for i in issues if i["uncertain_some"]),
        "stretches": results,
    }

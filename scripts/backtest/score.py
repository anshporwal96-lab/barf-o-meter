"""How well the app did over the winters in common.py, using the app's own code.

    python scripts/backtest/score.py [temps|snow|roads|all]

temps  overnight lows forecast the day before vs measured, before and after the per-town corrections
snow   days a station reported snow: did the app's snow logic see it coming? (best case: latest forecasts)
roads  the app's verdict for a hatchback leaving at 08:00, on days the news reported the road closed and on
       quiet days with no road news at all (best case: latest forecasts; news coverage is patchy)
"""
import glob
import json
import os
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta

from common import CHUNKS, TOWNS, TRAIN, TRIPS, WINTERS, days, path
from barf import hazards as hz
from barf import vehicles, weather
from barf.assess import verdict
from barf.news import read_headline
from barf.route import build_stretches, load_corridor, plan_trip
from barf.weather import MODELS, _mean, _to_blended_series

# Closures checked by hand whose headline the reader can't place on the road on its own.
KNOWN_CLOSURES = {"srinagar-gulmarg": ["2026-01-24"],      # "...over 3-ft snow in Gulmarg"
                  "manali-keylong": ["2025-02-21"]}        # "Heavy snowfall cuts off Lahaul Valley"
TOWN_POINTS = [{"lat": t[1], "lon": t[2], "elev": t[3]} for t in TOWNS.values()]


def chunk(name):
    p = os.path.join(CHUNKS, f"{name}.json")
    return json.load(open(p)) if os.path.exists(p) else None


def stations():
    return json.load(open(path("stations.json")))


# ---------------------------------------------------------------- temperatures
def temps():
    print("\n=== Overnight low, forecast made the day before vs measured (average miss, °C) ===")
    print(f"corrections learned on {', '.join(WINTERS[k][0] for k in TRAIN)}; other winters are a fair test\n")
    st = stations()
    for k, (wname, start, end) in enumerate(WINTERS):
        ch = chunk(f"towns_day1_{k}")
        if not ch:
            continue
        n_all, raw_all, cor_all = 0, 0.0, 0.0
        print(f"-- {wname}{' (training)' if k in TRAIN else ' (test)'} --")
        for town, item, pt in zip(TOWNS, ch, TOWN_POINTS):
            h = item["hourly"]
            models = {m: {"time": h["time"], "temperature_2m": h[f"temperature_2m_previous_day1_{m}"],
                          "dew_point_2m": [None] * len(h["time"])} for m in MODELS}
            raw = [_mean(models[m]["temperature_2m"][i] for m in MODELS) for i in range(len(h["time"]))]
            s = {"time": h["time"], "temperature_2m": list(raw), "dew_point_2m": [None] * len(raw), "models": models}
            weather.calibrate([pt], [s])
            idx = {t: i for i, t in enumerate(h["time"])}
            errs = []
            for d in days(start, end):
                m = (st.get(town, {}).get(str(d)) or {}).get("min")
                first = datetime.combine(d, datetime.min.time()) - timedelta(hours=7)
                ii = [idx.get((first + timedelta(hours=q)).strftime("%Y-%m-%dT%H:%M")) for q in range(17)]
                if m is None or None in ii or any(raw[i] is None for i in ii):
                    continue
                errs.append((min(raw[i] for i in ii) - m, min(s["temperature_2m"][i] for i in ii) - m))
            if errs:
                n = len(errs)
                r, c = sum(abs(e[0]) for e in errs) / n, sum(abs(e[1]) for e in errs) / n
                n_all, raw_all, cor_all = n_all + n, raw_all + r * n, cor_all + c * n
                print(f"  {town:9} {n:3} days  {r:4.1f} -> {c:4.1f}")
        if n_all:
            print(f"  {'ALL':9} {n_all:3} days  {raw_all / n_all:4.1f} -> {cor_all / n_all:4.1f}")


# ---------------------------------------------------------------- snow days
def town_series(item):
    h = item["hourly"]
    n = len(h["time"])
    models = {}
    for m in MODELS:
        p, sn = h[f"precipitation_{m}"], h[f"snowfall_{m}"]
        rain = h.get(f"rain_{m}") or [None if x is None else max(0.0, x - (y or 0) / 0.7) for x, y in zip(p, sn)]
        models[m] = {"time": h["time"], "temperature_2m": h[f"temperature_2m_{m}"], "dew_point_2m": [None] * n,
                     "precipitation": p, "snowfall": sn, "rain": rain}
    s = {"time": h["time"], "models": models}
    for v in ("temperature_2m", "dew_point_2m", "precipitation", "snowfall", "rain"):
        s[v] = [_mean(models[m][v][i] for m in MODELS) for i in range(n)]
    return s


def snow():
    print("\n=== Snow days at stations: caught = the app forecast 0.5 cm+ that day or the day either side ===")
    print("false alarm = 2 cm+ forecast, and no snow reported that day or either side\n")
    st = stations()
    for k, (wname, start, end) in enumerate(WINTERS):
        ch = chunk(f"towns_hf_{k}")
        if not ch:
            continue
        series = weather.calibrate(TOWN_POINTS, [town_series(it) for it in ch])
        line = []
        for town, s in zip(TOWNS, series):
            idx = {t: i for i, t in enumerate(s["time"])}

            def amount(d):
                i = idx.get(f"{d}T11:00")      # stations' day ends 11:30 IST
                return None if i is None or i < 24 else hz._snowfall_window(s, i, 24)
            obs = {d: any("nieve" in p for p in v.get("pics", [])) for d, v in st.get(town, {}).items()
                   if v.get("min") is not None}
            seen = caught = false = 0
            for d in days(start, end):
                if str(d) not in obs or amount(d) is None:
                    continue
                near = [d + timedelta(days=q) for q in (-1, 0, 1)]
                if obs[str(d)]:
                    seen += 1
                    caught += max(amount(x) or 0 for x in near) >= 0.5
                elif amount(d) >= 2 and not any(obs.get(str(x)) for x in near):
                    false += 1
            if seen or false:
                line.append(f"{town} {caught}/{seen}" + (f" ({false} false)" if false else ""))
        print(f"  {wname}: " + ", ".join(line))


# ---------------------------------------------------------------- roads
def news_days():
    raw = json.load(open(path("news.json"), encoding="utf-8"))
    closed, any_news = defaultdict(set), defaultdict(set)
    for key, items in raw.items():
        cid = key.split("|")[0]
        road = [load_corridor(cid)]
        for h in items:
            found = read_headline(h["t"], road)
            if found:
                any_news[cid].add(h["when"][:10])
                if found["status"] in ("closed", "4x4_only"):
                    closed[cid].add(h["when"][:10])
    for cid, ds in KNOWN_CLOSURES.items():
        closed[cid] |= set(ds)
        any_news[cid] |= set(ds)
    return closed, any_news


def _slice(s, lo, hi):
    out = {k: (v[lo:hi] if isinstance(v, list) else v) for k, v in s.items() if k != "models"}
    if "models" in s:
        out["models"] = {m: _slice(ms, lo, hi) for m, ms in s["models"].items()}
    return out


def roads():
    print("\n=== Roads: hatchback leaving at 08:00, on days the news reported the road closed, and on quiet days ===")
    points = json.load(open(path("road_points.json")))
    closed, any_news = news_days()
    car = vehicles.get("hatchback")
    tally = defaultdict(lambda: defaultdict(int))
    for k, (wname, start, end) in enumerate(WINTERS):
        items = []
        for c in sorted(glob.glob(os.path.join(CHUNKS, f"road_{k}_*.json"))):
            items += json.load(open(c))
        if len(items) < len(points["reps"]):
            print(f"  {wname}: road forecasts incomplete, skipped")
            continue
        series_all = weather.calibrate(points["reps"], [_to_blended_series(it, MODELS) for it in items])
        for frm, to, cid in TRIPS:
            trip = plan_trip(frm, to)
            stretches = build_stretches(trip)
            series = [series_all[i] for i in points["mapping"][f"{frm}-{to}"]]
            idx = {t: i for i, t in enumerate(series[0]["time"])}
            for d in days(start, end):
                leave = datetime.combine(d, datetime.min.time()) + timedelta(hours=8)
                lo = idx.get((leave - timedelta(days=3)).strftime("%Y-%m-%dT%H:00"))
                hi = idx.get((leave + timedelta(days=2)).strftime("%Y-%m-%dT%H:00"))
                if lo is None or hi is None:
                    continue
                r = verdict(trip, stretches, [_slice(s, lo, hi) for s in series], leave, car, [], [], leave)
                kind = "closed" if str(d) in closed[cid] else ("news" if str(d) in any_news[cid] else "quiet")
                t = tally[cid]
                t[kind] += 1
                t[(kind, r["departure_options"][0]["level"])] += 1
                t[(kind, "no_day")] += not any(o["safe"] for o in r["departure_options"][:9])
    total = defaultdict(int)
    for _, _, cid in TRIPS + [(None, None, "ALL")]:
        t = total if cid == "ALL" else tally[cid]
        if cid != "ALL":
            for key, v in t.items():
                total[key] += v
        q = t["quiet"] or 1
        print(f"  {cid:18} closed {t['closed']:2} days: red {t[('closed', 'red')]:2}, caution {t[('closed', 'yellow')]:2}, "
              f"clear {t[('closed', 'green')]:2} | quiet {t['quiet']:3} days: red at 08:00 {t[('quiet', 'red')] / q:4.0%}, "
              f"no safe start 08-16 h {t[('quiet', 'no_day')] / q:4.0%}")


if __name__ == "__main__":
    part = sys.argv[1] if len(sys.argv) > 1 else "all"
    for name, fn in (("temps", temps), ("snow", snow), ("roads", roads)):
        if part in (name, "all"):
            fn()

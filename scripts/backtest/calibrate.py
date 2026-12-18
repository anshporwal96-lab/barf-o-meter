"""Learn how far each model's temperature is off at each station, and write backend/barf/calibration.json.

Bias = forecast made the day before minus measured, for the overnight low (17:00-09:00) and the daytime high
(09:00-18:00), per model. Learned on the TRAIN winters only. A correction is kept only where the average of the
models was off by MIN_BIAS or more, in the same direction, in every training winter: a one-winter fluke is not
a pattern worth correcting.
"""
import json
import os
from datetime import datetime, timedelta

from common import BACKEND, CHUNKS, TOWNS, TRAIN, WINTERS, days, path
from barf.weather import MODELS

MIN_BIAS = 1.0
NIGHT, DAY = (-7, 17), (9, 10)      # (first hour from midnight of the day, number of hours)


def extreme(h, idx, key, day, window, pick):
    first = datetime.combine(day, datetime.min.time()) + timedelta(hours=window[0])
    vals = []
    for k in range(window[1]):
        i = idx.get((first + timedelta(hours=k)).strftime("%Y-%m-%dT%H:%M"))
        if i is None or h[key][i] is None:
            return None
        vals.append(h[key][i])
    return pick(vals)


def rows_for(k):
    """{town: [(measured min, measured max, {model: (forecast min, forecast max)})]} for winter k."""
    stations = json.load(open(path("stations.json")))
    chunk = json.load(open(os.path.join(CHUNKS, f"towns_day1_{k}.json")))
    _, start, end = WINTERS[k]
    out = {}
    for town, item in zip(TOWNS, chunk):
        h = item["hourly"]
        idx = {t: i for i, t in enumerate(h["time"])}
        rows = []
        for d in days(start, end):
            m = stations.get(town, {}).get(str(d)) or {}
            if m.get("min") is None:
                continue
            per = {mm: (extreme(h, idx, f"temperature_2m_previous_day1_{mm}", d, NIGHT, min),
                        extreme(h, idx, f"temperature_2m_previous_day1_{mm}", d, DAY, max)) for mm in MODELS}
            if all(v[0] is not None for v in per.values()):
                rows.append((m["min"], m.get("max"), per))
        out[town] = rows
    return out


def bias(rows, j):
    """Per-model and average-of-models bias for the low (j=0) or the high (j=1)."""
    per = {mm: [r[2][mm][j] - r[j] for r in rows if r[j] is not None and r[2][mm][j] is not None] for mm in MODELS}
    avg = [sum(r[2][mm][j] for mm in MODELS) / len(MODELS) - r[j] for r in rows
           if r[j] is not None and all(r[2][mm][j] is not None for mm in MODELS)]
    mean = lambda xs: sum(xs) / len(xs) if xs else None
    return {mm: mean(v) for mm, v in per.items()}, mean(avg)


def main():
    winters = {k: rows_for(k) for k in TRAIN}
    towns = []
    for town, (_, lat, lon, elev) in TOWNS.items():
        rows = [r for k in TRAIN for r in winters[k][town]]
        entry = {"name": town, "lat": lat, "lon": lon, "elev": elev, "days": len(rows)}
        for name, j in (("night", 0), ("day", 1)):
            each = [bias(winters[k][town], j)[1] for k in TRAIN]
            same_way = all(b is not None for b in each) and (all(b > 0 for b in each) or all(b < 0 for b in each))
            if same_way and min(abs(b) for b in each) >= MIN_BIAS:
                entry[name] = {mm: round(b, 1) for mm, b in bias(rows, j)[0].items()}
        print(f"{town:9} {len(rows):4} days  kept: {', '.join(k for k in ('night', 'day') if k in entry) or 'none'}")
        if "night" in entry or "day" in entry:
            towns.append(entry)
    about = ("How far each weather model's temperature was off at weather stations, forecast minus measured, in °C. "
             "night = overnight low (17:00-09:00), day = daytime high (09:00-18:00). Learned from forecasts made the day "
             f"before, winters {' and '.join(WINTERS[k][0] for k in TRAIN)}, against IMD station readings (via OGIMET). "
             f"A correction is kept only where the average of the three models was off by {MIN_BIAS:g} °C or more, the same "
             "way, in every winter. Rebuild with scripts/backtest/calibrate.py.")
    target = os.path.join(BACKEND, "barf", "calibration.json")
    with open(target, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"about": about, "towns": towns}, indent=1, ensure_ascii=False) + "\n")
    print("wrote", os.path.relpath(target))


if __name__ == "__main__":
    main()

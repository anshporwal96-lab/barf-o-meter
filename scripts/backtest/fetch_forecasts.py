"""Archived forecasts from Open-Meteo, for towns and for points along every road.

  towns_day1_{k}  temperature forecast made the day before (Previous Runs API): the fair test for temperatures
  towns_hf_{k}    each model's latest forecast for every hour (Historical Forecast API): snow and rain at towns
  road_{k}_{g}    the same, with every variable the app uses, for ~80 points that stand for the 180 road stretches

The road and snow numbers are the app's best case: the latest forecast for each hour, not the one made a day ahead
(the day-ahead archive has no snow depth or visibility). Stays within Open-Meteo's free limits by pausing between calls.
"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

from common import CHUNKS, TOWNS, TRIPS, WINTERS, path
from barf.route import build_stretches, plan_trip
from barf.weather import FORECAST_VARS, MODELS

PREVIOUS_RUNS = "https://previous-runs-api.open-meteo.com/v1/forecast"
HISTORICAL = "https://historical-forecast-api.open-meteo.com/v1/forecast"


def road_points():
    """One point per run of stretches within 7 km and 150 m of each other; mapping trip -> point per stretch."""
    reps, mapping = [], {}
    for frm, to, _ in TRIPS:
        cur, m = None, []
        for s in build_stretches(plan_trip(frm, to)):
            if cur is None or abs(s.km_mid - cur[1]) > 7 or abs(s.elev - cur[2]) > 150:
                cur = (len(reps), s.km_mid, s.elev)
                reps.append({"lat": s.lat, "lon": s.lon, "elev": s.elev})
            m.append(cur[0])
        mapping[f"{frm}-{to}"] = m
    return reps, mapping


def get(url, params, tag, pause):
    out = os.path.join(CHUNKS, f"{tag}.json")
    if os.path.exists(out):
        return
    full = url + "?" + urllib.parse.urlencode(params)
    for _ in range(6):
        try:
            req = urllib.request.Request(full, headers={"User-Agent": "barf-o-meter-backtest/0.1"})
            data = json.loads(urllib.request.urlopen(req, timeout=120).read())
            json.dump(data if isinstance(data, list) else [data], open(out, "w"))
            print("ok", tag, flush=True)
            time.sleep(pause)
            return
        except urllib.error.HTTPError as e:
            print("HTTP", e.code, tag, e.read()[:150], flush=True)
            time.sleep(65)        # usually the per-minute limit
        except OSError as e:
            print("error", tag, e, flush=True)
            time.sleep(30)


def where(points):
    return {"latitude": ",".join(f"{p['lat']:.4f}" for p in points),
            "longitude": ",".join(f"{p['lon']:.4f}" for p in points),
            "elevation": ",".join(str(round(p["elev"])) for p in points)}


def main():
    reps, mapping = road_points()
    json.dump({"reps": reps, "mapping": mapping}, open(path("road_points.json"), "w"))
    print(f"{sum(len(v) for v in mapping.values())} road stretches -> {len(reps)} points")
    towns = [{"lat": t[1], "lon": t[2], "elev": t[3]} for t in TOWNS.values()]
    models = ",".join(["best_match"] + MODELS)
    for k, (_, start, end) in enumerate(WINTERS):
        # 3 days before the winter for the look-back rules, 1 after for the last day's trips
        span = {"start_date": str(start - timedelta(days=3)), "end_date": str(end + timedelta(days=1)),
                "timezone": "Asia/Kolkata"}
        get(PREVIOUS_RUNS, {**where(towns), **span, "hourly": "temperature_2m_previous_day1", "models": models},
            f"towns_day1_{k}", 8)
        get(HISTORICAL, {**where(towns), **span, "hourly": "temperature_2m,precipitation,snowfall,rain",
                         "models": ",".join(MODELS)}, f"towns_hf_{k}", 8)
        for g in range(0, len(reps), 5):
            get(HISTORICAL, {**where(reps[g:g + 5]), **span, "hourly": ",".join(FORECAST_VARS),
                             "models": ",".join(MODELS)}, f"road_{k}_{g:03d}", 25)
    print("done")


if __name__ == "__main__":
    main()

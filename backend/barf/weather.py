"""Fetch hourly weather for every stretch in ONE request (Open-Meteo, free, no API key).

Modes:
  forecast - live forecast, including the last 3 days (needed for black ice / avalanche look-back)
  replay   - a real past day, from Open-Meteo's historical archive (for backtesting a known storm)
  sample   - a built-in synthetic storm scenario that works offline (clearly labelled in the UI)
"""
import json
import math
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
TIMEZONE = "Asia/Kolkata"

FORECAST_VARS = [
    "temperature_2m", "dew_point_2m", "precipitation", "rain", "snowfall", "snow_depth",
    "freezing_level_height", "visibility", "wind_speed_10m", "wind_gusts_10m",
]
# The archive has fewer variables (no visibility / freezing level); missing ones are handled as None.
ARCHIVE_VARS = [
    "temperature_2m", "dew_point_2m", "precipitation", "rain", "snowfall", "snow_depth",
    "wind_speed_10m", "wind_gusts_10m",
]
CORE_VARS = ["temperature_2m", "precipitation", "snowfall", "wind_speed_10m"]

# Live forecasts average three global models. One model alone is often several degrees off in
# Himalayan valleys (tested against IMD minimums in Dec 2026); the average was much closer,
# and how far the models disagree tells us how much to trust a warning.
MODELS = ["ecmwf_ifs025", "gfs_seamless", "icon_seamless"]
MODEL_NAMES = {"ecmwf_ifs025": "ECMWF", "gfs_seamless": "GFS", "icon_seamless": "ICON"}

# Forecast models update at most hourly, and every stretch counts towards Open-Meteo's daily limit.
# So trips on the same road share one forecast for a while, however often they are checked.
CACHE_MINUTES = 50
_fc_cache, _fc_cache_lock = {}, threading.Lock()


class WeatherError(Exception):
    pass


CACHE_SECONDS = 20 * 60    # forecasts update hourly; changing vehicle or time shouldn't refetch
_cache, _cache_lock = {}, threading.Lock()


def _get_once(full, timeout):
    req = urllib.request.Request(full, headers={"User-Agent": "barf-o-meter/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            data = json.loads(e.read().decode("utf-8"))
        except Exception:
            raise WeatherError(f"Weather service error (HTTP {e.code})") from e
    except urllib.error.URLError as e:
        raise WeatherError(f"Could not reach the weather service: {e.reason}") from e
    if isinstance(data, dict) and data.get("error"):
        raise WeatherError(data.get("reason", "Weather service error"))
    return data


def _get(url, params, timeout=25):
    full = url + "?" + urllib.parse.urlencode(params)
    with _cache_lock:
        hit = _cache.get(full)
        if hit and time.time() - hit[0] < CACHE_SECONDS:
            return hit[1]
    try:
        data = _get_once(full, timeout)
    except WeatherError as e:
        if "limit" in str(e).lower():
            raise
        time.sleep(1.5)            # one retry for a busy moment at the weather service
        data = _get_once(full, timeout)
    with _cache_lock:
        if len(_cache) > 60:
            _cache.pop(min(_cache, key=lambda k: _cache[k][0]))
        _cache[full] = (time.time(), data)
    return data


def _request(url, points, variables, extra):
    params = {
        "latitude": ",".join(str(p["lat"]) for p in points),
        "longitude": ",".join(str(p["lon"]) for p in points),
        "hourly": ",".join(variables),
        "timezone": TIMEZONE,
        **extra,
    }
    if all(p.get("elev") is not None for p in points):
        # Forecast for the road's own height, not the model's terrain at that spot.
        params["elevation"] = ",".join(str(round(p["elev"])) for p in points)
    data = _get(url, params)
    return data if isinstance(data, list) else [data]


def _to_series(item):
    hourly = item.get("hourly", {})
    series = {"time": hourly.get("time", []), "elevation": item.get("elevation")}
    n = len(series["time"])
    for v in FORECAST_VARS:
        series[v] = hourly.get(v) or [None] * n
    return series


def _mean(values):
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), 2) if vals else None


def _to_blended_series(item, models):
    """One series averaged over the models, plus each model's own series under "models"."""
    hourly = item.get("hourly", {})
    times = hourly.get("time", [])
    n = len(times)
    per_model = {}
    for m in models:
        s = {"time": times, "elevation": item.get("elevation")}
        for v in FORECAST_VARS:
            arr = hourly.get(f"{v}_{m}")
            s[v] = arr if arr and any(x is not None for x in arr) else [None] * n
        if any(x is not None for x in s["temperature_2m"]):
            per_model[m] = s
    if not per_model:
        raise WeatherError("No model returned data")
    blended = {"time": times, "elevation": item.get("elevation"), "models": per_model}
    for v in FORECAST_VARS:
        cols = [s[v] for s in per_model.values()]
        blended[v] = [_mean(c[k] for c in cols) for k in range(n)]
    return blended


# ---------- local corrections ----------
# Global models miss the cold pools and warm slopes of Himalayan valleys: three winters of station
# readings showed them 4 °C too warm at night in Bhuntar and 5-6 °C too cold at Shimla. Near a station
# we know about, each model's temperature is corrected by its own past error (see calibration.json).
FULL_KM, NONE_KM = 5.0, 25.0          # full correction within 5 km of the station, none beyond 25 km
FULL_DZ, NONE_DZ = 200.0, 600.0       # and only for roads at about the station's height
_calibration = None


def _stations():
    global _calibration
    if _calibration is None:
        path = os.path.join(os.path.dirname(__file__), "calibration.json")
        with open(path, encoding="utf-8") as f:
            _calibration = json.load(f)["towns"]
    return _calibration


def _km(a_lat, a_lon, b_lat, b_lon):
    dy = (a_lat - b_lat) * 111.2
    dx = (a_lon - b_lon) * 111.2 * math.cos(math.radians((a_lat + b_lat) / 2))
    return math.hypot(dx, dy)


def _fade(x, full, none):
    return 1.0 if x <= full else max(0.0, (none - x) / (none - full))


def nearest_station(point):
    """(station, weight 0..1) for the calibrated station that applies to this point, or (None, 0)."""
    best, best_w = None, 0.0
    for st in _stations():
        w = (_fade(_km(point["lat"], point["lon"], st["lat"], st["lon"]), FULL_KM, NONE_KM)
             * _fade(abs((point.get("elev") or st["elev"]) - st["elev"]), FULL_DZ, NONE_DZ))
        if w > best_w:
            best, best_w = st, w
    return best, best_w


def _daytime(time_text):
    """0 at night (20:00-08:00), 1 in the afternoon (11:00-17:00), in between on the hours around them."""
    h = int(time_text[11:13])
    if 11 <= h <= 17:
        return 1.0
    if h <= 8 or h >= 20:
        return 0.0
    return (h - 8) / 3 if h < 11 else (20 - h) / 3


def calibrate(points, series_list):
    """Correct each model's temperature and dew point near calibrated stations, then re-average."""
    for p, s in zip(points, series_list):
        st, w = nearest_station(p)
        models = s.get("models")
        if not st or not models:
            continue
        for m, ms in models.items():
            night, day = st.get("night", {}).get(m, 0.0), st.get("day", {}).get(m, 0.0)
            if not (night or day):
                continue
            offsets = [w * (night + (day - night) * _daytime(t)) for t in ms["time"]]
            for v in ("temperature_2m", "dew_point_2m"):
                ms[v] = [None if x is None else round(x - o, 2) for x, o in zip(ms[v], offsets)]
        for v in ("temperature_2m", "dew_point_2m"):
            cols = [ms[v] for ms in models.values()]
            s[v] = [_mean(c[k] for c in cols) for k in range(len(s["time"]))]
        s["calibrated"] = {"station": st["name"], "weight": round(w, 2)}
    return series_list


def describe(series_list, mode):
    """Human label for where the weather came from."""
    models = series_list[0].get("models") if series_list else None
    if mode == "forecast" and models:
        names = [MODEL_NAMES.get(m, m) for m in models]
        text = "Live forecast: average of " + (", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else names[0]) + " (Open-Meteo)"
        near = list(dict.fromkeys(s["calibrated"]["station"] for s in series_list if s.get("calibrated")))
        if near:
            text += ", temperatures corrected near " + (", ".join(near[:-1]) + " and " + near[-1] if len(near) > 1 else near[0])
        return text
    return None


GRID_DEG = 0.04          # forecast points snap to a ~4 km grid (finer than any model's own grid)...
GRID_ELEV_M = 50         # ...and the road height to 50 m, so trips that share road share forecasts
MIN_DAYS = 4             # today and tomorrow's trips; longer requests are slower, so ask only for what is needed


def _grid(p):
    return (round(round(p["lat"] / GRID_DEG) * GRID_DEG, 4), round(round(p["lon"] / GRID_DEG) * GRID_DEG, 4),
            None if p.get("elev") is None else int(round(p["elev"] / GRID_ELEV_M) * GRID_ELEV_M))


def fetch_forecast(points, days=3):
    """Live forecast for each point, reused for CACHE_MINUTES.

    Every point is cached on its own, on a ~4 km / 50 m grid, so a long trip and its alternatives (Delhi ->
    Manali, Delhi -> Solang Nala) fetch the road they share once. The free weather service counts every point
    of a request against a per-minute limit, so this is what lets one check look at several options.
    """
    days = max(MIN_DAYS, days)
    keys = [_grid(p) for p in points]
    now = time.time()
    with _fc_cache_lock:
        for k in [k for k, v in _fc_cache.items() if now - v[0] > CACHE_MINUTES * 60]:
            del _fc_cache[k]
        got = {k: _fc_cache[k][2] for k in keys if k in _fc_cache and _fc_cache[k][1] >= days}
    missing = list(dict.fromkeys(k for k in keys if k not in got))
    if missing:
        shared = _shared_get(missing, days, now)          # what another server fetched a few minutes ago
        got.update(shared)
        missing = [k for k in missing if k not in shared]
    if missing:
        wx = fetch([{"lat": k[0], "lon": k[1], "elev": k[2]} for k in missing], "forecast", days=days)
        got.update(zip(missing, wx))
        with _fc_cache_lock:
            for k, series in zip(missing, wx):
                _fc_cache[k] = (now, days, series)
        _shared_put({k: (now, days, series) for k, series in zip(missing, wx)})
    return [got[k] for k in keys]


def _shared_key(k):
    return f"wx:{k[0]},{k[1]},{k[2]}"


def _shared_get(keys, days, now):
    """Forecasts other servers saved in the shared store (DynamoDB on AWS). Never fails a check."""
    try:
        from .store import get_store
        store = get_store()
        if not hasattr(store, "cache_get"):
            return {}
        found = store.cache_get([_shared_key(k) for k in keys])
    except Exception as e:      # the cache is a shortcut, not a dependency
        print(f"shared forecast cache unavailable: {e}")
        return {}
    out = {}
    for k in keys:
        hit = found.get(_shared_key(k))
        if hit and now - hit[0] < CACHE_MINUTES * 60 and hit[1].get("days", 0) >= days:
            out[k] = hit[1]["series"]
    if out:
        with _fc_cache_lock:
            for k, series in out.items():
                _fc_cache[k] = (found[_shared_key(k)][0], days, series)
    return out


def _shared_put(entries):
    try:
        from .store import get_store
        store = get_store()
        if hasattr(store, "cache_put"):
            store.cache_put({_shared_key(k): (at, {"days": d, "series": s}) for k, (at, d, s) in entries.items()},
                            CACHE_MINUTES * 60)
    except Exception as e:
        print(f"shared forecast cache not saved: {e}")


def fetch(points, mode="forecast", day=None, days=3):
    """Return one hourly series per point (same order as `points`).

    points: list of {"lat", "lon"}; day: a date, required for replay mode.
    """
    if mode == "forecast":
        url, variables = FORECAST_URL, FORECAST_VARS
        extra = {"past_days": 3, "forecast_days": days}
        try:
            items = _request(url, points, variables, {**extra, "models": ",".join(MODELS)})
            return calibrate(points, [_to_blended_series(it, MODELS) for it in items])
        except WeatherError as e:
            if "limit" in str(e).lower():
                raise
            # Fall back to Open-Meteo's single default model below.
    elif mode == "replay":
        if day is None:
            raise WeatherError("Pick a date to replay")
        url, variables = ARCHIVE_URL, ARCHIVE_VARS
        extra = {"start_date": (day - timedelta(days=3)).isoformat(),
                 "end_date": (day + timedelta(days=1)).isoformat()}
    else:
        raise WeatherError(f"Unknown weather mode: {mode}")

    try:
        items = _request(url, points, variables, extra)
    except WeatherError as first_error:
        # If the service rejects a variable, retry with the bare minimum before giving up.
        if "limit" in str(first_error).lower():
            raise
        items = _request(url, points, CORE_VARS, extra)
    return [_to_series(it) for it in items]

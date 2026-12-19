"""Fetch hourly weather for every stretch in ONE request (Open-Meteo, free, no API key).

Modes:
  forecast - live forecast, including the last 3 days (needed for black ice / avalanche look-back)
  replay   - a real past day, from Open-Meteo's historical archive (for backtesting a known storm)
  sample   - a built-in synthetic storm scenario that works offline (clearly labelled in the UI)
"""
import gzip
import json
import math
import os
import socket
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
# What a live request asks for. Open-Meteo counts every 10 values per model as one call, so "rain" is not
# requested: it is precipitation minus the snow's water (7 cm of snow is about 10 mm of water).
REQUEST_VARS = [v for v in FORECAST_VARS if v != "rain"]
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

# The models behind these forecasts run every 6 hours (ECMWF, GFS) or 3 hours (ICON), and every point
# counts towards Open-Meteo's per-minute and daily limits. So a forecast is reused for 90 minutes, and when
# the service is busy or the day's limit is used up, a forecast up to 6 hours old is used (and labelled)
# rather than showing nothing.
CACHE_MINUTES = 90
STALE_HOURS = 6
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
        if isinstance(e.reason, (TimeoutError, socket.timeout)):
            raise WeatherError(SLOW) from e
        raise WeatherError(f"Could not reach the weather service: {e.reason}") from e
    except (TimeoutError, socket.timeout) as e:          # the answer started but never finished
        raise WeatherError(SLOW) from e
    except (OSError, ValueError) as e:                   # a dropped connection or a garbled answer
        raise WeatherError(f"The weather service sent a broken answer ({type(e).__name__})") from e
    if isinstance(data, dict) and data.get("error"):
        raise WeatherError(data.get("reason", "Weather service error"))
    return data


# The page's server must answer within 29 seconds, so one slow answer can't use it all up:
# wait at most 15 s, and retry once (9 s) only after a quick failure, never after a slow one.
FIRST_TIMEOUT_S, RETRY_TIMEOUT_S = 15, 9
SLOW = "The weather service took too long to answer"


def _final(err):
    """Errors where trying again straight away can't help."""
    text = str(err).lower()
    return "limit" in text or "too long" in text


def _get(url, params, timeout=FIRST_TIMEOUT_S):
    full = url + "?" + urllib.parse.urlencode(params)
    with _cache_lock:
        hit = _cache.get(full)
        if hit and time.time() - hit[0] < CACHE_SECONDS:
            return hit[1]
    try:
        data = _get_once(full, timeout)
    except WeatherError as e:
        if _final(e):
            raise
        time.sleep(1.0)            # one retry for a busy moment at the weather service
        data = _get_once(full, RETRY_TIMEOUT_S)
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


def _rain_from(precip, snow):
    """Rain (mm) = precipitation minus the water in the snow (snowfall cm / 0.7), for each hour."""
    return [None if p is None else round(max(0.0, p - (sn or 0) / 0.7), 2) for p, sn in zip(precip, snow)]


def _to_series(item):
    hourly = item.get("hourly", {})
    series = {"time": hourly.get("time", []), "elevation": item.get("elevation")}
    n = len(series["time"])
    for v in FORECAST_VARS:
        series[v] = hourly.get(v) or [None] * n
    if "rain" not in hourly and hourly.get("precipitation"):
        series["rain"] = _rain_from(series["precipitation"], series["snowfall"])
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
        if f"rain_{m}" not in hourly:
            s["rain"] = _rain_from(s["precipitation"], s["snowfall"])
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
        stale = next((s["stale_since"] for s in series_list if s.get("stale_since")), None)
        if stale:
            text += f". The weather service is busy, so this is the forecast we fetched at {stale}"
        return text
    return None


GRID_DEG = 0.1           # forecast points snap to a ~11 km grid: the models' own grids are 11-25 km here...
GRID_ELEV_M = 300        # ...and to 300 m height bands; each stretch's own height is then corrected below
LAPSE_C_PER_M = 0.0065   # air cools ~6.5 °C per km of height (the same correction Open-Meteo applies)
MIN_DAYS = 8             # always the whole 5-day planning range (+ the trip itself): up to 14 days costs one call
                         # per point either way, and a shorter forecast would be refetched for every later day


def _grid(p):
    return (round(round(p["lat"] / GRID_DEG) * GRID_DEG, 4), round(round(p["lon"] / GRID_DEG) * GRID_DEG, 4),
            None if p.get("elev") is None else int(round(p["elev"] / GRID_ELEV_M) * GRID_ELEV_M))


def _at_height(series, elev, stale_since=None):
    """A copy of a grid point's forecast for a stretch at its own height: temperature and dew point move by
    the lapse rate for the difference (at most 150 m, about 1 °C). The cached series is never changed."""
    base = series.get("elevation")
    dz = 0 if elev is None or base is None else elev - base
    if not dz and not stale_since:
        return series

    def shift(s):
        out = dict(s)
        if dz:
            for v in ("temperature_2m", "dew_point_2m"):
                out[v] = [None if x is None else round(x - LAPSE_C_PER_M * dz, 2) for x in s.get(v) or []]
            out["elevation"] = elev
        return out

    out = shift(series)
    if series.get("models"):
        out["models"] = {m: shift(ms) for m, ms in series["models"].items()}
    if stale_since:
        out["stale_since"] = stale_since
    return out


def fetch_forecast(points, days=3):
    """Live forecast for each point, reused for CACHE_MINUTES.

    Every point is cached on its own, on a ~4 km / 50 m grid, so a long trip and its alternatives (Delhi ->
    Manali, Delhi -> Solang Nala) fetch the road they share once. The free weather service counts every point
    of a request against a per-minute limit, so this is what lets one check look at several options.
    """
    days = max(MIN_DAYS, days)
    keys = [_grid(p) for p in points]
    now = time.time()
    fresh_s, stale_s = CACHE_MINUTES * 60, STALE_HOURS * 3600
    with _fc_cache_lock:
        for k in [k for k, v in _fc_cache.items() if now - v[0] > stale_s]:
            del _fc_cache[k]
        got = {k: _fc_cache[k][2] for k in keys
               if k in _fc_cache and _fc_cache[k][1] >= days and now - _fc_cache[k][0] < fresh_s}
    missing = list(dict.fromkeys(k for k in keys if k not in got))
    if missing:
        shared = _shared_get(missing, days, now)          # what another server fetched a few minutes ago
        got.update(shared)
        missing = [k for k in missing if k not in shared]
    stale_since = None
    if missing:
        try:
            wx = _fetch_patiently([{"lat": k[0], "lon": k[1], "elev": k[2]} for k in missing], days)
        except WeatherError:
            # The service is busy or the day's limit is used up: an older forecast beats no forecast.
            old = _stale(missing, days, now)
            if len(old) < len(missing):
                raise
            got.update({k: v[1] for k, v in old.items()})
            stale_since = time.strftime("%H:%M", time.localtime(min(v[0] for v in old.values())))
        else:
            got.update(zip(missing, wx))
            with _fc_cache_lock:
                for k, series in zip(missing, wx):
                    _fc_cache[k] = (now, days, series)
            _shared_put({k: (now, days, series) for k, series in zip(missing, wx)})
    return [_at_height(got[k], p.get("elev"), stale_since) for k, p in zip(keys, points)]


def _fetch_patiently(points, days):
    """Fetch, and if only the per-minute limit was hit and the next minute is near, wait for it once."""
    try:
        return fetch(points, "forecast", days=days)
    except WeatherError as e:
        wait = 61 - time.time() % 60
        if "minutely" not in str(e).lower() or wait > 18:
            raise
        time.sleep(wait)
        return fetch(points, "forecast", days=days)


def _stale(keys, days, now):
    """{key: (saved_at, series)} up to STALE_HOURS old, from this server or the shared store."""
    out = {}
    with _fc_cache_lock:
        for k in keys:
            hit = _fc_cache.get(k)
            if hit and hit[1] >= days and now - hit[0] < STALE_HOURS * 3600:
                out[k] = (hit[0], hit[2])
    rest = [k for k in keys if k not in out]
    if rest:
        out.update(_shared_get(rest, days, now, max_age=STALE_HOURS * 3600, with_time=True))
    return out


def _shared_key(k):
    return f"wx:{k[0]},{k[1]},{k[2]}"


def _shared_get(keys, days, now, max_age=None, with_time=False):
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
        if hit and now - hit[0] < (max_age or CACHE_MINUTES * 60) and hit[1].get("days", 0) >= days:
            out[k] = (hit[0], hit[1]["series"]) if with_time else hit[1]["series"]
    if with_time:
        return out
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
                            STALE_HOURS * 3600)
    except Exception as e:
        print(f"shared forecast cache not saved: {e}")


def fetch(points, mode="forecast", day=None, days=3):
    """Return one hourly series per point (same order as `points`).

    points: list of {"lat", "lon"}; day: a date, required for replay mode.
    """
    if mode == "forecast":
        url, variables = FORECAST_URL, REQUEST_VARS
        extra = {"past_days": 3, "forecast_days": days}
        try:
            items = _request(url, points, REQUEST_VARS, {**extra, "models": ",".join(MODELS)})
            return calibrate(points, [_to_blended_series(it, MODELS) for it in items])
        except WeatherError as e:
            if _final(e):
                raise
            # Fall back to Open-Meteo's single default model below.
    elif mode == "replay":
        if day is None:
            raise WeatherError("Pick a date to replay")
        saved = _replay_saved(points, day)
        if saved is not None:
            return saved
        url, variables = ARCHIVE_URL, ARCHIVE_VARS
        extra = {"start_date": (day - timedelta(days=3)).isoformat(),
                 "end_date": (day + timedelta(days=1)).isoformat()}
    else:
        raise WeatherError(f"Unknown weather mode: {mode}")

    try:
        items = _request(url, points, variables, extra)
    except WeatherError as first_error:
        # If the service rejects a variable, retry with the bare minimum before giving up.
        if _final(first_error):
            raise
        items = _request(url, points, CORE_VARS, extra)
    series = [_to_series(it) for it in items]
    if mode == "replay":
        _replay_save(points, day, series)
    return series


# ---------- past weather never changes ----------
# A replayed day's weather is final once the archive has settled (a week), so it is kept: in memory, in the shared
# store (30 days), and for the storm buttons on the page in replays.json.gz, which ships with the code. Those
# buttons then answer at once and work even when the weather service is down.
REPLAY_FINAL_DAYS = 7
REPLAY_KEEP_S = 30 * 86400
_replay_mem, _replay_bundle = {}, None


def _replay_key(p, day):
    elev = None if p.get("elev") is None else int(round(p["elev"]))
    return f"rp:{p['lat']:.4f},{p['lon']:.4f},{elev}|{day.isoformat()}"


def _bundle():
    global _replay_bundle
    if _replay_bundle is None:
        path = os.path.join(os.path.dirname(__file__), "replays.json.gz")
        try:
            with gzip.open(path, "rt", encoding="utf-8") as f:
                _replay_bundle = json.load(f)
        except FileNotFoundError:
            _replay_bundle = {}
    return _replay_bundle


def _replay_saved(points, day):
    keys = [_replay_key(p, day) for p in points]
    got = {k: _replay_mem.get(k) or _bundle().get(k) for k in keys}
    missing = [k for k, v in got.items() if v is None]
    if missing:
        try:
            from .store import get_store
            store = get_store()
            if hasattr(store, "cache_get"):
                for k, (_, series) in store.cache_get(missing).items():
                    got[k] = _replay_mem[k] = series
        except Exception as e:      # a shortcut, not a dependency
            print(f"shared replay cache unavailable: {e}")
    if any(got[k] is None for k in keys):
        return None
    return [got[k] for k in keys]


def _replay_save(points, day, series_list):
    from datetime import date
    if (date.today() - day).days < REPLAY_FINAL_DAYS:
        return
    entries = {_replay_key(p, day): s for p, s in zip(points, series_list)}
    _replay_mem.update(entries)
    try:
        from .store import get_store
        store = get_store()
        if hasattr(store, "cache_put"):
            now = time.time()
            store.cache_put({k: (now, s) for k, s in entries.items()}, REPLAY_KEEP_S)
    except Exception as e:
        print(f"shared replay cache unavailable: {e}")

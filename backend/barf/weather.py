"""Fetch hourly weather for every stretch in ONE request (Open-Meteo, free, no API key).

Modes:
  forecast - live forecast, including the last 3 days (needed for black ice / avalanche look-back)
  replay   - a real past day, from Open-Meteo's historical archive (for backtesting a known storm)
  sample   - a built-in synthetic storm scenario that works offline (clearly labelled in the UI)
"""
import json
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


def describe(series_list, mode):
    """Human label for where the weather came from."""
    models = series_list[0].get("models") if series_list else None
    if mode == "forecast" and models:
        names = [MODEL_NAMES.get(m, m) for m in models]
        return "Live forecast: average of " + (", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else names[0]) + " (Open-Meteo)"
    return None


def fetch_forecast(points, days=3):
    """Live forecast for `days` days from today, reused for CACHE_MINUTES."""
    days = max(3, days)
    key = (days, tuple((p["lat"], p["lon"], p.get("elev")) for p in points))
    with _fc_cache_lock:
        hit = _fc_cache.get(key)
        if hit and time.time() - hit[0] < CACHE_MINUTES * 60:
            return hit[1]
    wx = fetch(points, "forecast", days=days)
    with _fc_cache_lock:
        now = time.time()
        for k in [k for k, v in _fc_cache.items() if now - v[0] > CACHE_MINUTES * 60]:
            del _fc_cache[k]
        _fc_cache[key] = (now, wx)
    return wx


def fetch(points, mode="forecast", day=None, days=3):
    """Return one hourly series per point (same order as `points`).

    points: list of {"lat", "lon"}; day: a date, required for replay mode.
    """
    if mode == "forecast":
        url, variables = FORECAST_URL, FORECAST_VARS
        extra = {"past_days": 3, "forecast_days": days}
        try:
            items = _request(url, points, variables, {**extra, "models": ",".join(MODELS)})
            return [_to_blended_series(it, MODELS) for it in items]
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

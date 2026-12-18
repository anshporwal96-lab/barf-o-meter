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

# Forecast models update at most hourly, and every stretch counts towards Open-Meteo's daily limit.
# So trips on the same road share one forecast for a while, however often they are checked.
CACHE_MINUTES = 50
_cache, _cache_lock = {}, threading.Lock()


class WeatherError(Exception):
    pass


def _get(url, params, timeout=25):
    full = url + "?" + urllib.parse.urlencode(params)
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


def fetch_forecast(points, days=3):
    """Live forecast for `days` days from today, reused for CACHE_MINUTES."""
    days = max(3, days)
    key = (days, tuple((p["lat"], p["lon"], p.get("elev")) for p in points))
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < CACHE_MINUTES * 60:
            return hit[1]
    wx = fetch(points, "forecast", days=days)
    with _cache_lock:
        now = time.time()
        for k in [k for k, v in _cache.items() if now - v[0] > CACHE_MINUTES * 60]:
            del _cache[k]
        _cache[key] = (now, wx)
    return wx


def fetch(points, mode="forecast", day=None, days=3):
    """Return one hourly series per point (same order as `points`).

    points: list of {"lat", "lon"}; day: a date, required for replay mode.
    """
    if mode == "forecast":
        url, variables = FORECAST_URL, FORECAST_VARS
        extra = {"past_days": 3, "forecast_days": days}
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

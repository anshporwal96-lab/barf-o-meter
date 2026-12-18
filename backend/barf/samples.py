"""A SYNTHETIC storm scenario so the app can be demoed offline.

This is made-up data, shaped like a typical Himalayan winter storm:
heavy snow from 8 PM the night before until 9 AM on the travel day,
then clearing, with a hard freeze the next night. The UI always labels it as sample data.
"""
import math
from datetime import datetime, timedelta

STORM_START_H = -4   # 20:00 the evening before the travel day
STORM_END_H = 9      # 09:00 on the travel day
STORM_PRECIP_MM = 2.5


def _point_series(elev, day, storm_start, storm_end):
    start = datetime(day.year, day.month, day.day) - timedelta(days=3)
    s = {k: [] for k in ["time", "temperature_2m", "dew_point_2m", "precipitation", "rain",
                         "snowfall", "snow_depth", "freezing_level_height", "visibility",
                         "wind_speed_10m", "wind_gusts_10m"]}
    depth = 0.10  # metres of old snow on the ground
    for h in range(24 * 6):
        t = start + timedelta(hours=h)
        rel = (t - datetime(day.year, day.month, day.day)).total_seconds() / 3600
        storm = storm_start <= rel < storm_end
        temp = 8 - (elev - 2000) * 0.0065 + 5 * math.sin(2 * math.pi * (t.hour - 9) / 24)
        if storm:
            temp -= 6
        precip = STORM_PRECIP_MM if storm else 0.0
        snow = round(precip * 0.7, 2) if temp <= 1 else 0.0
        rain = 0.0 if snow else precip
        depth += snow / 100
        if temp > 1 and not storm:
            depth = max(0.0, depth - 0.002)
        s["time"].append(t.strftime("%Y-%m-%dT%H:00"))
        s["temperature_2m"].append(round(temp, 1))
        s["dew_point_2m"].append(round(temp - (0.5 if storm else 4), 1))
        s["precipitation"].append(precip)
        s["rain"].append(rain)
        s["snowfall"].append(snow)
        s["snow_depth"].append(round(depth, 3))
        s["freezing_level_height"].append(round(elev + temp / 0.0065))
        s["visibility"].append(150 if (storm and snow and elev > 2600) else (2000 if storm else 20000))
        s["wind_speed_10m"].append(20 if storm else 8)
        s["wind_gusts_10m"].append(45 if storm else 15)
    s["elevation"] = elev
    return s


def fetch(points, day, storm=(STORM_START_H, STORM_END_H)):
    """storm: (start, end) in hours from midnight at the start of the travel day."""
    return [_point_series(p["elev"], day, *storm) for p in points]

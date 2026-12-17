"""Hazard rules for one stretch at the hour the traveller reaches it.

We do NOT forecast weather ourselves: we take professional model forecasts and apply
well-known physical rules. Every threshold below is a starting point to tune by
backtesting real storm days — not a validated safety standard.
"""

LEVELS = ["green", "yellow", "red", "closed"]

THRESHOLDS = {
    # fresh snow (cm) in the 6 hours before arrival: (yellow from, red from)
    "snow_6h_cm": {"2wd": (0.5, 3.0), "4x4": (3.0, 8.0)},
    "visibility_m": (1000, 200),          # yellow below 1000 m, red below 200 m
    "blowing_snow_gust_kmh": 40,
    "black_ice_temp_c": 0.5,
    # only on avalanche-prone stretches: yellow from 15 cm in 48 h, red from 30 cm in 24 h
    "avalanche_48h_yellow_cm": 15,
    "avalanche_24h_red_cm": 30,
    "wind_chill_c": -15,
}


def worst(levels):
    levels = list(levels) or ["green"]
    return max(levels, key=LEVELS.index)


def _val(series, var, i):
    arr = series.get(var) or []
    return arr[i] if 0 <= i < len(arr) else None


def _window(series, var, i, hours):
    """Values for the `hours` hours ending at index i (inclusive), skipping missing ones."""
    arr = series.get(var) or []
    return [v for v in arr[max(0, i - hours + 1): i + 1] if v is not None]


def wind_chill(temp_c, wind_kmh):
    """Standard wind-chill formula (valid for temp <= 10 °C and wind > 4.8 km/h)."""
    if temp_c is None or wind_kmh is None or temp_c > 10 or wind_kmh <= 4.8:
        return temp_c
    v = wind_kmh ** 0.16
    return 13.12 + 0.6215 * temp_c - 11.37 * v + 0.3965 * temp_c * v


def _snowfall_window(series, i, hours):
    snow = _window(series, "snowfall", i, hours)
    if snow:
        return sum(snow)
    # Fallback when a data source has no snowfall field: precipitation at <= 1 °C counts as snow.
    precip = (series.get("precipitation") or [])[max(0, i - hours + 1): i + 1]
    temps = (series.get("temperature_2m") or [])[max(0, i - hours + 1): i + 1]
    return sum(p * 0.7 for p, t in zip(precip, temps) if p and t is not None and t <= 1)


def assess_stretch(stretch, series, i, vehicle="2wd"):
    """Return a list of hazards: {type, level, message}. Empty list = all clear."""
    if stretch.tunnel:
        return [{"type": "tunnel", "level": "green",
                 "message": "Inside the tunnel: weather does not apply, but check that the portals are open."}]
    if i is None:
        return [{"type": "data", "level": "yellow",
                 "message": "No forecast data for this time. Treat with caution."}]

    hazards = []
    elev = series.get("elevation") or stretch.elev
    temp = _val(series, "temperature_2m", i)
    dew = _val(series, "dew_point_2m", i)

    # 1. Fresh snow on the road
    s6 = _snowfall_window(series, i, 6)
    y, r = THRESHOLDS["snow_6h_cm"]["4x4" if vehicle == "4x4" else "2wd"]
    if s6 >= y:
        msg = f"{s6:.1f} cm of fresh snow in the 6 hours before you reach it"
        fl = _val(series, "freezing_level_height", i)
        if fl is not None and fl < elev:
            msg += f" (freezing level {fl:,.0f} m is below the road at ~{elev:,.0f} m, so it falls as snow)"
        hazards.append({"type": "snow", "level": "red" if s6 >= r else "yellow", "message": msg + "."})

    # 2. Black ice: moisture on the road + temperature at or below freezing (+ shade makes it worse)
    if temp is not None and temp <= THRESHOLDS["black_ice_temp_c"]:
        rain12 = sum(_window(series, "rain", i, 12))
        precip12 = sum(_window(series, "precipitation", i, 12))
        depth = _val(series, "snow_depth", i) or 0
        max_t12 = max(_window(series, "temperature_2m", i, 12) or [temp])
        melt = depth > 0.01 and max_t12 > 1
        moisture = rain12 > 0.1 or precip12 > 0.1 or melt
        near_saturation = dew is not None and (temp - dew) <= 1.0
        if moisture or near_saturation:
            level = "red" if (moisture and temp <= -1) else "yellow"
            why = []
            if melt:
                why.append("snow melted earlier and is refreezing")
            if rain12 > 0.1:
                why.append("rain in the last 12 h")
            if near_saturation and not why:
                why.append("air is almost saturated (frost)")
            if stretch.shaded:
                why.append("shaded stretch, ice lasts longer")
                level = "red"
            hazards.append({"type": "black_ice", "level": level,
                            "message": f"Black ice likely ({temp:.0f} °C; " + ", ".join(why or ["wet road"]) + ")."})

    # 3. Visibility / whiteout
    vis = _val(series, "visibility", i)
    vy, vr = THRESHOLDS["visibility_m"]
    if vis is not None and vis < vy:
        hazards.append({"type": "visibility", "level": "red" if vis < vr else "yellow",
                        "message": f"Visibility about {vis:,.0f} m."})
    gust = _val(series, "wind_gusts_10m", i)
    snow_now = _val(series, "snowfall", i) or 0
    if gust is not None and gust >= THRESHOLDS["blowing_snow_gust_kmh"] and snow_now >= 0.5:
        hazards.append({"type": "whiteout", "level": "red",
                        "message": f"Snow with gusts of {gust:.0f} km/h: whiteout risk."})

    # 4. Avalanche-FAVOURABLE conditions (we never predict avalanches)
    if stretch.avalanche_prone:
        s48 = _snowfall_window(series, i, 48)
        s24 = _snowfall_window(series, i, 24)
        ay, ar = THRESHOLDS["avalanche_48h_yellow_cm"], THRESHOLDS["avalanche_24h_red_cm"]
        rain_on_snow = sum(_window(series, "rain", i, 24)) > 0.5 and s48 >= ay
        if s48 >= ay or rain_on_snow:
            hazards.append({
                "type": "avalanche", "level": "red" if (s24 >= ar or rain_on_snow) else "yellow",
                "message": f"Conditions favour avalanches on the slopes above ({s48:.0f} cm fresh snow in 48 h"
                           + (", rain on snow" if rain_on_snow else "")
                           + "). Barf-o-Meter does not predict avalanches: follow official warnings."})

    # 5. Severe cold, matters if you get stuck
    wc = wind_chill(temp, _val(series, "wind_speed_10m", i))
    if wc is not None and wc <= THRESHOLDS["wind_chill_c"]:
        hazards.append({"type": "cold", "level": "yellow",
                        "message": f"Feels like {wc:.0f} °C. Carry blankets, food, water and a full tank."})

    return hazards

"""Hazard rules for one stretch at the hour the traveller reaches it.

We do NOT forecast weather ourselves: we take professional model forecasts and apply
well-known physical rules. Every threshold below is a starting point to tune by
backtesting real storm days — not a validated safety standard.
"""
from . import vehicles

LEVELS = ["green", "yellow", "red", "closed"]

THRESHOLDS = {
    # Fresh-snow and wind limits depend on the vehicle: see vehicles.py
    "visibility_m": (1000, 200),          # yellow below 1000 m, red below 200 m
    "blowing_snow_gust_kmh": 40,
    "black_ice_temp_c": 0.5,
    "melt_day_temp_c": 3.0,               # a day this warm melts snow beside the road
    "melt_depth_drop_m": 0.01,            # or the snow on the ground shrank by 1 cm in 24 h
    # only on avalanche-prone stretches: yellow from 15 cm in 48 h, red from 30 cm in 24 h
    "avalanche_48h_yellow_cm": 15,
    "avalanche_24h_red_cm": 30,
    "wind_chill_c": -15,                  # feels-like temperature for a caution
    "rider_chill_c": (-10, -20),          # two-wheelers: caution / dangerous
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


def _profile(vehicle):
    return vehicle if isinstance(vehicle, dict) else vehicles.get(vehicle)


def _hazard(kind, level, message, **data):
    return {"type": kind, "level": level, "message": message, "data": data}


def assess_stretch(stretch, series, i, vehicle="hatchback"):
    """Return a list of hazards: {type, level, message, data}. Empty list = all clear."""
    v = _profile(vehicle)
    if stretch.tunnel:
        return [_hazard("tunnel", "green", "Inside the tunnel: weather does not apply, but check that the portals are open.")]
    if i is None:
        return [_hazard("data", "yellow", "No forecast data for this time. Treat with caution.")]

    hazards = []
    elev = series.get("elevation") or stretch.elev
    temp = _val(series, "temperature_2m", i)
    dew = _val(series, "dew_point_2m", i)

    # 1. Fresh snow on the road
    s6 = _snowfall_window(series, i, 6)
    y, r = v["snow_cm"]
    if s6 >= y:
        msg = f"{s6:.1f} cm of fresh snow in the 6 hours before you reach it"
        fl = _val(series, "freezing_level_height", i)
        if fl is not None and fl < elev:
            msg += f" (freezing level {fl:,.0f} m is below the road at ~{elev:,.0f} m, so it falls as snow)"
        hazards.append(_hazard("snow", "red" if s6 >= r else "yellow", msg + ".", snow_cm=round(s6, 1)))

    # 2. Black ice: water on the road that freezes.
    #    Water comes from rain, or from snow that really melted: the snow on the ground shrank
    #    on a day above freezing, or the day got clearly warm (>= 3 °C). Snow merely lying
    #    around on a sub-zero day, or snow falling (that's the fresh-snow hazard), is not enough.
    #    A cold, damp night alone (frost) is a caution, never red, except on two wheels / heavy vehicles.
    if temp is not None and temp <= THRESHOLDS["black_ice_temp_c"]:
        rain12 = sum(_window(series, "rain", i, 12))
        depths = _window(series, "snow_depth", i, 24)
        depth = depths[-1] if depths else 0
        # Look back a full day: water from yesterday afternoon's melt stays frozen until the sun is back.
        max_t24 = max(_window(series, "temperature_2m", i, 24) or [temp])
        shrank = bool(depths) and max(depths) - depth >= THRESHOLDS["melt_depth_drop_m"]
        melt = depth > 0.01 and (max_t24 >= THRESHOLDS["melt_day_temp_c"] or (shrank and max_t24 > 0))
        moisture = rain12 > 0.1 or melt
        near_saturation = dew is not None and (temp - dew) <= 1.0
        if moisture or near_saturation:
            level = "red" if (moisture and temp <= -1) else "yellow"
            why = []
            if melt:
                why.append("snow melted in the day and is refreezing")
            if rain12 > 0.1:
                why.append("rain in the last 12 h")
            if near_saturation and not why:
                why.append("air is almost saturated (frost)")
            if v["ice"] == "worse":
                level = "red"
                why.append("very hard to control on ice for your vehicle")
            elif v["ice"] == "chains" and level == "red":
                level = "yellow"
                why.append("chains help")
            hazards.append(_hazard("black_ice", level,
                                   f"Black ice likely ({temp:.0f} °C; " + ", ".join(why or ["wet road"]) + ").",
                                   temp=round(temp, 1), why=why or ["wet road"]))

    # 3. Visibility / whiteout
    vis = _val(series, "visibility", i)
    vy, vr = THRESHOLDS["visibility_m"]
    if vis is not None and vis < vy:
        hazards.append(_hazard("visibility", "red" if vis < vr else "yellow",
                               f"Visibility about {vis:,.0f} m.", visibility_m=round(vis)))
    gust = _val(series, "wind_gusts_10m", i)
    snow_now = _val(series, "snowfall", i) or 0
    if gust is not None and gust >= THRESHOLDS["blowing_snow_gust_kmh"] and snow_now >= 0.5:
        hazards.append(_hazard("whiteout", "red", f"Snow with gusts of {gust:.0f} km/h: whiteout risk.",
                               gust_kmh=round(gust)))
    elif gust is not None and gust >= v["gust_kmh"][0]:
        # 4. Strong wind: tall vehicles and two-wheelers are pushed around first
        hazards.append(_hazard("wind", "red" if gust >= v["gust_kmh"][1] else "yellow",
                               f"Gusts of {gust:.0f} km/h: strong crosswinds for your vehicle.",
                               gust_kmh=round(gust)))

    # 5. Avalanche-FAVOURABLE conditions (we never predict avalanches)
    if stretch.avalanche_prone:
        s48 = _snowfall_window(series, i, 48)
        s24 = _snowfall_window(series, i, 24)
        ay, ar = THRESHOLDS["avalanche_48h_yellow_cm"], THRESHOLDS["avalanche_24h_red_cm"]
        rain_on_snow = sum(_window(series, "rain", i, 24)) > 0.5 and s48 >= ay
        if s48 >= ay or rain_on_snow:
            hazards.append(_hazard(
                "avalanche", "red" if (s24 >= ar or rain_on_snow) else "yellow",
                f"Conditions favour avalanches on the slopes above ({s48:.0f} cm fresh snow in 48 h"
                + (", rain on snow" if rain_on_snow else "")
                + "). Barf-o-Meter does not predict avalanches: follow official warnings.",
                snow48_cm=round(s48), rain_on_snow=rain_on_snow))

    # 6. Severe cold, matters if you get stuck (and all the time on a bike)
    wind = _val(series, "wind_speed_10m", i)
    if v["exposed"] and temp is not None:
        wc = wind_chill(temp, (wind or 0) + v["speed_kmh"])
        cy, cr = THRESHOLDS["rider_chill_c"]
        if wc is not None and wc <= cy:
            hazards.append(_hazard("cold", "red" if wc <= cr else "yellow",
                                   f"Feels like {wc:.0f} °C at riding speed. Frostbite risk on exposed skin.",
                                   feels_like=round(wc)))
    else:
        wc = wind_chill(temp, wind)
        if wc is not None and wc <= THRESHOLDS["wind_chill_c"]:
            hazards.append(_hazard("cold", "yellow",
                                   f"Feels like {wc:.0f} °C. Carry blankets, food, water and a full tank.",
                                   feels_like=round(wc)))

    return hazards

"""The storm demo: a night of changing forecasts, played through the real alert logic.

The weather and the headlines are MADE UP and always labelled so. Everything else is the code that runs
for real trips: the same hazard rules, the same headline reader, the same decision about what is worth a
message. It needs no network and stores nothing.
"""
from datetime import datetime, timedelta

from . import samples, watch
from .news import read_headline
from .advisories import ranges_on_trip
from .route import load_corridor

TRIP = {"from": "Manali", "to": "Keylong", "vehicle": "hatchback"}
PLANNED_H = 10
FIRST_H, LAST_H = -6, 13         # hours from midnight at the start of the travel day

# When each forecast comes out, and when it says the storm will be (start, end).
FORECASTS = [
    (-6, (20, 33), "Forecast: a storm tomorrow night, well after you arrive."),
    (-2, (14, 24), "New forecast: the storm is now due at 14:00 tomorrow."),
    (3, (4, 9), "New forecast: the storm is early. Snow from 04:00 to 09:00."),
]
HEADLINES = [
    (6, "Manali-Leh highway closed beyond Solang Nala after fresh snowfall"),
    (11, "Manali-Leh highway reopened beyond Solang Nala, snow cleared"),
]


def play(now):
    """Every hourly check from the evening before until departure, with any alert it produced."""
    midnight = datetime(now.year, now.month, now.day) + timedelta(days=1)
    planned = midnight + timedelta(hours=PLANNED_H)

    def world(trip, stretches, _planned, t):
        hour = (t - midnight).total_seconds() / 3600
        storm = [s for h, s, _ in FORECASTS if h <= hour][-1]
        points = [{"lat": s.lat, "lon": s.lon, "elev": s.elev} for s in stretches]
        items = []
        for n, (h, title) in enumerate(HEADLINES):
            if h <= hour:
                found = read_headline(title, [load_corridor(c) for c in trip["corridors"]])
                item = {**found, "id": f"demo{n}", "title": title, "text": title, "source": "news",
                        "publisher": "Demo headline", "published": watch.iso(midnight + timedelta(hours=h))}
                items.append((item, ranges_on_trip(item, trip)))
        return samples.fetch(points, midnight.date(), storm), items, [], False

    events = {h: {"kind": "forecast", "text": text} for h, _, text in FORECASTS}
    events.update({h: {"kind": "news", "text": f"News: \u201c{title}\u201d"} for h, title in HEADLINES})

    trip = {**TRIP, "id": "demo", "departure": watch.iso(planned), "alerts": []}
    frames = []
    for h in range(FIRST_H, LAST_H + 1):
        t = midnight + timedelta(hours=h)
        alert = None
        if h == FIRST_H:
            watch.begin(trip, t, world)
        else:
            alert = watch.check(trip, t, world)
        card = watch.public(trip)
        card.pop("alerts")
        frames.append({"time": watch.iso(t), "event": events.get(h), "alert": alert, "trip": card})
    return {"planned": watch.iso(planned), "frames": frames, "checks": len(frames),
            "alerts": sum(1 for f in frames if f["alert"])}

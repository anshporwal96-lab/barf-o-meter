"""Load a route and split it into short stretches.

Each stretch is checked separately, at the hour the traveller reaches it.
"""
import json
import math
import os
from dataclasses import dataclass, field, asdict

ROUTES_DIR = os.path.join(os.path.dirname(__file__), "routes")
STRETCH_KM = 3.0  # target length of one stretch


@dataclass
class Stretch:
    id: int
    name: str
    from_place: str
    to_place: str
    km_start: float
    km_end: float
    lat: float          # midpoint, used for the weather lookup
    lon: float
    elev: float         # approximate; replaced by the weather service's terrain elevation when available
    tunnel: bool
    shaded: bool
    avalanche_prone: bool
    coords: list = field(default_factory=list)  # [[lat, lon], [lat, lon]] for drawing

    @property
    def km_mid(self):
        return (self.km_start + self.km_end) / 2

    def to_dict(self):
        d = asdict(self)
        d["km_mid"] = self.km_mid
        return d


def _lerp(a, b, t):
    return a + (b - a) * t


def load_route(route_id="manali-keylong"):
    path = os.path.join(ROUTES_DIR, f"{route_id}.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def build_stretches(route):
    """Split every leg between two waypoints into ~STRETCH_KM pieces."""
    wps = route["waypoints"]
    stretches = []
    for a, b in zip(wps, wps[1:]):
        leg = a.get("leg", {})
        leg_km = b["km"] - a["km"]
        parts = max(1, math.ceil(leg_km / STRETCH_KM))
        if leg.get("tunnel"):
            parts = 1  # weather does not matter inside the tunnel
        for i in range(parts):
            t0, t1 = i / parts, (i + 1) / parts
            tm = (t0 + t1) / 2
            label = f"{a['name']} → {b['name']}"
            if parts > 1:
                label += f" ({i + 1}/{parts})"
            stretches.append(Stretch(
                id=len(stretches),
                name=label,
                from_place=a["name"],
                to_place=b["name"],
                km_start=round(_lerp(a["km"], b["km"], t0), 2),
                km_end=round(_lerp(a["km"], b["km"], t1), 2),
                lat=round(_lerp(a["lat"], b["lat"], tm), 5),
                lon=round(_lerp(a["lon"], b["lon"], tm), 5),
                elev=round(_lerp(a["elev"], b["elev"], tm)),
                tunnel=bool(leg.get("tunnel")),
                shaded=bool(leg.get("shaded")),
                avalanche_prone=bool(leg.get("avalanche_prone")),
                coords=[
                    [round(_lerp(a["lat"], b["lat"], t0), 5), round(_lerp(a["lon"], b["lon"], t0), 5)],
                    [round(_lerp(a["lat"], b["lat"], t1), 5), round(_lerp(a["lon"], b["lon"], t1), 5)],
                ],
            ))
    return stretches


def place_km(route, name):
    """Road km of every waypoint whose name matches `name` (case-insensitive, partial)."""
    n = name.strip().lower()
    if not n:
        return []
    return [w["km"] for w in route["waypoints"] if n in w["name"].lower() or w["name"].lower() in n]

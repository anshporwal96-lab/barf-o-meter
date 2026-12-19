"""Roads, trips and stretches.

A *corridor* is one road we have data for (routes/<id>.json, built by scripts/build_route.py),
for example Manali → Keylong. Corridors that share a town join into a network, so a trip can
run Kullu → Keylong (Bhuntar–Manali, then Manali–Keylong) or Keylong → Manali (backwards).

A *trip* is a from → to journey over one or more corridors, re-measured from km 0.
It is split into short *stretches*, each checked at the hour the traveller reaches it.
"""
import bisect
import heapq
import json
import math
import os
from dataclasses import dataclass, field, asdict

ROUTES_DIR = os.path.join(os.path.dirname(__file__), "routes")
STRETCH_KM = 3.0      # target length of one stretch
MAX_STRETCHES = 70    # long trips get longer stretches, so one weather request stays small
PLAINS_WEIGHT = 0.35  # a plains km counts as a third of a mountain km when sharing out the stretches
DEFAULT_FROM, DEFAULT_TO = "Manali", "Keylong"


class NoRoute(Exception):
    pass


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
    elev: float         # average road elevation; sent to the weather service so it forecasts for the road
    tunnel: bool
    shaded: bool
    avalanche_prone: bool
    coords: list = field(default_factory=list)  # [[lat, lon], ...] along the road, for drawing
    closes_after: dict = None   # this road's closure rule, if the corridor has one
    speed_factor: float = 1.0   # plains highways are driven ~2.5x faster than mountain roads

    @property
    def km_mid(self):
        return (self.km_start + self.km_end) / 2

    def to_dict(self):
        d = asdict(self)
        d.pop("closes_after", None)   # used by the server only; the page doesn't need it per stretch
        d["km_mid"] = self.km_mid
        return d


def _lerp(a, b, t):
    return a + (b - a) * t


# ---------- corridors ----------

_corridors = {}


def corridor_ids():
    return sorted(f[:-5] for f in os.listdir(ROUTES_DIR) if f.endswith(".json"))


def load_corridor(cid):
    """One road, normalised: leg flags become km zones, tunnels and path are km ranges/points."""
    if cid not in _corridors:
        path = os.path.join(ROUTES_DIR, f"{cid}.json")
        if not os.path.exists(path):
            raise NoRoute(f"Unknown route {cid}")
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        wps = raw["waypoints"]
        zones = [{"from_km": a["km"], "to_km": b["km"],
                  "shaded": bool(a.get("leg", {}).get("shaded")),
                  "avalanche_prone": bool(a.get("leg", {}).get("avalanche_prone"))}
                 for a, b in zip(wps, wps[1:])]
        end = raw["path"][-1][2] if raw.get("path") else wps[-1]["km"]
        _corridors[cid] = {
            "id": cid, "name": raw["name"], "region": raw.get("region", ""),
            "note": raw.get("note", ""), "source": raw.get("source", ""),
            "road_names": raw.get("road_names", []), "aliases": raw.get("aliases", {}),
            # longer highways this road is only part of, and places nearby that are not on it
            "through_names": raw.get("through_names", []), "elsewhere": raw.get("elsewhere", []),
            "news_query": raw.get("news_query", ""),
            # roads the authorities shut after less snow than our general rules expect (see hazards.py, 1c)
            "closes_after": raw.get("closes_after"),
            "speed_factor": raw.get("speed_factor", 1.0),
            # passes shut every winter: {"from": "MM-DD", "to": "MM-DD", "from_place", "to_place", "why"}
            "winter_closed": raw.get("winter_closed"),
            "waypoints": [{k: w[k] for k in ("name", "lat", "lon", "km", "elev")} for w in wps],
            "tunnels": raw.get("tunnels", []),
            "zones": zones,
            "path": raw.get("path") or [[w["lat"], w["lon"], w["km"], w["elev"]] for w in wps],
            "length_km": end,
            "pieces": [{"corridor": cid, "c_from": 0.0, "c_to": end, "t_from": 0.0, "t_to": end}],
        }
    return _corridors[cid]


def load_route(route_id="manali-keylong"):
    """A whole corridor, usable as a trip (kept for callers that think in single routes)."""
    return load_corridor(route_id)


def all_corridors():
    return [load_corridor(c) for c in corridor_ids()]


# ---------- the network ----------

def _graph():
    """place -> [(neighbour place, cost, corridor id, from km, to km)] along each corridor.

    The cost is driving time (km / the road's speed factor), so trips take the usual highway: Shimla -> Manali
    goes via Mandi, not over the narrow Jalori Pass, although both are about 280 km.
    """
    g = {}
    for c in all_corridors():
        wps = c["waypoints"]
        speed = c.get("speed_factor") or 1.0
        for a, b in zip(wps, wps[1:]):
            d = abs(b["km"] - a["km"]) / speed
            g.setdefault(a["name"], []).append((b["name"], d, c["id"], a["km"], b["km"]))
            g.setdefault(b["name"], []).append((a["name"], d, c["id"], b["km"], a["km"]))
    return g


def places():
    """Every town, with its region and the towns reachable from it."""
    g = _graph()
    with open(os.path.join(os.path.dirname(ROUTES_DIR), "towns.json"), encoding="utf-8") as f:
        fixed = json.load(f).get("regions", {})     # towns on roads that cross a state border
    region = {}
    for c in all_corridors():
        for w in c["waypoints"]:
            region.setdefault(w["name"], fixed.get(w["name"], c["region"]))
    seen, groups = set(), []
    for p in region:
        if p in seen:
            continue
        stack, comp = [p], set()
        while stack:
            q = stack.pop()
            if q in comp:
                continue
            comp.add(q)
            stack += [n[0] for n in g.get(q, [])]
        seen |= comp
        groups.append(comp)
    group_of = {p: i for i, comp in enumerate(groups) for p in comp}
    return [{"name": p, "region": region[p], "network": group_of[p]} for p in region]


def plan_trip(frm=DEFAULT_FROM, to=DEFAULT_TO, avoid=()):
    """Quickest road from one town to another, possibly over several corridors (never using those in `avoid`)."""
    g = _graph()
    if frm not in g or to not in g:
        raise NoRoute(f"Pick places from the list (got {frm!r} → {to!r})")
    if frm == to:
        raise NoRoute("Pick two different places")
    dist, prev, heap = {frm: 0.0}, {}, [(0.0, frm)]
    while heap:
        d, p = heapq.heappop(heap)
        if p == to:
            break
        if d > dist.get(p, math.inf):
            continue
        for q, w, cid, k0, k1 in g[p]:
            if cid in avoid:
                continue
            if d + w < dist.get(q, math.inf):
                dist[q] = d + w
                prev[q] = (p, cid, k0, k1)
                heapq.heappush(heap, (d + w, q))
    if to not in dist:
        raise NoRoute(f"No road between {frm} and {to} in our data yet")

    # walk back, then merge consecutive hops on the same corridor into one piece
    hops, p = [], to
    while p != frm:
        q, cid, k0, k1 = prev[p]
        hops.append((cid, k0, k1))
        p = q
    hops.reverse()
    legs = []
    for cid, k0, k1 in hops:
        if legs and legs[-1][0] == cid:
            legs[-1][2] = k1
        else:
            legs.append([cid, k0, k1])
    return _assemble(frm, to, legs)


def _assemble(frm, to, legs):
    trip = {"id": f"{frm}→{to}", "name": f"{frm} → {to}", "from": frm, "to": to,
            "waypoints": [], "tunnels": [], "zones": [], "path": [], "pieces": [],
            "corridors": [], "aliases": {}, "road_names": [], "through_names": [], "elsewhere": []}
    offset = 0.0
    for cid, a, b in legs:
        c = load_corridor(cid)
        lo, hi = min(a, b), max(a, b)
        rev = b < a

        def tk(k, a=a, rev=rev, offset=offset):
            return round(offset + ((a - k) if rev else (k - a)), 3)

        road = _road(c)
        pts = [p for p in road if lo - 1e-6 <= p[2] <= hi + 1e-6]
        ends = [_point_at(road, lo), _point_at(road, hi)]
        if not pts or pts[0][2] > lo + 1e-6:
            pts.insert(0, (ends[0][0], ends[0][1], lo, ends[0][2]))
        if pts[-1][2] < hi - 1e-6:
            pts.append((ends[1][0], ends[1][1], hi, ends[1][2]))
        if rev:
            pts = pts[::-1]
        new_path = [[p[0], p[1], tk(p[2]), p[3]] for p in pts]
        trip["path"] += new_path[1:] if trip["path"] else new_path

        for w in c["waypoints"]:
            if lo - 1e-6 <= w["km"] <= hi + 1e-6:
                nw = {**w, "km": tk(w["km"])}
                if not any(x["name"] == nw["name"] for x in trip["waypoints"]):
                    trip["waypoints"].append(nw)
        for key in ("tunnels", "zones"):
            for z in c[key]:
                z0, z1 = max(lo, z["from_km"]), min(hi, z["to_km"])
                if z1 - z0 > 1e-6:
                    t0, t1 = sorted((tk(z0), tk(z1)))
                    trip[key].append({**z, "from_km": t0, "to_km": t1})
        length = hi - lo
        trip["pieces"].append({"corridor": cid, "c_from": a, "c_to": b,
                               "t_from": round(offset, 3), "t_to": round(offset + length, 3)})
        trip["corridors"].append(cid)
        trip["aliases"].update(c["aliases"])
        trip["road_names"] += c["road_names"]
        trip["through_names"] += c["through_names"]
        trip["elsewhere"] += c["elsewhere"]
        offset += length

    for key in ("waypoints", "tunnels", "zones"):
        trip[key].sort(key=lambda x: x.get("km", x.get("from_km")))
    first = load_corridor(legs[0][0])
    trip["region"] = first["region"]
    trip["note"] = first["note"]
    trip["source"] = first["source"]
    trip["length_km"] = round(offset, 2)
    names = [w["name"] for w in trip["waypoints"]]
    middle = names[1:-1]
    tunnels = [t["name"] for t in trip["tunnels"] if t["name"] != "Tunnel"]
    picks = sorted({len(middle) // 3, (2 * len(middle)) // 3}) if len(middle) > 2 else range(len(middle))
    trip["via"] = tunnels or [middle[i] for i in picks]
    trip["name"] = f"{frm} → {to}" + (f" (via {', '.join(trip['via'])})" if trip["via"] else "")
    return trip


def to_trip_km(trip, cid, k):
    """Corridor km -> trip km, or None if the trip doesn't use that part of the corridor."""
    for p in trip["pieces"]:
        if p["corridor"] != cid:
            continue
        lo, hi = sorted((p["c_from"], p["c_to"]))
        if lo - 1e-6 <= k <= hi + 1e-6:
            return p["t_from"] + abs(k - p["c_from"])
    return None


def span_on_trip(trip, cid, k0, k1):
    """Corridor range -> trip range (clipped to the part the trip uses), or None."""
    for p in trip["pieces"]:
        if p["corridor"] != cid:
            continue
        lo, hi = sorted((p["c_from"], p["c_to"]))
        a, b = max(lo, min(k0, k1)), min(hi, max(k0, k1))
        if b - a > 1e-6 or (a == b and lo <= a <= hi):
            t = sorted((p["t_from"] + abs(a - p["c_from"]), p["t_from"] + abs(b - p["c_from"])))
            return round(t[0], 2), round(t[1], 2)
    return None


# ---------- geometry ----------

def _road(route):
    """The road as a list of (lat, lon, km, elev) points."""
    return [tuple(p) for p in route["path"]]


def _point_at(road, km):
    """(lat, lon, elev) at a road km, interpolated between road points."""
    kms = [p[2] for p in road]
    i = min(max(1, bisect.bisect_left(kms, km)), len(road) - 1)
    a, b = road[i - 1], road[i]
    t = (km - a[2]) / ((b[2] - a[2]) or 1)
    return _lerp(a[0], b[0], t), _lerp(a[1], b[1], t), _lerp(a[3], b[3], t)


def _piece(road, k0, k1):
    """Road points from k0 to k1 km: the two ends plus every road point between them."""
    start, end = _point_at(road, k0), _point_at(road, k1)
    inner = [p for p in road if k0 < p[2] < k1]
    return [(start[0], start[1], k0, start[2])] + inner + [(end[0], end[1], k1, end[2])]


def _covering(ranges, km):
    return next((r for r in ranges if r["from_km"] - 1e-6 <= km <= r["to_km"] + 1e-6), None)


def _corridor_at(trip, km):
    """The corridor this trip km lies on."""
    for p in trip["pieces"]:
        if p["t_from"] - 1e-6 <= km <= p["t_to"] + 1e-6:
            return load_corridor(p["corridor"])
    return {}


def build_stretches(trip, max_stretches=MAX_STRETCHES):
    """Split the trip into ~STRETCH_KM pieces that follow the road. Tunnels are one stretch each."""
    road = _road(trip)
    total = road[-1][2]
    named = ([(w["km"], w["name"]) for w in trip["waypoints"]]
             + [(t["from_km"], t["name"]) for t in trip["tunnels"]]
             + [(t["to_km"], t["name"]) for t in trip["tunnels"]])
    cuts = sorted({0.0, total, *[k for k, _ in named], *[z["from_km"] for z in trip["zones"]],
                   *[z["to_km"] for z in trip["zones"]]})
    cuts = [k for k in cuts if 0 <= k <= total]
    cuts = [k for i, k in enumerate(cuts) if i == 0 or k - cuts[i - 1] > 0.05]
    cuts[-1] = total
    named.sort()

    # Plains roads count for less, so long trips keep short stretches in the mountains, where the weather changes
    # every few km, and longer ones on the plains, where it doesn't (fog covers whole districts).
    def weight(k0, k1):
        return PLAINS_WEIGHT if _corridor_at(trip, (k0 + k1) / 2).get("speed_factor", 1.0) >= 1.8 else 1.0
    weighted = sum((k1 - k0) * weight(k0, k1) for k0, k1 in zip(cuts, cuts[1:]))
    step = max(STRETCH_KM, weighted / max_stretches)

    def pieces(k0, k1):
        if _covering(trip["tunnels"], (k0 + k1) / 2):
            return 1
        return max(1, math.ceil((k1 - k0) * weight(k0, k1) / step - 1e-9))
    # Every gap between two towns rounds up to whole pieces, so a trip with many towns can overshoot the cap.
    while sum(pieces(a, b) for a, b in zip(cuts, cuts[1:])) > max_stretches and step < total:
        step *= 1.1

    stretches = []
    for k0, k1 in zip(cuts, cuts[1:]):
        mid = (k0 + k1) / 2
        tunnel = _covering(trip["tunnels"], mid)
        zone = _covering(trip["zones"], mid) or {}
        before = [n for k, n in named if k <= k0 + 1e-6]
        after = [n for k, n in named if k >= k1 - 1e-6]
        a = before[-1] if before else trip["waypoints"][0]["name"]
        b = after[0] if after else trip["waypoints"][-1]["name"]
        parts = pieces(k0, k1)
        for i in range(parts):
            s0, s1 = _lerp(k0, k1, i / parts), _lerp(k0, k1, (i + 1) / parts)
            piece = _piece(road, s0, s1)
            mid_lat, mid_lon, _ = _point_at(road, (s0 + s1) / 2)
            # Average elevation along the piece, weighted by length, so one noisy point can't skew it.
            elev = sum((q[2] - p[2]) * (p[3] + q[3]) / 2 for p, q in zip(piece, piece[1:])) / ((s1 - s0) or 1)
            label = tunnel["name"] if tunnel else f"{a} → {b}"
            if parts > 1:
                label += f" ({i + 1}/{parts})"
            stretches.append(Stretch(
                id=len(stretches), name=label,
                from_place=tunnel["name"] if tunnel else a, to_place=tunnel["name"] if tunnel else b,
                km_start=round(s0, 2), km_end=round(s1, 2),
                lat=round(mid_lat, 5), lon=round(mid_lon, 5), elev=round(elev),
                tunnel=bool(tunnel),
                shaded=bool(zone.get("shaded")) and not tunnel,
                avalanche_prone=bool(zone.get("avalanche_prone")) and not tunnel,
                coords=[[round(p[0], 5), round(p[1], 5)] for p in piece],
                closes_after=_corridor_at(trip, (s0 + s1) / 2).get("closes_after"),
                speed_factor=_corridor_at(trip, (s0 + s1) / 2).get("speed_factor", 1.0),
            ))
    return stretches


def place_km(route, name):
    """Road km of every place (town or tunnel end) whose name matches `name` (case-insensitive, partial)."""
    n = name.strip().lower().replace("–", "-")
    if not n:
        return []
    out = []
    for w in route["waypoints"]:
        wn = w["name"].lower()
        if n in wn or wn in n:
            out.append(w["km"])
    for t in route.get("tunnels", []):
        tn = t["name"].lower().replace("–", "-")
        if t["name"] != "Tunnel" and (n in tn or tn in n):
            out += [t["from_km"], t["to_km"]]
    return out

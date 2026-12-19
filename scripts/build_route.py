"""Rebuild route files with the real road shape, road elevations and tunnels.

    python scripts/build_route.py                  # every route in backend/barf/routes
    python scripts/build_route.py manali-keylong   # just one

Reads backend/barf/routes/<id>.json, keeps each waypoint's name and leg flags, and:
  1. asks OSRM (OpenStreetMap road data) for the driving route from the first to the last waypoint
     (through every waypoint when the file says "via_waypoints": true),
  2. samples the road every 250 m and looks up the terrain elevation there (Open-Meteo, Copernicus DEM 90 m),
  3. finds tunnels: long straight pieces of road with a mountain above them (the DEM rises far above
     the line between the two ends). Tunnels get their portals' elevations and the nearest name
     from "tunnel_names",
  4. snaps every waypoint to the road and sets its road km.

The result is written back to the same file: "waypoints" (with km and elev), "tunnels" and
"path": [[lat, lon, km, elev], ...]. Run it only when a route changes; the app never calls these services.
"""
import bisect
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROUTES = os.path.join(ROOT, "backend", "barf", "routes")
OSRM = "https://router.project-osrm.org/route/v1/driving/"
ELEVATION = "https://api.open-meteo.com/v1/elevation"
# BARF_ELEVATION=opentopodata: SRTM 30 m from OpenTopoData instead, for long roads (see the elevation step)
TOPO = os.environ.get("BARF_ELEVATION") == "opentopodata"
TOPO_URL = "https://api.opentopodata.org/v1/srtm30m"
STEP_KM = 0.25
LONG_SEGMENT_KM = 0.6     # road pieces longer than this, with no bends, may be a tunnel
MERGE_GAP_KM = 0.3        # join long pieces separated by a short bend
TUNNEL_MIN_KM = 1.5
TUNNEL_COVER_M = 120      # the mountain must rise at least this far above the road inside
UA = {"User-Agent": "barf-o-meter/0.1"}


def get_json(url, tries=6):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.URLError as e:   # includes HTTPError
            busy = getattr(e, "code", None) in (429, 502, 503, 504) or not hasattr(e, "code")
            if not busy or attempt == tries - 1:
                raise
            wait = 20 * (attempt + 1)
            print(f"  service busy ({e}), waiting {wait} s", file=sys.stderr)
            time.sleep(wait)


def dist_km(a, b):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    h = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2)
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def build(route_id):
    path = os.path.join(ROUTES, f"{route_id}.json")
    with open(path, encoding="utf-8") as f:
        route = json.load(f)
    wps = route["waypoints"]

    # 1. Road geometry from OSRM
    # "via_waypoints": route through every town, for roads where the shortest drive between the ends
    # takes another road (Narkanda -> Aut over Jalori, not via Mandi).
    # A town marked "via": false is still placed on the road, but the route isn't forced through its point
    # (a point in the town centre, off the highway, makes the router detour into town and back).
    stops = ([w for i, w in enumerate(wps) if w.get("via", True) or i in (0, len(wps) - 1)]
             if route.get("via_waypoints") else [wps[0], wps[-1]])
    ends = ";".join(f"{w['lon']},{w['lat']}" for w in stops)
    osrm = get_json(OSRM + ends + "?overview=full&geometries=geojson")
    pts = [(c[1], c[0]) for c in osrm["routes"][0]["geometry"]["coordinates"]]
    km = [0.0]
    for a, b in zip(pts, pts[1:]):
        km.append(km[-1] + dist_km(a, b))
    total = km[-1]

    def at(k):
        i = min(max(1, bisect.bisect_left(km, k)), len(km) - 1)
        t = (k - km[i - 1]) / ((km[i] - km[i - 1]) or 1)
        a, b = pts[i - 1], pts[i]
        return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t

    # 2. Sample every STEP_KM and look up elevations (100 points per request)
    ks = [i * STEP_KM for i in range(int(total / STEP_KM) + 1)]
    if total - ks[-1] > 0.01:
        ks.append(total)
    samples = [at(k) for k in ks]
    elev = []
    for j in range(0, len(samples), 100):
        chunk = samples[j:j + 100]
        if TOPO:
            # OpenTopoData counts one request per 100 points (Open-Meteo counts every point), so long roads
            # fit its free limits: 1 request a second, 1000 a day.
            locs = "|".join(f"{p[0]:.5f},{p[1]:.5f}" for p in chunk)
            elev += [r["elevation"] for r in get_json(f"{TOPO_URL}?locations={locs}")["results"]]
            time.sleep(1.1)
        else:
            q = urllib.parse.urlencode({"latitude": ",".join(f"{p[0]:.5f}" for p in chunk),
                                        "longitude": ",".join(f"{p[1]:.5f}" for p in chunk)})
            elev += get_json(f"{ELEVATION}?{q}")["elevation"]
            time.sleep(1.5)
    # fill the odd gap in the data (SRTM has voids in deep gorges) from the neighbours
    known = [i for i, e in enumerate(elev) if e is not None]
    for i, e in enumerate(elev):
        if e is None:
            lo = max((k for k in known if k < i), default=None)
            hi = min((k for k in known if k > i), default=None)
            elev[i] = elev[lo] if hi is None else elev[hi] if lo is None else (elev[lo] + elev[hi]) / 2

    def elev_at(k):
        i = min(max(1, bisect.bisect_left(ks, k)), len(ks) - 1)
        t = (k - ks[i - 1]) / ((ks[i] - ks[i - 1]) or 1)
        return elev[i - 1] + (elev[i] - elev[i - 1]) * t

    # 3. Tunnels
    runs = []
    for i in range(len(pts) - 1):
        if km[i + 1] - km[i] > LONG_SEGMENT_KM:
            if runs and km[i] - runs[-1][1] <= MERGE_GAP_KM:
                runs[-1][1] = km[i + 1]
            else:
                runs.append([km[i], km[i + 1]])
    tunnels = []
    for t0, t1 in runs:
        if t1 - t0 < TUNNEL_MIN_KM:
            continue
        e0, e1 = elev_at(max(0, t0 - 0.1)), elev_at(min(total, t1 + 0.1))
        inside = [(elev[i] - (e0 + (e1 - e0) * (k - t0) / (t1 - t0))) for i, k in enumerate(ks) if t0 < k < t1]
        if not inside or max(inside) < TUNNEL_COVER_M:
            continue   # a long straight road on open ground, not a tunnel
        for i, k in enumerate(ks):
            if t0 < k < t1:
                elev[i] = e0 + (e1 - e0) * (k - t0) / (t1 - t0)
        mid = at((t0 + t1) / 2)
        names = sorted(route.get("tunnel_names", []), key=lambda n: dist_km(mid, (n["lat"], n["lon"])))
        name = names[0]["name"] if names and dist_km(mid, (names[0]["lat"], names[0]["lon"])) < 6 else "Tunnel"
        tunnels.append({"name": name, "from_km": round(t0, 2), "to_km": round(t1, 2)})

    # 4. Snap waypoints to the road
    for i, w in enumerate(wps):
        if i == 0:
            k = 0.0
        elif i == len(wps) - 1:
            k = total
        else:
            best = min(range(len(samples)), key=lambda j: dist_km((w["lat"], w["lon"]), samples[j]))
            off = dist_km((w["lat"], w["lon"]), samples[best])
            if off > 1.5:
                print(f"  warning: {w['name']} is {off:.1f} km from the road", file=sys.stderr)
            k = ks[best]
        lat, lon = at(k)
        w.update(lat=round(lat, 5), lon=round(lon, 5), km=round(k, 2), elev=round(elev_at(k)))

    route["tunnels"] = tunnels
    route["path"] = [[round(p[0], 5), round(p[1], 5), round(k, 2), round(e)]
                     for p, k, e in zip(samples, ks, elev)]
    route["source"] = ("Road shape: OpenStreetMap contributors (ODbL), routed with OSRM. "
                       + ("Elevation: NASA SRTM 30 m via OpenTopoData. " if TOPO
                          else "Elevation: Copernicus DEM 90 m via Open-Meteo. ")
                       + "Built by scripts/build_route.py.")

    with open(path, "w", encoding="utf-8") as f:
        f.write(dump(route))
    print(f"{route_id}: {total:.1f} km, {len(route['path'])} road points, "
          f"tunnels: {', '.join(f'{t['name']} ({t['from_km']}–{t['to_km']} km)' for t in tunnels) or 'none'}")
    for w in wps:
        print(f"  {w['km']:7.2f} km  {w['elev']:5d} m  {w['name']}")


def dump(route):
    """JSON with one waypoint / path point per line, so diffs stay readable."""
    head = {k: v for k, v in route.items() if k not in ("waypoints", "tunnels", "path")}
    lines = ["{"]
    for k, v in head.items():
        lines.append(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)},")
    for key in ("waypoints", "tunnels"):
        lines.append(f'  "{key}": [')
        lines.append(",\n".join("    " + json.dumps(w, ensure_ascii=False) for w in route[key]))
        lines.append("  ],")
    lines.append('  "path": [')
    lines.append(",\n".join("    " + json.dumps(p) for p in route["path"]))
    lines.append("  ]")
    lines.append("}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    ids = sys.argv[1:] or sorted(f[:-5] for f in os.listdir(ROUTES) if f.endswith(".json"))
    for rid in ids:
        build(rid)
        time.sleep(1)

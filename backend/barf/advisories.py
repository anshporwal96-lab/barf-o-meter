"""Official advisories (police / PWD / district notices), news reports and traveller reports.

Advisories are free text like "Manali-Leh road closed beyond Solang Nala, only 4x4 allowed
till Atal Tunnel". We turn them into km ranges ("spans") on every road they mention:
  - with Amazon Bedrock when BEDROCK_MODEL_ID is set,
  - otherwise with a simple keyword parser (works offline).
Spans are stored per road (corridor), so the same notice lands in the right place on any trip,
in either direction. Official advisories always override the forecast. News reports are newest-wins
and expire after a day. Traveller reports fade with age.
"""
import json
import os
import re
from datetime import datetime

from .route import all_corridors, load_corridor, place_km, span_on_trip

STATUSES = ["closed", "4x4_only", "caution", "open"]
REPORT_HALF_LIFE_H = 3.0     # a report loses half its weight every 3 hours
REPORT_MIN_WEIGHT = 0.25     # ignored after ~6 hours
REPORT_RADIUS_KM = 3.0
SINGLE_PLACE_KM = 2.0        # a notice about one place covers this far either side of it

OPEN_RE = re.compile(r"\b(re-?open(?:ed|s|ing)?|restored|resum(?:ed|es|ing)|opened|open|cleared for traffic"
                     r"|(?:two-way )?traffic (?:restored|resumes|moving|allowed))\b")
CLOSED_RE = re.compile(r"\b(closed|closure|closes|blocked|blocks|shut|shuts|suspended|halted|cuts? off|band)\b")
FOURX4_RE = re.compile(r"4\s*[x×]\s*4|four[- ]wheel|\b4wd\b")
CAUTION_RE = re.compile(r"\b(stranded|stuck|rescued|evacuated|slippery|chains|one-way|advisory|avoid|caution"
                        r"|landslide|avalanche|snowfall|snowbound|black ice|frozen"
                        r"|(?:dense|thick|heavy) fog|fog (?:disrupts|hits|blankets|engulfs|grips)|visibility|pile-?up)\b")
MANY_ROADS_RE = re.compile(r"\b\d+\s+roads?\b")
HIGHWAY_NAME = re.compile(r"\b[a-z]+\s*[-–]\s*[a-z]+\s+(?:national highway|highway|road|link|route|stretch)\b")
LOCATION_WORDS = re.compile(r"\b(beyond|between|from|near|at|after|till|until|ahead of|on)\b")
# Closures of things that are not the road: "Gulmarg Gondola closed", "paragliding suspended at Kullu",
# "Sissu village shuts doors to tourists", "train services halted". Ignored unless the road is named too.
NOT_ROAD_RE = re.compile(r"\b(gondola|cable car|ropeway|pony|ponies|zip ?lines?|paragliding|ski slopes?|trains?|rail(?:way)?"
                         r"|flights?|airport|schools?|colleges?|exams?|shops?|markets?|offices?|panchayat|village"
                         r"|rituals?|police station|infrastructure|hotels?|homestays?|internet|power supply|temples?|shrines?"
                         r"|waterfalls?|museums?|parks?|gardens?)\b")
# "Twin tunnels to open in December" is a plan, not today's road.
FUTURE_OPEN_RE = re.compile(r"\b(?:to|will|set to|expected to|likely to|ready to)\s+(?:be\s+)?(?:re-?)?open")
ROAD_WORDS_RE = re.compile(r"\b(roads?|highways?|nh[- ]?\d+|tunnel|traffic|vehicles?|route|stretch|pass)\b")


def classify(text, news=False):
    """closed / 4x4_only / open / caution, or None when a news headline says nothing about roads."""
    t = text.lower()
    allowed = re.search(r"\b(only|allowed|except|permitted|restricted)\b", t)
    # A news explainer like "Why chains and 4x4 matter" is not a restriction.
    if FOURX4_RE.search(t) and (allowed or not (news or CLOSED_RE.search(t))):
        return "4x4_only"
    hits = [(m, s) for s, rx in (("open", OPEN_RE), ("closed", CLOSED_RE)) for m in [rx.search(t)] if m]
    # "Villagers open homes to stranded tourists" is not a road opening: a bare "open" needs a road word.
    hits = [(m.start(), s) for m, s in hits
            if not (news and s == "open" and ((m.group(0) in ("open", "opened") and not ROAD_WORDS_RE.search(t))
                                              or FUTURE_OPEN_RE.search(t)))]
    if hits:
        status = min(hits)[1]
        if news and status == "closed" and MANY_ROADS_RE.search(t):
            return "caution"    # "150 roads closed in Himachal" is a state-wide count, not our road
        return status
    if CAUTION_RE.search(t):
        return "caution"
    return None if news else "caution"


CAUTION_TOPICS = [
    (r"\b(stranded|stuck|traffic jam|jams?|queues?)\b", "Vehicles stuck"),
    (r"\bfog|visibility|pile-?up", "Fog on the road"),
    (r"avalanche", "Avalanche warning"),
    (r"landslide|shooting stones", "Landslide"),
    (r"slippery|black ice|frozen|freez", "Slippery roads"),
    (r"advisory|avoid|caution", "Travel advisory"),
    (r"snow", "Snowfall reported"),
    (r"one-way", "One-way traffic"),
]


def caution_topic(text):
    t = text.lower()
    return next((label for rx, label in CAUTION_TOPICS if re.search(rx, t)), "Caution")


# Towns that share a name with one elsewhere: a plain "Srinagar" is not Kashmir's Srinagar when the text is about
# Garhwal, and a plain "Rampur" is not Rampur Bushahr when it is about Moradabad. (The other town's own name,
# "Srinagar (Garhwal)" or "Rampur (UP)", is matched through its road's aliases.)
HOMONYMS = {
    "srinagar": re.compile(r"\b(garhwal|uttarakhand|badrinath|kedarnath|rishikesh|pauri|rudraprayag|devprayag|chamoli|tehri)\b"),
    "rampur": re.compile(r"\b(moradabad|bareilly|uttar pradesh|u\.p\.|up police|rudrapur|azam khan)\b"),
}
REGION_NAMES = re.compile(r"\bjammu\s*(?:and|&|-)?\s*kashmir\b|\bkullu district\b|\bshimla district\b")


def _mentioned_places(route, text):
    """Places on this road named in the text, in road order."""
    t = REGION_NAMES.sub(" ", text.lower().replace("–", "-"))   # "Jammu & Kashmir police" is not the town of Jammu
    found = set()
    for alias, name in route.get("aliases", {}).items():
        if alias in t:
            found.add(name)
    for w in route["waypoints"]:
        name = w["name"].lower()
        if name in HOMONYMS and HOMONYMS[name].search(t):
            continue
        if re.search(r"\b" + re.escape(name) + r"\b", t):
            found.add(w["name"])
    for tn in route.get("tunnels", []):
        if tn["name"] != "Tunnel" and tn["name"].lower().replace("–", "-") in t:
            found.add(tn["name"])

    def km(name):
        k = place_km(route, name)
        return min(k) if k else 1e9
    return sorted(found, key=km)


def _names_road(route, text):
    t = text.lower().replace("–", "-")
    return any(n in t for n in route.get("road_names", []))


def _names_through(route, text):
    """A longer highway this road is only part of, like "Srinagar-Leh highway" for Srinagar -> Sonamarg."""
    t = text.lower().replace("–", "-")
    return any(re.search(r"\b" + re.escape(n) + r"\b", t) for n in route.get("through_names", []))


def not_about_road(text):
    """A gondola, train or village closure, with no road in the sentence."""
    t = text.lower()
    return bool(NOT_ROAD_RE.search(t)) and not ROAD_WORDS_RE.search(t)


def names_somewhere_else(text, corridors):
    """Names another road ("Kishtwar-Sinthan road") or a place off our roads ("Rohtang Pass", "Zojila")."""
    t = text.lower().replace("–", "-")
    if HIGHWAY_NAME.search(t):
        return True
    return any(re.search(r"\b" + re.escape(n) + r"\b", t) for c in corridors for n in c.get("elsewhere", []))


def _road_section(route, text):
    """'Tangmarg-Gulmarg road' -> both ends, when both are places on this road."""
    for m in HIGHWAY_NAME.finditer(text.lower().replace("–", "-")):
        ends = [p.strip() for p in re.split(r"\s*-\s*", m.group(0).rsplit(" ", 1)[0].replace("national", ""))]
        names = [_mentioned_places(route, e) for e in ends[:2]]
        if len(names) == 2 and names[0] and names[1]:
            return [names[0][0], names[1][0]]
    return []


def parse_with_keywords(route, text):
    t = text.lower()
    # "Manali-Leh highway" names the road, not the closed stretch; "Srinagar-Leh" alone names a highway, not Srinagar.
    t_places = HIGHWAY_NAME.sub(" ", t.replace("–", "-"))
    for n in route.get("through_names", []) + route.get("road_names", []):
        t_places = re.sub(r"\b" + re.escape(n) + r"\b", " ", t_places)
    m = LOCATION_WORDS.search(t_places)
    places = _mentioned_places(route, t_places[m.start():]) if m else []
    if not places:
        places = _mentioned_places(route, t_places)
    if not places:
        places = _road_section(route, t)
    # "beyond Solang" / "after Sissu" mean "from there to the end"; "after snowfall" does not.
    beyond = bool(re.search(r"\b(beyond|ahead of)\b", t)) or any(
        re.search(r"\bafter\s+(the\s+)?" + re.escape(p.lower()), t) for p in places)
    return {"status": classify(text), "places": places, "beyond": beyond, "parser": "keywords"}


BEDROCK_PROMPT = """You read Indian road advisories for the road: {places}.
Return ONLY a JSON object, no other text:
{{"status": "closed" | "4x4_only" | "caution" | "open",
  "places": [names copied exactly from the road's list that the advisory covers, in road order],
  "beyond": true if the advisory applies from the first place to the end of the road, else false,
  "reason": "short reason in plain English"}}
Advisory: {text}"""


def parse_with_bedrock(route, text, model_id):
    import boto3  # available in AWS Lambda
    names = [w["name"] for w in route["waypoints"]] + [t["name"] for t in route.get("tunnels", [])]
    client = boto3.client("bedrock-runtime")
    resp = client.converse(
        modelId=model_id,
        messages=[{"role": "user", "content": [{"text": BEDROCK_PROMPT.format(places=", ".join(names), text=text)}]}],
        inferenceConfig={"maxTokens": 300, "temperature": 0},
    )
    raw = resp["output"]["message"]["content"][0]["text"]
    match = re.search(r"\{.*\}", raw, re.S)
    data = json.loads(match.group(0)) if match else {}
    status = data.get("status") if data.get("status") in STATUSES else "caution"
    places = [p for p in data.get("places", []) if p in names]   # never trust names the model invents
    return {"status": status, "places": places, "beyond": bool(data.get("beyond")),
            "reason": str(data.get("reason", ""))[:200], "parser": "bedrock"}


def _spans(route, parsed, whole_road, each_place=False):
    """km ranges on this road for the parsed advisory (empty if it isn't on this road).

    each_place: a news caution like "snow in Kufri and Narkanda" covers each place, not everything between.
    """
    end_km = route["length_km"]

    def around(k):
        return max(0, k - SINGLE_PLACE_KM), min(end_km, k + SINGLE_PLACE_KM)

    groups = [place_km(route, p) for p in parsed["places"]]
    kms = sorted(k for g in groups for k in g)
    if not kms:
        return [(0.0, end_km)] if whole_road else []
    if parsed.get("beyond"):
        return [(kms[0], end_km)]
    if each_place:
        return [(min(g), max(g)) if len(g) > 1 else around(g[0]) for g in groups if g]
    if kms[0] == kms[-1]:
        return [around(kms[0])]
    return [(kms[0], kms[-1])]


def locate(text, corridors=None, model_id=None, news=False):
    """Read an advisory and place it on every road it mentions.

    Returns {status, places, parser, reason?, spans: [{corridor, from_km, to_km, places}]}.
    """
    corridors = corridors if corridors is not None else all_corridors()
    status = classify(text, news=news)
    out = {"status": status, "places": [], "parser": "keywords", "spans": []}
    through_only = []     # roads we only know are part of a longer highway that was reported closed
    # "Srinagar-Jammu highway closed" names NH-44. Mughal Road also runs from Jammu to Srinagar, but the two
    # towns in a highway's name don't put it on any road that isn't called that.
    named = {c["id"] for c in corridors if _names_road(c, text)}
    full_text = text
    for c in corridors:
        text = HIGHWAY_NAME.sub(" ", full_text.lower().replace("–", "-")) if named and c["id"] not in named else full_text
        through = _names_through(c, text)
        if not (_mentioned_places(c, text) or _names_road(c, text) or through):
            continue
        parsed = None
        if model_id:
            try:
                parsed = parse_with_bedrock(c, text, model_id)
            except Exception as e:   # fall back rather than fail the request
                out["note"] = f"Bedrock unavailable, used keyword parser ({str(e)[:120]})"
        if parsed is None:
            parsed = parse_with_keywords(c, text)
        whole = _names_road(c, text) or (through and not parsed["places"])
        spans = _spans(c, parsed, whole, each_place=news and status == "caution")
        if not spans:
            continue
        if through and not parsed["places"] and not _names_road(c, text):
            through_only.append(c["id"])
        out["spans"] += [{"corridor": c["id"], "from_km": round(a, 2), "to_km": round(b, 2),
                          "places": parsed["places"]} for a, b in spans]
        out["places"] += [p for p in parsed["places"] if p not in out["places"]]
        out["parser"] = parsed["parser"]
        if parsed.get("reason"):
            out["reason"] = parsed["reason"]
        if parsed["parser"] == "bedrock" and not news:
            out["status"] = parsed["status"]
    if through_only and out["status"] in ("closed", "4x4_only"):
        # "Srinagar-Leh highway closed" is nearly always at Zojila, far beyond Sonamarg; "Manali-Leh highway
        # closed" beyond Keylong. We can't tell where, so it is a caution, unless the same notice closes
        # one of our roads by name, in which case the longer highway's mention is dropped.
        direct = [sp for sp in out["spans"] if sp["corridor"] not in through_only]
        if direct:
            out["spans"] = direct
        else:
            out["status"] = "caution"
            out["topic"] = "Highway closed further along"
            out["further_along"] = True
            return out
    if out["status"] == "caution":
        out["topic"] = caution_topic(full_text)
    return out


def parse_advisory(text, valid_until=None):
    """A pasted official notice -> stored advisory."""
    found = locate(text, model_id=os.environ.get("BEDROCK_MODEL_ID"))
    return {**found, "status": found["status"] or "caution", "text": text, "valid_until": valid_until,
            "source": "official"}


def in_winter_window(day, rule):
    """True if `day` falls in a yearly window like {"from": "11-15", "to": "05-31"} (which may wrap the new year)."""
    md = (day.month, day.day)
    lo = tuple(int(x) for x in rule["from"].split("-"))
    hi = tuple(int(x) for x in rule["to"].split("-"))
    return lo <= md <= hi if lo <= hi else (md >= lo or md <= hi)


def seasonal_advisories(trip, day, news_items=()):
    """Passes that are shut every winter (Zojila, Baralacha La, Pir Ki Gali, Badrinath), as closures on this trip.

    Dates move a little each year. When a recent headline says the pass is open again (it opened early, or
    hasn't shut yet), the news wins: the closure becomes a caution that quotes the headline.
    """
    out = []
    for cid in dict.fromkeys(trip["corridors"]):
        c = load_corridor(cid)
        rule = c.get("winter_closed")
        if not rule or not in_winter_window(day, rule):
            continue
        km = {w["name"]: w["km"] for w in c["waypoints"]}
        a, b = sorted((km[rule["from_place"]], km[rule["to_place"]]))
        adv = {"id": f"winter-{cid}", "status": "closed", "source": "seasonal",
               "title": f"Closed for winter between {rule['from_place']} and {rule['to_place']}",
               "reason": rule["why"], "spans": [{"corridor": cid, "from_km": a, "to_km": b}]}
        ranges = ranges_on_trip(adv, trip)
        if not ranges:
            continue
        opened = [n for n in news_items if n.get("status") == "open" and n.get("active", True)
                  and any(x < b2 and y > a2 for x, y in n.get("ranges", []) for a2, b2 in ranges)]
        if opened:
            n = max(opened, key=lambda x: x.get("published", ""))
            adv = {**adv, "status": "caution", "source": "seasonal_open",
                   "title": f"Usually shut now, but reported open: {n.get('title', '')}",
                   "topic": "Reported open, usually shut in winter", "link": n.get("link")}
        out.append((adv, ranges))
    return out


def ranges_on_trip(adv, trip):
    """Where on this trip the advisory applies: a list of (from_km, to_km)."""
    spans = adv.get("spans")
    if spans is None and adv.get("from_km") is not None:     # saved before spans existed
        spans = [{"corridor": "manali-keylong", "from_km": adv["from_km"], "to_km": adv["to_km"]}]
    out = []
    for s in spans or []:
        r = span_on_trip(trip, s["corridor"], s["from_km"], s["to_km"])
        if r:
            out.append(r)
    return out


def advisory_applies(ranges, stretch, eta, adv):
    if adv.get("valid_until") and eta > datetime.fromisoformat(adv["valid_until"]):
        return False
    return any(stretch.km_end > a and stretch.km_start < b for a, b in ranges)


def advisory_hazard(adv, vehicle):
    status, news = adv["status"], adv.get("source") == "news"
    who = "news report" if news or adv.get("source") == "seasonal_open" else "official advisory"
    if adv.get("source") == "seasonal":
        level, title, who = "closed", "Closed for winter", "every winter"
    elif status == "closed":
        level = "red" if news else "closed"
        title = "Reported closed" if news else "Road closed"
    elif status == "4x4_only":
        if vehicle["four_wd"]:
            level = "green" if vehicle["chains"] else "yellow"
        else:
            level = "red"
        title = "Only 4×4 vehicles allowed" + (": police may also insist on chains" if level == "yellow" else "")
    elif status == "open":
        level, title = "green", "Reported open again"
    else:
        level, title = "yellow", adv.get("topic") or "Caution advisory"
    detail = adv.get("title") or adv.get("reason") or adv.get("text", "")
    return {"type": "news" if news else "official", "level": level,
            "message": f"{title} ({who}): {detail}"[:300],
            "data": {"status": status, "source": adv.get("source", "official"), "detail": detail[:240],
                     "link": adv.get("link"), "publisher": adv.get("publisher"),
                     "published": adv.get("published"), "id": adv.get("id"), "title": title}}


def report_weight(report, now):
    age_h = max(0.0, (now - datetime.fromisoformat(report["created_at"])).total_seconds() / 3600)
    return 0.5 ** (age_h / REPORT_HALF_LIFE_H)


CONFIRM_WITHIN_H = 3        # two "blocked" reports this close in time, from different browsers, confirm each other


def confirm_reports(reports):
    """One anonymous "blocked" report only warns (yellow). It turns a stretch red once a second browser reports
    the same place blocked within a few hours, so one person can't close a road for everyone."""
    blocked = [r for r in reports if r.get("kind") == "blocked" and r.get("by")]
    out = []
    for r in reports:
        if r.get("kind") == "blocked" and r.get("by"):
            t = datetime.fromisoformat(r["created_at"])
            who = {o["by"] for o in blocked if o["place"] == r["place"]
                   and abs((datetime.fromisoformat(o["created_at"]) - t).total_seconds()) <= CONFIRM_WITHIN_H * 3600}
            r = {**r, "confirmed": len(who) >= 2}
        out.append(r)
    return out


def report_hazard(route, report, stretch, now, at=None):
    """A report's weight is judged at the time you reach the stretch (`at`), not when you check:
    a "blocked" report from this morning says little about tonight."""
    kms = place_km(route, report["place"])
    if not kms or min(abs(stretch.km_mid - k) for k in kms) > REPORT_RADIUS_KM:
        return None
    w = report_weight(report, max(now, at or now))
    if w < REPORT_MIN_WEIGHT:
        return None
    kind = report.get("kind", "other")
    if kind == "clear":
        level = "green"   # a "clear" report never overrides a forecast or official warning
    elif kind == "blocked":
        level = "red" if w >= 0.5 and report.get("confirmed") else "yellow"
    else:
        level = "yellow"
    age_min = int((now - datetime.fromisoformat(report["created_at"])).total_seconds() // 60)
    note = report.get("note", "").strip()
    return {"type": "report", "level": level,
            "message": f"Traveller report {age_min} min ago near {report['place']}: {kind}"
                       + (f" ({note[:120]})" if note else "")
                       + (". Only one person has said so yet" if kind == "blocked" and not report.get("confirmed")
                          else "") + ".",
            "data": {"kind": kind, "place": report["place"], "age_min": age_min, "note": note[:120]}}

"""Official advisories (police / PWD / district notices) and traveller reports.

Advisories are free text like "Manali-Leh road closed beyond Solang Nala, only 4x4 allowed
till Atal Tunnel". We turn them into km ranges on the route:
  - with Amazon Bedrock when BEDROCK_MODEL_ID is set,
  - otherwise with a simple keyword parser (works offline).
Official advisories always override the forecast. Traveller reports fade with age.
"""
import json
import os
import re
from datetime import datetime

from .route import place_km

STATUSES = ["closed", "4x4_only", "caution"]
REPORT_HALF_LIFE_H = 3.0     # a report loses half its weight every 3 hours
REPORT_MIN_WEIGHT = 0.25     # ignored after ~6 hours
REPORT_RADIUS_KM = 3.0

ALIASES = {
    "atal tunnel": ["Atal Tunnel South Portal", "Atal Tunnel North Portal"],
    "rohtang tunnel": ["Atal Tunnel South Portal", "Atal Tunnel North Portal"],
    "solang": ["Solang Nala"],
}


def _mentioned_places(route, text):
    t = text.lower()
    found = []
    for alias, names in ALIASES.items():
        if alias in t:
            found += names
    for w in route["waypoints"]:
        if w["name"].lower() in t:
            found.append(w["name"])
    # keep route order, no duplicates
    order = [w["name"] for w in route["waypoints"]]
    return sorted(set(found), key=order.index)


HIGHWAY_NAME = re.compile(r"\b[a-z]+\s*[-–]\s*[a-z]+\s+(?:highway|road|national highway)\b")
LOCATION_WORDS = re.compile(r"\b(beyond|between|from|near|at|after|till|until|ahead of|on)\b")


def parse_with_keywords(route, text):
    t = text.lower()
    # "Manali-Leh highway" names the road, not the closed stretch.
    t_places = HIGHWAY_NAME.sub(" ", t)
    m = LOCATION_WORDS.search(t_places)
    places = _mentioned_places(route, t_places[m.start():]) if m else []
    if not places:
        places = _mentioned_places(route, t_places)
    if re.search(r"\b(closed|blocked|shut|band)\b", t):
        status = "closed"
    elif re.search(r"4\s*[x×]\s*4|four[- ]wheel|4wd", t):
        status = "4x4_only"
    else:
        status = "caution"
    beyond = bool(re.search(r"\b(beyond|after|ahead of)\b", t))
    return {"status": status, "places": places, "beyond": beyond, "parser": "keywords"}


BEDROCK_PROMPT = """You read Indian road advisories for the route: {places}.
Return ONLY a JSON object, no other text:
{{"status": "closed" | "4x4_only" | "caution",
  "places": [names copied exactly from the route list that the advisory covers, in route order],
  "beyond": true if the advisory applies from the first place to the end of the route, else false,
  "reason": "short reason in plain English"}}
Advisory: {text}"""


def parse_with_bedrock(route, text, model_id):
    import boto3  # available in AWS Lambda
    names = [w["name"] for w in route["waypoints"]]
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


def parse_advisory(route, text, valid_until=None):
    model_id = os.environ.get("BEDROCK_MODEL_ID")
    parsed = None
    if model_id:
        try:
            parsed = parse_with_bedrock(route, text, model_id)
        except Exception as e:  # fall back rather than fail the request
            parsed = None
            fallback_reason = str(e)[:120]
    if parsed is None:
        parsed = parse_with_keywords(route, text)
        if model_id:
            parsed["note"] = f"Bedrock unavailable, used keyword parser ({fallback_reason})"
    kms = sorted(k for p in parsed["places"] for k in place_km(route, p))
    end_km = route["waypoints"][-1]["km"]
    if not kms:
        from_km, to_km = None, None
    elif parsed.get("beyond"):
        from_km, to_km = kms[0], end_km
    elif kms[0] == kms[-1]:
        from_km, to_km = max(0, kms[0] - 2), min(end_km, kms[0] + 2)
    else:
        from_km, to_km = kms[0], kms[-1]
    return {**parsed, "text": text, "from_km": from_km, "to_km": to_km, "valid_until": valid_until}


def advisory_applies(adv, stretch, eta):
    if adv.get("from_km") is None:
        return False
    if adv.get("valid_until") and eta > datetime.fromisoformat(adv["valid_until"]):
        return False
    return stretch.km_end > adv["from_km"] and stretch.km_start < adv["to_km"]


def advisory_hazard(adv, vehicle):
    status = adv["status"]
    if status == "closed":
        level, msg = "closed", "Road CLOSED (official advisory)"
    elif status == "4x4_only":
        level = "green" if vehicle == "4x4" else "red"
        msg = "Only 4×4 vehicles allowed (official advisory)"
    else:
        level, msg = "yellow", "Official caution advisory"
    detail = adv.get("reason") or adv.get("text", "")
    return {"type": "official", "level": level, "message": f"{msg}: {detail}"[:300]}


def report_weight(report, now):
    age_h = max(0.0, (now - datetime.fromisoformat(report["created_at"])).total_seconds() / 3600)
    return 0.5 ** (age_h / REPORT_HALF_LIFE_H)


def report_hazard(route, report, stretch, now):
    kms = place_km(route, report["place"])
    if not kms or min(abs(stretch.km_mid - k) for k in kms) > REPORT_RADIUS_KM:
        return None
    w = report_weight(report, now)
    if w < REPORT_MIN_WEIGHT:
        return None
    kind = report.get("kind", "other")
    if kind == "clear":
        level = "green"   # a "clear" report never overrides a forecast or official warning
    elif kind == "blocked":
        level = "red" if w >= 0.5 else "yellow"
    else:
        level = "yellow"
    age_min = int((now - datetime.fromisoformat(report["created_at"])).total_seconds() // 60)
    note = report.get("note", "").strip()
    return {"type": "report", "level": level,
            "message": f"Traveller report {age_min} min ago near {report['place']}: {kind}"
                       + (f" ({note[:120]})" if note else "") + "."}

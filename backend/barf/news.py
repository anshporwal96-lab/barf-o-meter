"""Automatic road-status updates, read from news headlines.

There is no official road-closure API in India, but police and district closures are reported by
the news within hours. For every road on a trip we search Google News (RSS, no key needed) for the
last two days, read each headline with the same parser as pasted notices, and keep the ones that
say something about a place on the road: closed, 4×4 only, reopened, or a caution.

Rules:
  - a headline counts for ACTIVE_HOURS after it was published, then it is shown as old and ignored,
  - where two headlines cover the same stretch, the newest wins ("reopened" cancels "closed"),
  - every item links to the article, so travellers can check it themselves.
Feeds are cached for CACHE_MINUTES so a page reload doesn't hammer the news service.
"""
import email.utils
import hashlib
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from .advisories import classify, locate, names_somewhere_else, not_about_road, ranges_on_trip
from .route import all_corridors, load_corridor

FEED_URL = "https://news.google.com/rss/search"
CACHE_MINUTES = 30
ACTIVE_HOURS = 24
IST = timezone(timedelta(hours=5, minutes=30))
STORY_SPLIT = re.compile(r"\s*[;|]\s*")                     # separate stories in one headline
CLAUSE_SPLIT = re.compile(r"\s*(?:[:,]|\s-\s|\s–\s)\s*")    # parts of one story
# Travel guides ("Planning a trip to Sissu? Best places for snowfall") talk about snow but report nothing.
TRAVEL_GUIDE_RE = re.compile(r"\b(plan(?:ning)? (?:a|your) (?:trip|visit|holiday|vacation)|places to (?:visit|see|stay)"
                             r"|best (?:places|time|spots|destinations|hill stations)|things to do|how to reach"
                             r"|travel (?:tips|guide)|itinerar(?:y|ies)|weekend getaways?|must[- ]visit|bucket list"
                             r"|hidden gems|honeymoon|tourist (?:spots|places|destinations|attractions))\b")

_cache = {}          # corridor id -> {"at": epoch seconds, "headlines": [...], "error": str|None}
_lock = threading.Lock()


def _fetch_headlines(query):
    params = urllib.parse.urlencode({"q": f"{query} when:2d", "hl": "en-IN", "gl": "IN", "ceid": "IN:en"})
    req = urllib.request.Request(f"{FEED_URL}?{params}",
                                 headers={"User-Agent": "Mozilla/5.0 (compatible; barf-o-meter/0.1)"})
    with urllib.request.urlopen(req, timeout=8) as r:
        root = ET.fromstring(r.read())
    out = []
    for it in root.findall("./channel/item"):
        title = (it.findtext("title") or "").strip()
        publisher = (it.findtext("source") or "").strip()
        if publisher and title.endswith(f" - {publisher}"):
            title = title[: -len(publisher) - 3].strip()
        try:
            published = email.utils.parsedate_to_datetime(it.findtext("pubDate"))
            published = published.astimezone(IST).replace(tzinfo=None, second=0, microsecond=0)
        except (TypeError, ValueError):
            continue
        link = (it.findtext("link") or "").strip()
        out.append({"title": title, "publisher": publisher, "link": link, "published": published.isoformat()})
    return out


def _corridor_headlines(cid, force=False):
    c = load_corridor(cid)
    with _lock:
        hit = _cache.get(cid)
        if hit and not force and time.time() - hit["at"] < CACHE_MINUTES * 60:
            return hit
    try:
        entry = {"at": time.time(), "headlines": _fetch_headlines(c["news_query"]) if c["news_query"] else [],
                 "error": None}
    except (urllib.error.URLError, ET.ParseError, TimeoutError, OSError) as e:
        busy = getattr(e, "code", None) == 429
        reason = "the news service is busy" if busy else f"couldn't reach the news service ({getattr(e, 'reason', e)})"
        entry = {"at": time.time(), "headlines": hit["headlines"] if hit else [],
                 "error": f"Road news not updated: {reason}. "
                          + ("Showing the last headlines we had." if hit else "Try Refresh in a few minutes.")}
    with _lock:
        _cache[cid] = entry
    return entry


def read_headline(title, corridors):
    """Find a road status and a place on our roads in the same part of the headline.

    "Landslide blocks Lahaul-Pangi link; Keylong freezes" is two stories: neither says our road is blocked.
    "Keylong shivers, 150 roads closed in Himachal" names Keylong and closures in different clauses:
    only a clear closed / open / 4×4 status may span clauses ("Atal Tunnel: road closed after snowfall").
    Clauses about a gondola, a train or a village are skipped, and so is a status about another road.
    Travel guides and listicles are skipped whole.
    """
    if TRAVEL_GUIDE_RE.search(title.lower()):
        return None
    for story in STORY_SPLIT.split(title):
        clauses = [c for c in CLAUSE_SPLIT.split(story) if c and not not_about_road(c)]
        for clause in clauses:
            found = locate(clause, corridors=corridors, news=True)
            if found["status"] and found["spans"]:
                return found
        # The status may sit in a clause with no place ("Atal Tunnel: road closed"), but not in one that
        # names somewhere else ("Rohtang Pass closed, Solang Nala busy", "Kishtwar-Sinthan road shut").
        said = [c for c in clauses if classify(c, news=True) in ("closed", "open", "4x4_only")]
        if not said or any(names_somewhere_else(c, all_corridors()) for c in said):
            continue
        found = locate(", ".join(clauses), corridors=corridors, news=True)
        if found["status"] in ("closed", "open", "4x4_only") and found["spans"]:
            return found
    return None


def for_trip(trip, now, force=False):
    """News items that touch this trip, newest first, each with where it applies on the trip."""
    corridors = [load_corridor(cid) for cid in dict.fromkeys(trip["corridors"])]
    seen, items, errors, fetched = set(), [], [], []
    # long trips cross several roads: fetch their feeds at the same time, not one after another
    with ThreadPoolExecutor(max_workers=6) as pool:
        entries = dict(zip([c["id"] for c in corridors],
                           pool.map(lambda c: _corridor_headlines(c["id"], force), corridors)))
    for c in corridors:
        entry = entries[c["id"]]
        fetched.append(entry["at"])
        if entry["error"]:
            errors.append(entry["error"])
        for h in entry["headlines"]:
            key = h["link"] or h["title"]
            if key in seen:
                continue
            seen.add(key)
            found = read_headline(h["title"], corridors)
            if not found:
                continue
            item = {**h, **found, "id": hashlib.sha1(key.encode()).hexdigest()[:12], "source": "news",
                    "text": h["title"]}
            item["ranges"] = ranges_on_trip(item, trip)
            if not item["ranges"]:
                continue
            age_h = (now - datetime.fromisoformat(h["published"])).total_seconds() / 3600
            item["age_h"] = round(max(0.0, age_h), 1)
            item["active"] = age_h <= ACTIVE_HOURS
            items.append(item)
    items.sort(key=lambda x: x["published"], reverse=True)
    return {"items": items, "errors": sorted(set(errors)),
            # India time, whatever the server's clock is set to (AWS runs on UTC)
            "fetched_at": (datetime.fromtimestamp(min(fetched), IST).strftime("%Y-%m-%dT%H:%M") if fetched else None),
            "active_hours": ACTIVE_HOURS}

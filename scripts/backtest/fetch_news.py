"""Past road headlines for every road, in 10-day windows over each winter (Google News RSS).

Writes .data/backtest/news.json: {"<road>|<window start>": [{"t": title, "when", "pub"}]}. Headlines are read
later, in score.py, with whatever the app's headline reader is at that time.
"""
import email.utils
import json
import os
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import timedelta

from common import TRIPS, WINTERS, path
from barf.news import IST
from barf.route import load_corridor


def fetch(query):
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": query, "hl": "en-IN", "gl": "IN", "ceid": "IN:en"})
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; barf-o-meter-backtest/0.1)"})
    root = ET.fromstring(urllib.request.urlopen(req, timeout=30).read())
    items = []
    for it in root.findall("./channel/item"):
        title, pub = (it.findtext("title") or "").strip(), (it.findtext("source") or "").strip()
        if pub and title.endswith(f" - {pub}"):
            title = title[: -len(pub) - 3].strip()
        try:
            when = email.utils.parsedate_to_datetime(it.findtext("pubDate")).astimezone(IST).strftime("%Y-%m-%dT%H:%M")
        except (TypeError, ValueError):
            continue
        items.append({"t": title, "when": when, "pub": pub})
    return items


def main():
    out = path("news.json")
    store = json.load(open(out, encoding="utf-8")) if os.path.exists(out) else {}
    for _, _, cid in TRIPS:
        query = load_corridor(cid)["news_query"]
        for _, start, end in WINTERS:
            cur = start
            while cur <= end:
                stop = min(cur + timedelta(days=9), end)
                key = f"{cid}|{cur}"
                if key not in store:
                    q = f"{query} after:{cur - timedelta(days=1)} before:{stop + timedelta(days=1)}"
                    for attempt in range(4):
                        try:
                            store[key] = fetch(q)
                            json.dump(store, open(out, "w", encoding="utf-8"), ensure_ascii=False)
                            break
                        except (OSError, ET.ParseError) as e:     # 429 when asked too fast
                            print("retry", key, e, flush=True)
                            time.sleep(30 * (attempt + 1))
                    time.sleep(4)
                cur = stop + timedelta(days=1)
        print(cid, sum(len(v) for k, v in store.items() if k.startswith(cid + "|")), "headlines", flush=True)


if __name__ == "__main__":
    main()

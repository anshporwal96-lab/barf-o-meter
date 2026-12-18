"""Daily station readings (min, max, precipitation, weather pictures) from OGIMET's SYNOP summaries.

These are the same IMD readings the news quotes. Writes .data/backtest/stations.json:
  {town: {"YYYY-MM-DD": {"min", "max", "prec", "pics"}}}; a picture named like "sw_nieve" means snow was reported.
"""
import json
import os
import re
import time
import urllib.request
from datetime import timedelta

from common import TOWNS, WINTERS, days, path

URL = "https://www.ogimet.com/cgi-bin/gsynres?lang=en&ind={ind}&ndays={n}&ano={y}&mes={m}&day={d}&hora=06&min=00"


def num(s):
    s = s.strip()
    if s == "Tr":
        return 0.05      # a trace
    try:
        return float(s)
    except ValueError:
        return None


def fetch_rows(ind, last, n):
    """Up to 30 days ending at `last`."""
    url = URL.format(ind=ind, n=n, y=last.year, m=last.month, d=last.day)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (barf-o-meter backtest)"})
    raw = urllib.request.urlopen(req, timeout=60).read().decode("latin-1")
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw))
    i = text.find("Daily summary")
    if i < 0:
        return None
    hdr = text[i:i + 400]
    cols = (["Max", "Min", "Avg", "Td", "Hr", "AppT", "Dir", "Int"] + (["Pres"] if "Pres." in hdr else [])
            + (["Prec"] if "Prec." in hdr else []) + ["TotCl", "LowCl", "Vis"])
    out = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", raw, re.S | re.I):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)
        first = re.sub(r"<[^>]+>", "", cells[0]).strip() if cells else ""
        if not re.fullmatch(r"\d\d/\d\d", first):
            continue
        rec = dict(zip(cols, [re.sub(r"<[^>]+>", "", c).strip() for c in cells[1:1 + len(cols)]]))
        mm, dd = int(first[:2]), int(first[3:])
        yr = last.year if mm <= last.month else last.year - 1
        out[f"{yr}-{mm:02d}-{dd:02d}"] = {
            "max": num(rec.get("Max", "")), "min": num(rec.get("Min", "")),
            "prec": num(rec["Prec"]) if "Prec" in rec else None,
            "pics": re.findall(r"src=\"[^\"]*/([^/\"]+)\.(?:gif|png)\"", row, re.I)}
    return out


def main():
    out = path("stations.json")
    data = json.load(open(out)) if os.path.exists(out) else {}
    for name, (ind, *_rest) in TOWNS.items():
        data.setdefault(name, {})
        for _, start, end in WINTERS:
            missing = [d for d in days(start, end) if (data[name].get(str(d)) or {}).get("min") is None]
            tries = 0
            while missing and tries < 12:
                last, tries = missing[-1], tries + 1
                n = min(30, (last - start).days + 1)
                try:
                    rows = fetch_rows(ind, last, n)
                except OSError as e:
                    rows = None
                    print(name, last, "error:", e, flush=True)
                if rows:
                    for k, v in rows.items():
                        if v["min"] is not None or k not in data[name]:
                            data[name][k] = v
                missing = [d for d in missing if d < last - timedelta(days=n - 1)
                           or (rows is None and d >= last - timedelta(days=n - 1))]
                time.sleep(6)     # OGIMET asks for gentle use
            got = sum(1 for d in days(start, end) if (data[name].get(str(d)) or {}).get("min") is not None)
            print(f"{name:9} {start}..{end}: {got} days", flush=True)
        json.dump(data, open(out, "w"))


if __name__ == "__main__":
    main()

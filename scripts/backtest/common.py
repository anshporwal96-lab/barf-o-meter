"""Shared settings for the three-winter backtest.

Run the scripts in this order (each can be re-run; downloads that already exist are kept):

    python scripts/backtest/fetch_stations.py     station readings, IMD stations via OGIMET          (~10 min)
    python scripts/backtest/fetch_forecasts.py    archived Open-Meteo forecasts, towns and roads     (~40 min)
    python scripts/backtest/fetch_news.py         road headlines per road, from Google News          (~20 min)
    python scripts/backtest/calibrate.py          learn per-town temperature corrections -> backend/barf/calibration.json
    python scripts/backtest/score.py              how well the app did: temperatures, snow days, roads

Everything downloaded goes to .data/backtest/ (git ignores it).
"""
import os
import sys
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BACKEND = os.path.join(ROOT, "backend")
OUT = os.path.join(ROOT, ".data", "backtest")
CHUNKS = os.path.join(OUT, "chunks")
sys.path.insert(0, BACKEND)
os.makedirs(CHUNKS, exist_ok=True)

# Winters with all three models archived (ECMWF IFS 0.25 starts in 2024). The last one is "so far".
WINTERS = [("2024-25", date(2024, 12, 1), date(2025, 2, 28)),
           ("2025-26", date(2025, 12, 1), date(2026, 2, 28)),
           ("2026-27", date(2026, 12, 1), date(2026, 12, 18))]
TRAIN = [0, 1]     # corrections are learned on these winters and tested on the rest

# Weather stations: (WMO id, lat, lon, elevation m). Keylong has no public record.
TOWNS = {"Srinagar": (42027, 34.083, 74.833, 1587), "Gulmarg": (42026, 34.05, 74.40, 2655),
         "Qazigund": (42044, 33.59, 75.08, 1690), "Banihal": (42045, 33.50, 75.167, 1630),
         "Jammu": (42056, 32.667, 74.833, 367), "Bhuntar": (42081, 31.833, 77.167, 1084),
         "Manali": (42065, 32.267, 77.167, 2039), "Shimla": (42083, 31.10, 77.167, 2202)}
TRIPS = [("Jammu", "Srinagar", "jammu-srinagar"), ("Manali", "Keylong", "manali-keylong"),
         ("Srinagar", "Gulmarg", "srinagar-gulmarg"), ("Shimla", "Narkanda", "shimla-narkanda"),
         ("Srinagar", "Sonamarg", "srinagar-sonamarg"), ("Bhuntar", "Manali", "bhuntar-manali")]


def days(start, end):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def path(name):
    return os.path.join(OUT, name)

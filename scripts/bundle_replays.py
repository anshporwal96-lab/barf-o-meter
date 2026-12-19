"""Save the real weather behind the page's "Replay a real storm" buttons into backend/barf/replays.json.gz.

Past weather never changes, so the buttons then answer at once, with no call to the weather service.
Run again after adding a storm button or changing a road:  python scripts/bundle_replays.py
"""
import gzip
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.pop("TABLE_NAME", None)

from barf import api, weather  # noqa: E402

# Keep in step with the storm-chip buttons in frontend/index.html.
STORMS = [("Manali", "Keylong", "2026-12-05", "09:00"), ("Jammu", "Srinagar", "2026-01-23", "08:00")]

for frm, to, day, at in STORMS:
    body = {"from": frm, "to": to, "departure": f"{day}T{at}", "data": "replay", "replay_date": day,
            "vehicle": "hatchback", "kinds": ["roads", "places"]}
    r = api.assess(body)
    alts = api.find_alternatives({**body, "main_status": r["status"]})
    errors = [o for o in alts["roads"] + alts["places"] if o.get("error")]
    print(f"{frm} -> {to} {day}: {r['status']}, {alts['checked']} options checked, {len(errors)} failed")
    if errors:
        sys.exit(f"Some options failed (weather service busy?): {errors[0]['error']}. Wait a minute and run again.")

out = os.path.join(os.path.dirname(__file__), "..", "backend", "barf", "replays.json.gz")
with gzip.open(out, "wt", encoding="utf-8", compresslevel=9) as f:
    json.dump(weather._replay_mem, f, separators=(",", ":"))
print(f"Saved {len(weather._replay_mem)} points to {os.path.relpath(out)} ({os.path.getsize(out) // 1024} KB)")

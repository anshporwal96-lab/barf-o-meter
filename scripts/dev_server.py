"""Run Barf-o-Meter on your laptop, no AWS needed.

    python scripts/dev_server.py
    open http://localhost:8000

Serves the frontend and the same API code that runs on AWS Lambda (under /api), and checks
watched trips in the background. Trips are only watched while this is running.
"""
import json
import os
import sys
import threading
import time
import traceback
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))


def load_env_file(path):
    """KEY=value lines from .env (kept out of git), e.g. TELEGRAM_BOT_TOKEN. Real environment variables win."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            key, sep, value = line.strip().partition("=")
            if sep and key and not key.startswith("#"):
                os.environ.setdefault(key.strip(), value.strip().strip("'\""))


load_env_file(os.path.join(ROOT, ".env"))

from barf.api import dispatch, now_ist, parse_query  # noqa: E402
from barf import telegram  # noqa: E402
from barf.watch import run_due  # noqa: E402

TICK_SECONDS = 20    # how often to look for trips that are due; each trip is due every 30 minutes

FRONTEND = os.path.join(ROOT, "frontend")


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=FRONTEND, **kwargs)

    def _api(self, method):
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length).decode("utf-8") if length else ""
        try:
            body = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            status, payload = 400, {"error": "Body must be JSON"}
        else:
            path, _, qs = self.path.partition("?")
            status, payload = dispatch(method, path, body, parse_query(qs), self.headers.get("x-watcher"),
                                       self.headers.get("x-admin-key"))
        data = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self._api("GET")
        return super().do_GET()

    def do_POST(self):
        return self._api("POST")

    def do_DELETE(self):
        return self._api("DELETE")


def watch_trips():
    """What EventBridge does on AWS: run the due checks, for as long as the server is up."""
    while True:
        try:
            telegram.sync(now_ist(), force=True)     # answer /start, /status and /stop sent to the bot
            done = run_due(now_ist())
            if done["checked"] or done["telegram"]:
                print(f"Checked {done['checked']} watched trip(s), {done['alerts']} new alert(s), "
                      f"{done['telegram']} sent to Telegram")
        except Exception:
            traceback.print_exc()     # never let one bad tick stop the watching
        time.sleep(TICK_SECONDS)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    threading.Thread(target=watch_trips, daemon=True).start()
    print(f"Barf-o-Meter running at http://localhost:{port}. Watching saved trips while this stays open.")
    print("Telegram: " + ("on" if telegram.enabled() else "off (set TELEGRAM_BOT_TOKEN in .env to turn it on)"))
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()

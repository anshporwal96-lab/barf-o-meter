"""Run Barf-o-Meter on your laptop, no AWS needed.

    python scripts/dev_server.py
    open http://localhost:8000

Serves the frontend and the same API code that runs on AWS Lambda (under /api).
"""
import json
import os
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from barf.api import dispatch, parse_query  # noqa: E402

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
            status, payload = dispatch(method, path, body, parse_query(qs))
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


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    print(f"Barf-o-Meter running at http://localhost:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()

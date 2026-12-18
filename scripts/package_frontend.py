"""Zip the web page for Amplify Hosting, pointed at your deployed API.

    python scripts/package_frontend.py https://abc123.execute-api.ap-south-1.amazonaws.com

Writes dist/barf-o-meter-web.zip. In the Amplify console choose "Deploy without Git" and drop the zip in.
frontend/config.js itself is left alone, so the page still works locally with scripts/dev_server.py.
"""
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONTEND = os.path.join(ROOT, "frontend")
OUT = os.path.join(ROOT, "dist", "barf-o-meter-web.zip")


def main():
    if len(sys.argv) != 2 or not sys.argv[1].startswith("https://"):
        sys.exit("usage: python scripts/package_frontend.py <ApiUrl from sam deploy, starting with https://>")
    api = sys.argv[1].rstrip("/")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for folder, _, files in os.walk(FRONTEND):
            for name in files:
                path = os.path.join(folder, name)
                arc = os.path.relpath(path, FRONTEND).replace(os.sep, "/")
                if arc == "config.js":
                    z.writestr(arc, f'// Written by scripts/package_frontend.py\nwindow.BARF_API = "{api}";\n')
                else:
                    z.write(path, arc)
    print(f"Wrote {os.path.relpath(OUT, ROOT)} (API: {api})")


if __name__ == "__main__":
    main()

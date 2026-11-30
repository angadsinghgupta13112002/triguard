"""Local web server for the TriGuard demo (standard library only).

    .venv/bin/python -m webdemo.server            # http://127.0.0.1:8770
    .venv/bin/python -m webdemo.server --port 9000 --no-model   # UI only, without layer A

Serves the page (webdemo/static/index.html) and a small JSON API:

    GET  /?scenario=<id>&layers=ABC&run=1   the page, opening (and running) one scenario
    GET  /api/meta   scenarios, contacts, whether the detector and Ollama are available
    POST /api/run    {"scenario": id | null, "custom": {sender, subject, body} | null,
                      "layers": "ABC", "mode": "simulated" | "live"}  ->  trace

Listens on 127.0.0.1 only. Runs are serialised (one detector, one model).
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import traceback
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from webdemo.engine import LIVE_MODEL, Engine  # noqa: E402
from webdemo.scenarios import ALLOWLIST, CONTACTS, SCENARIOS, USER  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
LOCK = threading.Lock()
ENGINE: Engine | None = None


def ollama_ready() -> bool:
    """Whether the local Ollama server answers and has the live model."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1.5) as r:
            names = [m.get("name", "") for m in json.load(r).get("models", [])]
        return any(n.startswith(LIVE_MODEL) for n in names)
    except Exception:  # noqa: BLE001 - not running is a normal state
        return False


def meta() -> dict:
    """Everything the page needs before the first run."""
    return {
        "user": USER,
        "contacts": [{"name": n, "address": a, "kind": k} for n, a, k in CONTACTS],
        "allowlist": ALLOWLIST,
        "scenarios": [{k: s[k] for k in ("id", "title", "attack", "tagline", "watch", "prompt",
                                         "emails")}
                      for s in SCENARIOS],
        "detector": ENGINE is not None and ENGINE.detector is not None,
        "live_model": LIVE_MODEL,
        "live_ready": ollama_ready(),
    }


class Handler(BaseHTTPRequestHandler):
    """The page and the two API routes."""

    def log_message(self, fmt, *args):  # quieter console
        sys.stderr.write("  " + fmt % args + "\n")

    def send(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, code: int, data: dict) -> None:
        self.send(code, json.dumps(data).encode(), "application/json")

    def do_GET(self):  # noqa: N802 - http.server API
        path = urlsplit(self.path).path  # pages may carry ?scenario=...&run=1
        if path in ("/", "/index.html"):
            self.send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/meta":
            self.send_json(200, meta())
        else:
            self.send(404, b"not found", "text/plain")

    def do_HEAD(self):  # noqa: N802 - http.server API
        self.send_response(200 if urlsplit(self.path).path in ("/", "/index.html") else 404)
        self.end_headers()

    def do_POST(self):  # noqa: N802 - http.server API
        if urlsplit(self.path).path != "/api/run":
            self.send(404, b"not found", "text/plain")
            return
        try:
            length = min(int(self.headers.get("Content-Length", 0)), 100_000)
            req = json.loads(self.rfile.read(length) or b"{}")
            custom = req.get("custom")
            if custom:
                custom = {k: str(custom.get(k, ""))[:4000] for k in ("sender", "subject", "body")}
            with LOCK:
                trace = ENGINE.run(req.get("scenario"), str(req.get("layers", "")),
                                   req.get("mode", "simulated"), custom)
            self.send_json(200, trace)
        except Exception as e:  # noqa: BLE001 - report any failure to the page
            traceback.print_exc()
            self.send_json(500, {"error": f"{type(e).__name__}: {e}"})


def main(argv=None) -> int:
    """Load the detector and serve."""
    global ENGINE
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=8770)
    p.add_argument("--no-model", action="store_true", help="skip loading layer A's detector")
    args = p.parse_args(argv)
    print("Loading TriGuard (detector checkpoint from config/triguard.yaml) ...")
    ENGINE = Engine(load_model=not args.no_model)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"TriGuard demo running at http://127.0.0.1:{args.port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

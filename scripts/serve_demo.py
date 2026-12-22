"""Serve the demo and on-demand seeded matches on the local machine."""

import argparse
import json
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from ci_assets import DEMO_FILES

DEMO = Path(__file__).resolve().parents[1] / "docs" / "demo"


def simulate(seed, scenario):
    from ci_demo import simulate as run

    return run(seed, scenario)


class DemoHandler(BaseHTTPRequestHandler):
    def json_response(self, status, value):
        self.respond(status, json.dumps(value).encode(), "application/json; charset=utf-8")

    def respond(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/api/capabilities":
            self.json_response(200, {"simulate": True})
            return
        if url.path == "/api/match":
            query = parse_qs(url.query, keep_blank_values=True)
            try:
                if set(query) != {"seed", "scenario"} or any(
                    len(values) != 1 for values in query.values()
                ):
                    raise ValueError("Expected one seed and one scenario")
                seed_text = query["seed"][0]
                if not seed_text.isascii() or not seed_text.isdecimal():
                    raise ValueError("Seed must be an integer")
                seed = int(seed_text)
                scenario = query["scenario"][0]
                if not 0 <= seed <= 2147483647 or scenario not in {"loop", "fork"}:
                    raise ValueError("Seed or scenario out of range")
            except ValueError as error:
                self.json_response(400, {"error": str(error)})
                return
            try:
                result = simulate(seed, scenario)
            except Exception:
                self.log_error("Match simulation failed")
                self.json_response(500, {"error": "Match simulation failed"})
                return
            self.json_response(200, result)
            return
        name = "index.html" if url.path == "/" else url.path.removeprefix("/")
        if name not in DEMO_FILES:
            self.send_error(404)
            return
        path = DEMO / name
        try:
            data = path.read_bytes()
        except OSError:
            self.send_error(404)
            return
        self.respond(200, data, mimetypes.guess_type(name)[0] or "application/octet-stream")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    os.chdir(Path(__file__).resolve().parents[1])
    with HTTPServer(("127.0.0.1", args.port), DemoHandler) as server:
        print(f"Demo ready at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

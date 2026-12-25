"""A small local web server on the standard library: three JSON endpoints plus the built website.

It listens on this computer only and makes no network calls. It is for local use and demos, not for hosting.
"""

import json
import logging
from collections.abc import Callable
from functools import lru_cache
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from app.paths import REPO_ROOT
from app.simulator.engine import new_seed
from app.web.bundle import DEMO, BundleError, build_bundle, list_squads, list_teams

SITE_DIR = REPO_ROOT / "frontend" / "dist"
_building = Lock()   # one match at a time: building is CPU work


@lru_cache(maxsize=8)
def match_json(home: str, away: str, seed: int, home_lineup: str | None, away_lineup: str | None) -> bytes:
    return to_json(build_bundle(home, away, seed, home_lineup, away_lineup))


def to_json(value: dict) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


class Handler(SimpleHTTPRequestHandler):
    # Windows may map .js to text/plain in the registry, which browsers refuse to run.
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(SITE_DIR), **kwargs)

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        if url.path == "/api/teams":
            self.reply(200, to_json({"teams": list_teams(), "demo": DEMO}))
        elif url.path == "/api/squads":
            self.answer(url.query, lambda query, *fixture: to_json(list_squads(*fixture)))
        elif url.path == "/api/match":
            self.answer(url.query, self.match)
        elif url.path.startswith("/api/"):
            self.problem(404, "No such address.")
        elif not (SITE_DIR / "index.html").is_file():
            self.problem(503, "The website is not built yet. Run: npm --prefix frontend run build")
        else:
            super().do_GET()

    @staticmethod
    def match(query: dict[str, list[str]], home: str, away: str, seed: int) -> bytes:
        lineups = [query.get(name, [None])[0] for name in ("home_lineup", "away_lineup")]
        with _building:
            return match_json(home, away, seed, *lineups)

    def answer(self, text: str, build: Callable[..., bytes]) -> None:
        """Both fixture addresses take home, away and seed, and fail in the same ways."""
        query = parse_qs(text)
        try:
            seed = int(query["seed"][0]) if "seed" in query else new_seed()
            home, away = query["home"][0], query["away"][0]
        except (KeyError, ValueError):
            return self.problem(400, "Give home, away and, optionally, a whole number as seed.")
        try:
            body = build(query, home, away, seed)
        except BundleError as error:
            return self.problem(400, str(error))
        except Exception:
            logging.exception("match %s v %s, seed %s failed", home, away, seed)
            return self.problem(500, "The match could not be built. See the server window for details.")
        self.reply(200, body)

    def problem(self, status: int, message: str) -> None:
        self.reply(status, json.dumps({"error": message}).encode())

    def reply(self, status: int, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def list_directory(self, path):   # never show folder listings
        self.send_error(404)

    def log_message(self, format: str, *args) -> None:
        pass


def make_server(port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)

#!/usr/bin/env python3
"""NUR ENTWICKLUNG: stellt ohne Anmeldung Tokens für beliebige Personen aus. Kein Teil des API-Pakets.

Bindet fest an 127.0.0.1. Die API akzeptiert diese Tokens nur, weil dev.py ihr den eigens erzeugten
öffentlichen Schlüssel gibt. POST .../token mit {"subject": "anna"} -> {"accessToken", "expiresIn"}
"""

from __future__ import annotations

import argparse
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import jwt

LIFETIME_S = 3600


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--issuer", required=True)
    parser.add_argument("--web-origin", required=True)
    options = parser.parse_args()
    key = options.key.read_bytes()
    hosts = {f"127.0.0.1:{options.port}", f"localhost:{options.port}"}

    class Handler(BaseHTTPRequestHandler):
        def answer(self, status: int, body: dict[str, object] | None = None) -> None:
            data = json.dumps(body).encode() if body is not None else b""
            self.send_response(status)
            self.send_header("Access-Control-Allow-Origin", options.web_origin)
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Vary", "Origin")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def allowed(self) -> bool:
            # Host gegen DNS-Rebinding, Origin gegen andere Webseiten im selben Browser
            return (self.headers.get("Host") in hosts and self.path == "/nur-entwicklung/token"
                    and self.headers.get("Origin", options.web_origin) == options.web_origin)

        def do_OPTIONS(self) -> None:
            self.answer(204 if self.allowed() else 403)

        def do_POST(self) -> None:
            if not self.allowed():
                return self.answer(403)
            try:
                subject = json.loads(self.rfile.read(min(int(self.headers["Content-Length"]), 1000)))["subject"]
                if not (isinstance(subject, str) and 0 < len(subject) <= 100 and subject.isprintable()):
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                return self.answer(422)
            now = int(time.time())
            token = jwt.encode({"iss": options.issuer, "aud": "immo-api", "sub": subject, "iat": now,
                                "exp": now + LIFETIME_S}, key, algorithm="RS256")
            self.answer(200, {"accessToken": token, "expiresIn": LIFETIME_S})

        def log_message(self, *_: object) -> None:
            pass

    ThreadingHTTPServer(("127.0.0.1", options.port), Handler).serve_forever()


if __name__ == "__main__":
    main()

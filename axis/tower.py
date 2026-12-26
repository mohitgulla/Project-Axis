"""Serve Axis Tower on this Mac: the built web app and a read-only API.

    uv run python -m axis.tower

It answers GET only and listens on 127.0.0.1 only. For now every tab gets made-up data from
`axis.tower_sample`; nothing here opens the vault.
"""

import argparse
import json
import mimetypes
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from axis.tower_sample import TABS

HOST = "127.0.0.1"
PORT = 4190
DIST = Path(__file__).resolve().parents[1] / "web" / "dist"

# Names a browser on this Mac may use. Any other Host header is refused, so a website cannot
# point its own name at this server and read the answers.
HOST_NAMES = {"127.0.0.1", "localhost"}

HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none'"
    ),
    "Cross-Origin-Resource-Policy": "same-origin",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}
TYPES = {".js": "text/javascript", ".webmanifest": "application/manifest+json"}


class Handler(BaseHTTPRequestHandler):
    server_version = "axis-tower"
    sys_version = ""
    dist = DIST

    def do_GET(self) -> None:
        if self.headers.get("Host", "").rsplit(":", 1)[0] not in HOST_NAMES:
            return self.send_problem(HTTPStatus.FORBIDDEN, "unknown host name")
        path = unquote(urlsplit(self.path).path)
        if path == "/api" or path.startswith("/api/"):
            return self.send_api(path.removeprefix("/api").strip("/"))
        return self.send_page(path)

    def refuse(self) -> None:
        self.close_connection = True
        self.send_problem(HTTPStatus.METHOD_NOT_ALLOWED, "read only", {"Allow": "GET"})

    do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = refuse

    def send_api(self, name: str) -> None:
        if name == "health":
            return self.send_json(HTTPStatus.OK, {"ok": True})
        if name not in TABS:
            return self.send_problem(HTTPStatus.NOT_FOUND, "no such path")
        return self.send_json(HTTPStatus.OK, TABS[name]())

    def send_page(self, path: str) -> None:
        root = self.dist.resolve()
        file = root / "index.html"  # what a tab's own address gets, such as /taxes
        try:
            asked = (root / path.lstrip("/")).resolve()
            if asked.is_relative_to(root) and asked.is_file():
                file = asked
            elif Path(path).suffix:
                return self.send_problem(HTTPStatus.NOT_FOUND, "no such file")
        except (OSError, ValueError):
            return self.send_problem(HTTPStatus.NOT_FOUND, "no such file")
        kind = TYPES.get(file.suffix) or mimetypes.guess_type(file.name)[0]
        # Built files under assets/ carry a hash in their name, so they never change.
        hashed = file.parent == root / "assets"
        cache = "public, max-age=31536000, immutable" if hashed else "no-cache"
        self.send_body(
            HTTPStatus.OK, file.read_bytes(), kind or "application/octet-stream", {}, cache
        )

    def send_problem(
        self, status: HTTPStatus, detail: str, extra: dict[str, str] | None = None
    ) -> None:
        self.send_json(status, {"error": detail}, extra)

    def send_json(
        self, status: HTTPStatus, body: object, extra: dict[str, str] | None = None
    ) -> None:
        # Decimal amounts go out as strings, so no digit is lost on the way.
        data = json.dumps(body, default=str).encode()
        self.send_body(status, data, "application/json", extra or {}, "no-store")

    def send_body(
        self, status: HTTPStatus, data: bytes, kind: str, extra: dict[str, str], cache: str
    ) -> None:
        self.send_response(status)
        for name, value in {**HEADERS, **extra}.items():
            self.send_header(name, value)
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:
        """Keep no record of what was opened."""


def make_server(port: int = PORT, dist: Path = DIST) -> ThreadingHTTPServer:
    """Return a server bound to this Mac only. There is no option for another address."""
    return ThreadingHTTPServer((HOST, port), type("TowerHandler", (Handler,), {"dist": dist}))


def main() -> int:
    parser = argparse.ArgumentParser(prog="axis.tower", description="Serve Axis Tower.")
    parser.add_argument("--port", type=int, default=PORT)
    port = parser.parse_args().port
    if not (DIST / "index.html").is_file():
        print("The web app is not built. Run `make web`.", file=sys.stderr)
        return 1
    with make_server(port) as server:
        print(f"Axis Tower: http://{HOST}:{port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

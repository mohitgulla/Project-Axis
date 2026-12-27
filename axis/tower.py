"""Serve Axis Tower on this Mac: the built web app and a read-only API.

    uv run python -m axis.tower                # this Mac only, http://127.0.0.1:4004
    uv run python -m axis.tower --tailscale    # the owner's Tailscale devices only

It answers GET only. It listens on 127.0.0.1 or on this Mac's Tailscale address, never on the
local network or the internet. The Net Worth and Taxes tabs and the Projection screen read the
vault named by AXIS_DATA_DIR each time they are asked. The other tabs still get made-up data from
`axis.tower_sample`.
"""

import argparse
import ipaddress
import json
import mimetypes
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

from axis import tower_net_worth, tower_projection, tower_sample, tower_taxes
from axis.vault import VaultError, open_vault

HOST = "127.0.0.1"
PORT = 4004
DIST = Path(__file__).resolve().parents[1] / "web" / "dist"

TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")
# This Mac's Tailscale name. It has no dot, so no website can own it.
TAILSCALE_NAME = "mac-mini"
TAILSCALE_APP = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"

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


def net_worth() -> dict[str, object]:
    try:
        vault = open_vault()
    except VaultError as error:
        return tower_net_worth.unavailable(f"Cannot open the vault: {error}")
    return tower_net_worth.net_worth(vault)


def projection() -> dict[str, object]:
    try:
        vault = open_vault()
    except VaultError as error:
        return tower_projection.unavailable(f"Cannot open the vault: {error}")
    return tower_projection.projection(vault)


def taxes() -> dict[str, object]:
    try:
        vault = open_vault()
    except VaultError as error:
        return tower_taxes.unavailable(f"Cannot open the vault: {error}")
    return tower_taxes.taxes(vault, datetime.now(ZoneInfo("America/New_York")).date())


TABS: dict[str, Callable[[], dict[str, object]]] = {
    **tower_sample.TABS,
    "net-worth": net_worth,
    "projection": projection,
    "taxes": taxes,
}


class AddressError(RuntimeError):
    """There is no safe address to listen on."""


def on_tailscale(address: str) -> bool:
    try:
        return ipaddress.ip_address(address) in TAILSCALE_NET
    except ValueError:
        return False


def tailscale_address() -> str:
    """Return this Mac's Tailscale address, or raise. There is no fallback to a wider one."""
    cli = shutil.which("tailscale") or TAILSCALE_APP
    try:
        result = subprocess.run(
            [cli, "ip", "-4"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
            # Without this the Mac app tries to open its window when a service calls it.
            env={**os.environ, "TAILSCALE_BE_CLI": "1"},
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise AddressError("Tailscale did not answer") from error
    found = [a for a in result.stdout.split() if on_tailscale(a)]
    if result.returncode or not found:
        raise AddressError("this Mac has no Tailscale address; is Tailscale on?")
    return found[0]


class Handler(BaseHTTPRequestHandler):
    server_version = "axis-tower"
    sys_version = ""
    dist = DIST
    # Any other Host header is refused, so a website cannot point its own name at this server
    # and read the answers.
    host_names = frozenset({HOST, "localhost"})

    def do_GET(self) -> None:
        if self.headers.get("Host", "").rsplit(":", 1)[0] not in self.host_names:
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


class TailscaleServer(ThreadingHTTPServer):
    def verify_request(self, request: object, client_address: tuple[str, int]) -> bool:
        """Drop callers from outside Tailscale before reading their request.

        The address alone is not enough: macOS also accepts a packet for its Tailscale address
        that arrives over Wi-Fi or Ethernet.
        """
        return on_tailscale(client_address[0])


def make_server(port: int = PORT, dist: Path = DIST, host: str = HOST) -> ThreadingHTTPServer:
    """Return a server on 127.0.0.1 or a Tailscale address. Any other address is refused."""
    if host == HOST:
        return ThreadingHTTPServer((host, port), type("TowerHandler", (Handler,), {"dist": dist}))
    if not on_tailscale(host):
        raise AddressError("Axis Tower listens on 127.0.0.1 or a Tailscale address only")
    names = {"dist": dist, "host_names": frozenset({host, TAILSCALE_NAME})}
    return TailscaleServer((host, port), type("TowerHandler", (Handler,), names))


def main() -> int:
    parser = argparse.ArgumentParser(prog="axis.tower", description="Serve Axis Tower.")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument(
        "--tailscale", action="store_true", help="listen on this Mac's Tailscale address instead"
    )
    args = parser.parse_args()
    if not (DIST / "index.html").is_file():
        print("The web app is not built. Run `make web`.", file=sys.stderr)
        return 1
    try:
        host = tailscale_address() if args.tailscale else HOST
        server = make_server(args.port, host=host)
    except (AddressError, OSError) as error:
        print(f"Axis Tower did not start: {error}", file=sys.stderr)
        return 1
    with server:
        print(f"Axis Tower: http://{host}:{args.port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

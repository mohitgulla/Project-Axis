"""Axis's own Robinhood login: sign in, keep the tokens private, refresh them safely.

    uv run python -m axis.robinhood_login login     # the owner, in a browser on this Mac
    uv run python -m axis.robinhood_login status    # reads the saved login only
    uv run python -m axis.robinhood_login check     # reads the account list
    uv run python -m axis.robinhood_login refresh   # replaces the tokens now

The login is one file, `~/.axis/robinhood/login.json`, that only the owner's Mac user can
read. A refresh token works once, so a refresh holds a lock across processes and saves the
new pair before it lets go. When Robinhood rejects a refresh, the saved login is marked
expired and nothing is sent again until the owner signs in.

No token, code or server text is ever printed or put in an error.
"""

import base64
import contextlib
import fcntl
import hashlib
import json
import os
import secrets
import stat
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field, replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from axis.mask import last4
from axis.robinhood_tools import require_read

HOME = Path.home() / ".axis" / "robinhood"
CLIENT_NAME = "project-axis"
SCOPE = "internal"
PROTOCOL = "2025-06-18"
REFRESH_EARLY = 300  # seconds before expiry
TIMEOUT = 30
# Answers that say "try later", not "this token is no good".
TRY_LATER = {408, 425, 429}
# The only server error codes that are safe to repeat.
KNOWN_ERRORS = {
    "access_denied",
    "invalid_client",
    "invalid_grant",
    "invalid_request",
    "invalid_scope",
    "server_error",
    "temporarily_unavailable",
    "unauthorized_client",
    "unsupported_grant_type",
}


class LoginError(RuntimeError):
    """The login cannot be used. The message never holds a token or server text."""


class NeedsLogin(LoginError):
    """There is no usable login. Only the owner signing in fixes this."""


class TryLater(LoginError):
    """Robinhood could not be reached. The saved login is unchanged."""


@dataclass(frozen=True)
class Endpoints:
    """Robinhood's addresses, pinned so a changed answer cannot redirect the login."""

    server: str = "https://agent.robinhood.com/mcp/trading"
    authorize: str = "https://robinhood.com/oauth"
    token: str = "https://api.robinhood.com/oauth2/token/"
    register: str = "https://agent.robinhood.com/oauth/trading/register"


@dataclass(frozen=True)
class Login:
    client_id: str = field(repr=False)
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    saved_at: float
    expires_at: float
    expired: bool = False


# Storage


class Store:
    """The login file and its lock. Refuses a folder or file that others can open."""

    def __init__(self, home: Path = HOME):
        self.home = home
        self.path = home / "login.json"

    def _require_private(self, path: Path) -> None:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            raise LoginError(f"{path.name} is a link; refusing to use it")
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise LoginError(f"{path.name} is open to other users; refusing to use it")

    def load(self) -> Login:
        try:
            self._require_private(self.home)
            self._require_private(self.path)
            return Login(**json.loads(self.path.read_text()))
        except FileNotFoundError:
            raise NeedsLogin("not signed in; run the login command") from None
        except (ValueError, TypeError):
            raise NeedsLogin("the saved login is unreadable; sign in again") from None

    def save(self, login: Login) -> None:
        """Replace the file in one step. Call it while holding the lock."""
        fd, temp = tempfile.mkstemp(prefix=".login.", dir=self.home)  # made with mode 600
        try:
            with os.fdopen(fd, "w") as handle:
                json.dump(asdict(login), handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, self.path)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temp)
            raise

    @contextlib.contextmanager
    def locked(self) -> Iterator[None]:
        """Hold the lock across processes. It is released if the process dies."""
        self.home.parent.mkdir(mode=0o700, exist_ok=True)
        self.home.mkdir(mode=0o700, exist_ok=True)
        self._require_private(self.home)
        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW
        fd = os.open(self.home / "refresh.lock", flags, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


# HTTP


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # a redirect could carry a token to another host


_opener = urllib.request.build_opener(_NoRedirect)


def _post(url: str, body: bytes, headers: dict[str, str]) -> tuple[int, dict, bytes]:
    headers = {"Accept": "application/json", "User-Agent": f"{CLIENT_NAME}/0.1", **headers}
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with _opener.open(request, timeout=TIMEOUT) as answer:
            found = {name.lower(): value for name, value in answer.headers.items()}
            return answer.status, found, answer.read()
    except urllib.error.HTTPError as error:
        with error:
            return error.code, {}, error.read()
    except (OSError, ValueError) as error:
        raise TryLater(f"could not reach Robinhood ({type(error).__name__})") from None


def _object(body: bytes) -> dict:
    try:
        value = json.loads(body)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _error_code(value: object) -> str:
    return value if isinstance(value, str) and value in KNOWN_ERRORS else "unknown error"


def _post_form(url: str, form: dict[str, str]) -> tuple[int, dict]:
    kind = {"Content-Type": "application/x-www-form-urlencoded"}
    status, _, body = _post(url, urlencode(form).encode(), kind)
    return status, _object(body)


def _login_from(client_id: str, answer: dict) -> Login:
    access, refresh = answer.get("access_token"), answer.get("refresh_token")
    if not (isinstance(access, str) and access and isinstance(refresh, str) and refresh):
        raise LoginError("Robinhood's answer held no token pair; sign in again")
    try:
        lifetime = max(float(answer.get("expires_in") or 0), 0)
    except (TypeError, ValueError):
        lifetime = 0  # unknown: refresh before the next use
    now = time.time()
    return Login(client_id, access, refresh, saved_at=now, expires_at=now + lifetime)


# Refresh


def access_token(
    store: Store, endpoints: Endpoints = Endpoints(), rejected: str | None = None
) -> str:
    """Return a working access token, refreshing it first when needed.

    `rejected` is a token Robinhood just refused. It is replaced even if it looks current,
    unless another process has already replaced it.
    """

    def usable(login: Login) -> bool:
        if login.expired:
            raise NeedsLogin("Robinhood rejected the saved login; sign in again")
        early = login.expires_at - REFRESH_EARLY
        return login.access_token != rejected and time.time() < early

    login = store.load()
    if usable(login):
        return login.access_token
    with store.locked():
        login = store.load()  # another process may have refreshed while this one waited
        if not usable(login):
            login = _refresh(store, endpoints, login)
        return login.access_token


def _refresh(store: Store, endpoints: Endpoints, login: Login) -> Login:
    form = {
        "grant_type": "refresh_token",
        "refresh_token": login.refresh_token,
        "client_id": login.client_id,
    }
    status, answer = _post_form(endpoints.token, form)
    if 400 <= status < 500 and status not in TRY_LATER:
        store.save(replace(login, expired=True))
        code = _error_code(answer.get("error"))
        raise NeedsLogin(f"Robinhood rejected the refresh ({status}, {code}); sign in again")
    if status != 200:
        raise TryLater(f"the refresh did not complete ({status})")
    fresh = _login_from(login.client_id, answer)
    store.save(fresh)
    return fresh


# Sign in


def _wait_for_code(server: HTTPServer, state: str, issuer: str, wait: float) -> str:
    """Serve the local page Robinhood returns to, and return the code it carries."""
    result: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        timeout = 5  # browsers open spare connections and send nothing on them

        def do_GET(self):
            url = urlsplit(self.path)
            query = {key: values[0] for key, values in parse_qs(url.query).items()}
            known = secrets.compare_digest(query.get("state", "").encode(), state.encode())
            ours = url.path == "/callback" and known
            if ours:
                result.update(query)
            text = b"Axis received the answer. Go back to the terminal." if ours else b"Not found."
            self.send_response(200 if ours else 404)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(text)))
            self.end_headers()
            self.wfile.write(text)

        def log_message(self, *args):
            pass  # the address holds the code

    server.RequestHandlerClass = Handler
    deadline = time.monotonic() + wait
    while not result:
        server.timeout = deadline - time.monotonic()
        if server.timeout <= 0:
            raise LoginError("no answer from the browser in time; nothing was saved")
        server.handle_request()
    if "error" in result:
        raise LoginError(f"Robinhood refused the sign-in ({_error_code(result['error'])})")
    if result.get("iss") != issuer:
        raise LoginError("the answer did not come from Robinhood's login; nothing was saved")
    if not result.get("code"):
        raise LoginError("the answer held no code; nothing was saved")
    return result["code"]


def sign_in(
    store: Store,
    open_url: Callable[[str], object],
    endpoints: Endpoints = Endpoints(),
    wait: float = 600,
) -> Login:
    """Register Axis as its own client, let the owner approve it, and save the login."""
    with HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as server:
        back = f"http://127.0.0.1:{server.server_address[1]}/callback"
        about = {
            "client_name": CLIENT_NAME,
            "redirect_uris": [back],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "application_type": "native",
            "scope": SCOPE,
        }
        kind = {"Content-Type": "application/json"}
        status, _, body = _post(endpoints.register, json.dumps(about).encode(), kind)
        client_id = _object(body).get("client_id")
        if status not in (200, 201) or not isinstance(client_id, str) or not client_id:
            raise LoginError(f"Robinhood did not register Axis ({status})")
        verifier = secrets.token_urlsafe(64)
        digest = hashlib.sha256(verifier.encode()).digest()
        state = secrets.token_urlsafe(32)
        query = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": back,
            "scope": SCOPE,
            "state": state,
            "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
            "code_challenge_method": "S256",
            "resource": endpoints.server,
        }
        open_url(f"{endpoints.authorize}?{urlencode(query)}")
        code = _wait_for_code(server, state, endpoints.server, wait)
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": back,
        "client_id": client_id,
        "code_verifier": verifier,
    }
    with store.locked():
        status, answer = _post_form(endpoints.token, form)
        if status != 200:
            reason = _error_code(answer.get("error"))
            raise LoginError(f"Robinhood did not complete the sign-in ({status}, {reason})")
        login = _login_from(client_id, answer)
        store.save(login)
    return login


# Check


def _rpc_answer(headers: dict, body: bytes, number: int) -> dict:
    """Return the answer with this number from a JSON or event-stream body."""
    if not headers.get("content-type", "").startswith("text/event-stream"):
        return _object(body)
    for event in body.decode("utf-8", "replace").replace("\r\n", "\n").split("\n\n"):
        lines = [line[5:].strip() for line in event.split("\n") if line.startswith("data:")]
        answer = _object("\n".join(lines).encode())
        if answer.get("id") == number:
            return answer
    return {}


def read_accounts(store: Store, endpoints: Endpoints = Endpoints()) -> list[str]:
    """Return the last four digits of each account this login can read."""
    tool = require_read("get_accounts")
    token = access_token(store, endpoints)
    session: dict[str, str] = {}

    def send(message: dict) -> tuple[dict, dict]:
        nonlocal token
        for attempt in range(2):
            headers = {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": PROTOCOL,
                **session,
            }
            body = json.dumps({"jsonrpc": "2.0", **message}).encode()
            status, got, answer = _post(endpoints.server, body, headers)
            if status != 401 or attempt:
                break
            token = access_token(store, endpoints, rejected=token)
        if status not in (200, 202, 204):
            raise LoginError(f"Robinhood did not answer the account check ({status})")
        return got, _rpc_answer(got, answer, message.get("id", 0))

    hello = {
        "protocolVersion": PROTOCOL,
        "capabilities": {},
        "clientInfo": {"name": CLIENT_NAME, "version": "0.1"},
    }
    got, _ = send({"id": 1, "method": "initialize", "params": hello})
    if got.get("mcp-session-id"):
        session["Mcp-Session-Id"] = got["mcp-session-id"]
    send({"method": "notifications/initialized"})
    _, answer = send({"id": 2, "method": "tools/call", "params": {"name": tool, "arguments": {}}})
    try:
        result = answer["result"]
        if result.get("isError"):
            raise KeyError
        content = result.get("structuredContent") or json.loads(result["content"][0]["text"])
        rows = content.get("data", content)["accounts"]
        return sorted(last4(row["account_number"]) for row in rows)
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        raise LoginError("Robinhood's account list could not be read") from None


# Command


def _status(login: Login) -> str:
    if login.expired:
        return "login rejected by Robinhood; sign in again"
    hours = (login.expires_at - time.time()) / 3600
    age = (time.time() - login.saved_at) / 3600
    return f"signed in; tokens saved {age:.1f}h ago, next refresh due in {max(hours, 0):.1f}h"


def _open_browser(url: str) -> None:
    print("Opening Robinhood in the browser on this Mac. If nothing opens, use this address:")
    print(url, flush=True)
    webbrowser.open(url)


def main(args: list[str], store: Store | None = None, endpoints: Endpoints = Endpoints()) -> int:
    store = store or Store()
    command = args[0] if len(args) == 1 else ""
    try:
        if command == "login":
            print(_status(sign_in(store, _open_browser, endpoints)))
        elif command == "status":
            print(_status(store.load()))
        elif command == "refresh":
            access_token(store, endpoints, rejected=store.load().access_token)
            print(_status(store.load()))
        elif command == "check":
            found = read_accounts(store, endpoints)
            print(f"accounts readable: {len(found)} ({', '.join('..' + end for end in found)})")
        else:
            print("use one of: login, status, check, refresh", file=sys.stderr)
            return 2
    except LoginError as error:
        print(f"STOPPED: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

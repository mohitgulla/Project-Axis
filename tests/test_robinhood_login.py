"""Login tests against a made-up Robinhood on this machine. No real login is used."""

import json
import stat
import subprocess
import sys
import threading
import time
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

import pytest

from axis import robinhood_login as rl
from axis.robinhood_login import Endpoints, Login, LoginError, NeedsLogin, Store, TryLater

HOUR = 3600


class Fake(ThreadingHTTPServer):
    """Refresh tokens work once, as at Robinhood."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), FakeHandler)
        self.refresh, self.access = "refresh-0", "access-0"
        self.count = 0
        self.forms, self.calls = [], []
        self.token_status = None  # set to force an answer
        self.delay = 0
        self.stream = False
        self.guard = threading.Lock()
        base = f"http://127.0.0.1:{self.server_address[1]}"
        self.endpoints = Endpoints(f"{base}/mcp", f"{base}/auth", f"{base}/token", f"{base}/reg")

    def pair(self):
        self.count += 1
        self.refresh, self.access = f"refresh-{self.count}", f"access-{self.count}"
        return {
            "access_token": self.access,
            "refresh_token": self.refresh,
            "expires_in": 100 * HOUR,
        }


class FakeHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, value, kind="application/json", extra=()):
        body = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        for name, text in extra:
            self.send_header(name, text)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        fake = self.server
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/reg":
            fake.calls.append(("register", json.loads(body)))
            return self.reply(201, {"client_id": "client-axis"})
        if self.path == "/token":
            return self.token({k: v[0] for k, v in parse_qs(body.decode()).items()})
        if self.path == "/mcp":
            return self.mcp(json.loads(body))
        fake.calls.append(("elsewhere", dict(self.headers)))
        return self.reply(200, {})

    def token(self, form):
        fake = self.server
        with fake.guard:
            fake.forms.append(form)
            time.sleep(fake.delay)
            if fake.token_status in (302, 307):
                return self.reply(fake.token_status, {}, extra=[("Location", "/elsewhere")])
            if fake.token_status:
                return self.reply(fake.token_status, {"error": "refresh-0 leaked"})
            if form["grant_type"] == "refresh_token" and form["refresh_token"] != fake.refresh:
                return self.reply(400, {"error": "invalid_grant"})
            return self.reply(200, fake.pair())

    def mcp(self, message):
        fake = self.server
        fake.calls.append((message["method"], message.get("params"), dict(self.headers)))
        if self.headers["Authorization"] != f"Bearer {fake.access}":
            return self.reply(401, {})
        if "id" not in message:
            return self.reply(202, b"")
        rows = [{"account_number": "TEST-5678"}, {"account_number": "TEST-1234"}]
        result = {"content": [{"type": "text", "text": json.dumps({"data": {"accounts": rows}})}]}
        answer = {"jsonrpc": "2.0", "id": message["id"], "result": result}
        if fake.stream:
            data = b"event: message\r\ndata: " + json.dumps(answer).encode() + b"\r\n\r\n"
            return self.reply(200, data, "text/event-stream")
        return self.reply(200, answer, extra=[("Mcp-Session-Id", "session-1")])


@pytest.fixture
def fake():
    server = Fake()
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "axis" / "robinhood")


def saved(store, left=HOUR):
    now = time.time()
    login = Login("client-axis", "access-0", "refresh-0", saved_at=now, expires_at=now + left)
    with store.locked():
        store.save(login)
    return login


def mode(path):
    return stat.S_IMODE(path.stat().st_mode)


# Storage


def test_files_are_private_even_with_an_open_umask(store):
    import os

    old = os.umask(0)
    try:
        saved(store)
    finally:
        os.umask(old)
    assert mode(store.home) == mode(store.home.parent) == 0o700
    assert {path.name: mode(path) for path in store.home.iterdir()} == {
        "login.json": 0o600,
        "refresh.lock": 0o600,
    }


@pytest.mark.parametrize("name, bad", [("login.json", 0o640), (".", 0o750)])
def test_a_login_others_can_read_is_refused(store, name, bad):
    saved(store)
    (store.home / name).chmod(bad)
    with pytest.raises(LoginError, match="open to other users"):
        store.load()


def test_a_linked_login_file_is_refused(store, tmp_path):
    saved(store)
    store.path.rename(tmp_path / "other.json")
    store.path.symlink_to(tmp_path / "other.json")
    with pytest.raises(LoginError, match="link"):
        store.load()


@pytest.mark.parametrize("text", ["", "{", "[]", '{"client_id": "x"}'])
def test_a_damaged_login_asks_for_a_new_one(store, text):
    saved(store)
    store.path.write_text(text)
    with pytest.raises(NeedsLogin):
        store.load()


def test_a_failed_save_keeps_the_old_login(store, monkeypatch):
    login = saved(store)
    monkeypatch.setattr(rl.os, "replace", lambda *args: (_ for _ in ()).throw(OSError("full")))
    with store.locked(), pytest.raises(OSError):
        store.save(replace(login, access_token="new"))
    assert store.load() == login
    assert len(list(store.home.iterdir())) == 2


def test_the_default_place_is_not_arcs():
    assert Store().home.parts[-2:] == (".axis", "robinhood")


# Refresh


def test_a_current_token_is_used_without_a_request(store, fake):
    saved(store)
    assert rl.access_token(store, fake.endpoints) == "access-0"
    assert fake.forms == []


def test_a_refresh_replaces_and_saves_both_tokens(store, fake):
    saved(store, left=rl.REFRESH_EARLY - 1)
    assert rl.access_token(store, fake.endpoints) == "access-1"
    login = store.load()
    assert (login.access_token, login.refresh_token) == ("access-1", "refresh-1")
    assert mode(store.path) == 0o600


def test_the_new_pair_is_saved_before_the_lock_is_released(store, fake, monkeypatch):
    saved(store, left=0)
    events = []
    save, close = Store.save, rl.os.close
    monkeypatch.setattr(Store, "save", lambda *a: (save(*a), events.append("saved")))
    monkeypatch.setattr(rl.os, "close", lambda fd: (events.append("released"), close(fd)))
    rl.access_token(store, fake.endpoints)
    assert events == ["saved", "released"]


def test_processes_refreshing_at_once_send_one_request(store, fake):
    saved(store, left=0)
    fake.delay = 0.5
    code = (
        "import sys; from pathlib import Path; from axis.robinhood_login import *;"
        "print(access_token(Store(Path(sys.argv[1])), Endpoints(*sys.argv[2:])))"
    )
    ends = fake.endpoints
    args = [str(store.home), ends.server, ends.authorize, ends.token, ends.register]
    running = [
        subprocess.Popen(
            [sys.executable, "-c", code, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        for _ in range(4)
    ]
    results = [process.communicate(timeout=30) for process in running]
    assert [out.strip() for out, _ in results] == [b"access-1"] * 4, results
    assert len(fake.forms) == 1


def test_a_rejected_refresh_stops_until_a_new_login(store, fake):
    saved(store, left=0)
    fake.refresh = "someone else used it"
    with pytest.raises(NeedsLogin, match="400, invalid_grant"):
        rl.access_token(store, fake.endpoints)
    for _ in range(3):
        with pytest.raises(NeedsLogin):
            rl.access_token(store, fake.endpoints)
    assert len(fake.forms) == 1


@pytest.mark.parametrize("status", [302, 307, 408, 429, 500, 503])
def test_an_outage_keeps_the_login(store, fake, status):
    login = saved(store, left=0)
    fake.token_status = status
    with pytest.raises(TryLater):
        rl.access_token(store, fake.endpoints)
    assert store.load() == login
    assert len(fake.forms) == 1
    assert fake.calls == []  # a redirect is not followed
    fake.token_status = None
    assert rl.access_token(store, fake.endpoints) == "access-1"


def test_no_connection_keeps_the_login(store):
    login = saved(store, left=0)
    closed = Endpoints(token="http://127.0.0.1:1/token")
    with pytest.raises(TryLater):
        rl.access_token(store, closed)
    assert store.load() == login


# Sign in


def browser(changes=(), first=()):
    """Answer like the owner's browser, with some parts of the answer changed."""
    seen = {}

    def visit(url):
        query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        seen.update(query)
        issuer = query["resource"]
        answer = {"code": "code-1", "state": query["state"], "iss": issuer, **dict(changes)}
        answer = {k: v for k, v in answer.items() if v is not None}

        def go():
            for path in [*first, f"/callback?{urlencode(answer)}"]:
                try:
                    urlopen(query["redirect_uri"].replace("/callback", path), timeout=5).read()
                except OSError:
                    pass

        threading.Thread(target=go, daemon=True).start()

    visit.seen = seen
    return visit


def test_sign_in_registers_axis_and_saves_the_login(store, fake):
    visit = browser(first=["/favicon.ico", "/callback?state=wrong&code=bad"])
    rl.sign_in(store, visit, fake.endpoints, wait=10)
    login = store.load()
    assert (login.client_id, login.access_token) == ("client-axis", "access-1")
    assert fake.calls[0][1]["client_name"] == "project-axis"
    form = fake.forms[0]
    assert form["code"] == "code-1"
    digest = rl.hashlib.sha256(form["code_verifier"].encode()).digest()
    expected = rl.base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    assert visit.seen["code_challenge"] == expected
    assert visit.seen["code_challenge_method"] == "S256"


@pytest.mark.parametrize(
    "changes, wait, message",
    [
        ({"iss": "https://example.com"}, 10, "did not come from"),
        ({"iss": None}, 10, "did not come from"),
        ({"error": "access_denied"}, 10, "access_denied"),
        ({"error": "<text from the server>"}, 10, "unknown error"),
        ({"code": None}, 10, "no code"),
        ({"state": "wrong"}, 0.5, "in time"),
    ],
)
def test_a_wrong_answer_saves_nothing(store, fake, changes, wait, message):
    with pytest.raises(LoginError, match=message):
        rl.sign_in(store, browser(changes), fake.endpoints, wait=wait)
    assert fake.forms == []
    assert not store.path.exists()


def test_a_failed_sign_in_keeps_the_old_login(store, fake):
    login = saved(store)
    fake.token_status = 400
    with pytest.raises(LoginError, match="400, unknown error"):
        rl.sign_in(store, browser(), fake.endpoints, wait=10)
    assert store.load() == login


def test_a_new_sign_in_clears_a_rejected_login(store, fake):
    saved(store, left=0)
    fake.token_status = 401
    with pytest.raises(NeedsLogin):
        rl.access_token(store, fake.endpoints)
    fake.token_status = None
    rl.sign_in(store, browser(), fake.endpoints, wait=10)
    assert rl.access_token(store, fake.endpoints) == "access-1"


# Check and command


@pytest.mark.parametrize("stream", [False, True])
def test_check_reads_only_the_account_list(store, fake, stream):
    saved(store)
    fake.stream = stream
    assert rl.read_accounts(store, fake.endpoints) == ["1234", "5678"]
    methods = [call[0] for call in fake.calls]
    assert methods == ["initialize", "notifications/initialized", "tools/call"]
    assert fake.calls[2][1] == {"name": "get_accounts", "arguments": {}}
    assert fake.calls[2][2].get("Mcp-Session-Id") == (None if stream else "session-1")


def test_check_refreshes_once_when_the_token_is_refused(store, fake):
    saved(store)
    fake.access = "revoked"
    assert rl.read_accounts(store, fake.endpoints) == ["1234", "5678"]
    assert len(fake.forms) == 1


def test_commands_never_print_a_token_or_full_account(store, fake, capsys):
    saved(store)
    for command in ("status", "check", "refresh", "check"):
        assert rl.main([command], store, fake.endpoints) == 0
    fake.token_status = 400
    assert rl.main(["refresh"], store, fake.endpoints) == 1
    assert rl.main(["check"], store, fake.endpoints) == 1
    assert rl.main(["status"], store, fake.endpoints) == 0
    assert rl.main(["buy"], store, fake.endpoints) == 2
    out = "".join(capsys.readouterr()) + repr(store.load())
    assert "accounts readable: 2 (..1234, ..5678)" in out
    for secret in ("access-", "refresh-", "client-axis", "TEST-"):
        assert secret not in out

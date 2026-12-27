import http.client
import json
import subprocess
import threading

import pytest
from made_up_vault import build

from axis import tower, vault
from axis.tower_sample import TABS


@pytest.fixture
def ask(tmp_path, monkeypatch):
    """Run a server on a free port, with no vault set, and return a request function."""
    monkeypatch.delenv(vault.ENV_VAR, raising=False)
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<title>Axis Tower</title>")
    (dist / "assets" / "app-1a2b.js").write_text("1")
    (dist / "manifest.webmanifest").write_text("{}")
    (tmp_path / "secret.txt").write_text("outside")
    server = tower.make_server(0, dist)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def request(path, method="GET", host=None):
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        connection.request(method, path, headers={"Host": host} if host else {})
        response = connection.getresponse()
        body = response.read()
        connection.close()
        return response, body

    request.address = server.server_address[0]
    yield request
    server.shutdown()
    server.server_close()


def test_listens_on_this_mac_only(ask):
    assert ask.address == "127.0.0.1"


@pytest.mark.parametrize("tab", TABS)
def test_each_tab_is_labelled_sample_data(ask, tab):
    response, body = ask(f"/api/{tab}")
    data = json.loads(body)
    assert response.status == 200
    assert data["sample"] is True
    assert data["as_of"] and data["cadence_s"]
    assert response.getheader("Cache-Control") == "no-store"


def test_sample_totals_add_up():
    invested = TABS["investments"]()
    assert invested["total"] == sum(h["value"] for h in invested["holdings"])
    assert invested["total"] == sum(c["value"] for c in invested["categories"])


def test_taxes_come_from_the_vault(ask, tmp_path, monkeypatch):
    monkeypatch.setenv(vault.ENV_VAR, str(build(tmp_path / "vault")))
    response, body = ask("/api/taxes")
    data = json.loads(body)
    assert response.status == 200
    assert response.getheader("Cache-Control") == "no-store"
    assert data["sample"] is False
    assert data["years"][0]["summary"]["totals"][0]["amount"] == "-8000"


def test_net_worth_comes_from_the_vault(ask, tmp_path, monkeypatch):
    monkeypatch.setenv(vault.ENV_VAR, str(build(tmp_path / "vault")))
    data = json.loads(ask("/api/net-worth")[1])
    assert (data["sample"], data["problem"], data["as_of"]) == (False, None, "2026-01-05")
    assert data["total"] == "102500.25"


def test_net_worth_without_a_safe_vault_shows_no_figures(ask, tmp_path, monkeypatch):
    assert "AXIS_DATA_DIR is not set" in json.loads(ask("/api/net-worth")[1])["problem"]
    folder = build(tmp_path / "vault")
    folder.chmod(0o755)
    monkeypatch.setenv(vault.ENV_VAR, str(folder))
    data = json.loads(ask("/api/net-worth")[1])
    assert "open to other users" in data["problem"]
    assert (data["sample"], data["total"], data["groups"]) == (False, None, [])


def test_the_projection_comes_from_the_vault(ask, tmp_path, monkeypatch):
    assert "AXIS_DATA_DIR is not set" in json.loads(ask("/api/projection")[1])["problem"]
    monkeypatch.setenv(vault.ENV_VAR, str(build(tmp_path / "vault")))
    data = json.loads(ask("/api/projection")[1])
    assert (data["sample"], data["problem"], data["as_of"]) == (False, None, "2026-01-05")
    assert data["history"][-1]["day"] == "2028-12-31"
    assert data["goals"][0]["amount"] == "145000"
    # Today's figures never come with it, and the Net Worth tab has nothing projected.
    assert "goals" not in json.loads(ask("/api/net-worth")[1])


def test_taxes_without_a_safe_vault_show_no_figures(ask, tmp_path, monkeypatch):
    assert "AXIS_DATA_DIR is not set" in json.loads(ask("/api/taxes")[1])["problem"]
    folder = build(tmp_path / "vault")
    folder.chmod(0o755)
    monkeypatch.setenv(vault.ENV_VAR, str(folder))
    data = json.loads(ask("/api/taxes")[1])
    assert "open to other users" in data["problem"]
    assert (data["sample"], data["years"]) == (False, [])


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
@pytest.mark.parametrize("path", ["/", "/api/taxes"])
def test_only_get_is_answered(ask, method, path):
    response, _ = ask(path, method)
    assert response.status == 405
    assert response.getheader("Allow") == "GET"


@pytest.mark.parametrize("host", ["example.com", "example.com:4004", "127.0.0.1.example.com"])
def test_other_host_names_are_refused(ask, host):
    response, body = ask("/api/taxes", host=host)
    assert response.status == 403
    assert b"years" not in body


def test_pages_and_files(ask):
    for path in ("/", "/taxes", "/credit-cards"):
        response, body = ask(path)
        assert response.status == 200 and b"Axis Tower" in body
        assert response.getheader("Cache-Control") == "no-cache"
        assert "default-src 'self'" in response.getheader("Content-Security-Policy")
    response, _ = ask("/assets/app-1a2b.js")
    assert response.getheader("Content-Type") == "text/javascript"
    assert "immutable" in response.getheader("Cache-Control")
    response, _ = ask("/manifest.webmanifest")
    assert response.getheader("Content-Type") == "application/manifest+json"


@pytest.mark.parametrize("path", ["/../secret.txt", "/%2e%2e/secret.txt", "/a%00.txt", "/no.js"])
def test_nothing_outside_the_built_app_is_served(ask, path):
    response, body = ask(path)
    assert response.status == 404
    assert b"outside" not in body


@pytest.mark.parametrize("path", ["/api", "/api/", "/api/nope", "/api/taxes/x"])
def test_unknown_api_paths(ask, path):
    assert ask(path)[0].status == 404


@pytest.mark.parametrize(
    "host", ["0.0.0.0", "", "::", "10.0.0.5", "192.168.1.5", "100.63.255.255", "100.128.0.1", "mac"]
)
def test_refuses_to_listen_anywhere_else(host):
    with pytest.raises(tower.AddressError):
        tower.make_server(0, host=host)


@pytest.mark.parametrize(
    ("client", "allowed"),
    [("100.64.0.9", True), ("10.0.0.7", False), ("192.168.1.7", False), ("127.0.0.1", False)],
)
def test_only_tailscale_callers_get_through(client, allowed):
    server = tower.TailscaleServer(("127.0.0.1", 0), tower.Handler, bind_and_activate=False)
    assert server.verify_request(None, (client, 50000)) is allowed
    server.server_close()


@pytest.mark.parametrize(
    ("name", "status"),
    [
        ("mac-mini:4004", 200),
        ("100.64.0.9:4004", 200),
        ("mac-mini.example.com:4004", 403),
        ("other-mac:4004", 403),
        ("127.0.0.1:4004", 403),
        ("localhost:4004", 403),
    ],
)
def test_names_accepted_on_tailscale(monkeypatch, tmp_path, name, status):
    """The real handler for a Tailscale address, listening on this Mac so the test can reach it."""
    monkeypatch.setattr(
        tower,
        "TailscaleServer",
        lambda address, handler: tower.ThreadingHTTPServer(("127.0.0.1", 0), handler),
    )
    server = tower.make_server(0, tmp_path, host="100.64.0.9")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    connection.request("GET", "/api/health", headers={"Host": name})
    assert connection.getresponse().status == status
    connection.close()
    server.shutdown()
    server.server_close()


def test_a_dropped_caller_gets_no_answer():
    server = tower.TailscaleServer(("127.0.0.1", 0), tower.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    with pytest.raises((http.client.RemoteDisconnected, ConnectionError)):
        connection.request("GET", "/api/health")
        connection.getresponse()
    connection.close()
    server.shutdown()
    server.server_close()


def fake_cli(monkeypatch, output, code=0):
    result = subprocess.CompletedProcess([], code, stdout=output, stderr="")
    monkeypatch.setattr(tower.subprocess, "run", lambda *args, **kwargs: result)


def test_finds_the_tailscale_address(monkeypatch, tmp_path):
    """The fake acts like the Mac app, which prints an address only when told to be a CLI."""
    cli = tmp_path / "tailscale"
    cli.write_text('#!/bin/sh\n[ "$TAILSCALE_BE_CLI" = 1 ] && echo 100.64.0.9\n')
    cli.chmod(0o755)
    monkeypatch.setattr(tower.shutil, "which", lambda name: str(cli))
    assert tower.tailscale_address() == "100.64.0.9"


@pytest.mark.parametrize(("output", "code"), [("", 0), ("192.168.1.5\n", 0), ("100.64.0.9\n", 1)])
def test_does_not_start_without_a_tailscale_address(monkeypatch, tmp_path, capsys, output, code):
    (tmp_path / "index.html").write_text("")
    monkeypatch.setattr(tower, "DIST", tmp_path)
    monkeypatch.setattr("sys.argv", ["axis.tower", "--tailscale"])
    monkeypatch.setattr(tower, "make_server", lambda *a, **k: pytest.fail("it started"))
    fake_cli(monkeypatch, output, code)
    assert tower.main() == 1
    assert "did not start" in capsys.readouterr().err


def test_does_not_start_when_tailscale_is_missing(monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(tower.subprocess, "run", missing)
    with pytest.raises(tower.AddressError):
        tower.tailscale_address()

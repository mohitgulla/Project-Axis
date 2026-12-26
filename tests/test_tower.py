import http.client
import json
import threading

import pytest

from axis import tower, vault
from axis.tower_sample import TABS


@pytest.fixture
def ask(tmp_path, monkeypatch):
    """Run a server on a free port, with the vault unavailable, and return a request function."""

    def no_vault():
        raise AssertionError("the app opened the vault")

    monkeypatch.setattr(vault, "open_vault", no_vault)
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
    worth = TABS["net-worth"]()
    parts = sum(a["value"] for a in worth["assets"]) - sum(d["value"] for d in worth["debts"])
    assert worth["total"] == parts == worth["history"][-1]["value"]
    assert sum(a["value"] for a in worth["accounts"]) == sum(a["value"] for a in worth["assets"])
    invested = TABS["investments"]()
    assert invested["total"] == sum(h["value"] for h in invested["holdings"])
    assert invested["total"] == sum(c["value"] for c in invested["categories"])
    tax = TABS["taxes"]()
    assert tax["net"] == sum(m["gain"] or 0 for m in tax["months"])


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
@pytest.mark.parametrize("path", ["/", "/api/taxes"])
def test_only_get_is_answered(ask, method, path):
    response, _ = ask(path, method)
    assert response.status == 405
    assert response.getheader("Allow") == "GET"


@pytest.mark.parametrize("host", ["example.com", "example.com:4190", "127.0.0.1.example.com"])
def test_other_host_names_are_refused(ask, host):
    response, body = ask("/api/taxes", host=host)
    assert response.status == 403
    assert b"owed" not in body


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

import asyncio
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).parent.parent
PLUGIN = ROOT / "hermes" / "plugins" / "axis-status"


@pytest.fixture(scope="module")
def plugin():
    spec = importlib.util.spec_from_file_location("axis_status", PLUGIN / "__init__.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def card(id_, title, status="ready", tenant=None):
    return {
        "id": id_,
        "title": title,
        "status": status,
        "tenant": tenant,
        "body": "Body.",
        "completed_at": 1 if status == "done" else None,
    }


A, B, C, D, E, F, G, H, J = (f"t_{n * 8}" for n in "abcdef012")


@pytest.fixture
def board():
    return {
        "cards": [
            card(A, "Step 1 · Repo", "done"),
            card(B, "Step 2.1 · Trades"),
            card(C, "Step 2.2 · Crypto", "todo"),
            card(D, "Step 2.3 · Client", "blocked"),
            card(E, "Step 2 · Import", "todo"),
            card(F, "Backup drive", "ready", "owner"),
            card(G, "File the return", "blocked", "owner"),
            card(H, "Tax 2030 #1 · Lot decision", "ready", "owner"),
            card(J, "Tax 2030 #2 · Option roll", "blocked", "owner"),
        ],
        "needs": {B: [A], C: [B, F], E: [B, C, D], G: [E]},
        "notes": {D: "Needs a login check"},
    }


def pull(number, state="OPEN", branch="feat/x", body=""):
    return {
        "number": number,
        "title": f"Change {number}",
        "url": f"https://x/{number}",
        "headRefName": branch,
        "isDraft": False,
        "state": state,
        "body": body,
    }


ITEMS = [
    {"year": "2030", "id": "1", "topic": "ABC lot", "settled_by": "owner by 2030-12-31"},
    {"year": "2030", "id": "2", "topic": "XYZ roll", "settled_by": "tax preparer"},
]


def part(text, title):
    return text.split(f"**{title}**\n")[1].split("\n\n")[0]


def test_every_row_is_a_ticket(plugin, board):
    text = plugin.render(board, [], ITEMS)
    assert "██░░░░░░░░ 1/4 build cards done (25%) · 1 blocked · 1 ready · 1 waiting" in text
    assert "Tickets: 2 waiting on you · 2 on others" in text
    assert part(text, "⏭️ Up next") == f"• `{B}` Step 2.1 · Trades"
    assert part(text, "⛔ Build blocked").endswith("Client\n    ↳ Needs a login check")
    assert part(text, "🎫 Open tickets").splitlines() == [
        f"• `{F}` Backup drive",
        "    ↳ waiting on you · holds up Step 2.2",
        f"• `{H}` Tax 2030 #1 · ABC lot",
        "    ↳ waiting on you: by 2030-12-31",
        f"• `{G}` File the return",
        "    ↳ waiting on Step 2",
        f"• `{J}` Tax 2030 #2 · XYZ roll",
        "    ↳ waiting on tax preparer",
    ]
    assert "Step 1 · Repo — " in part(text, "✅ Recently done")
    assert "disagree" not in text
    assert text.endswith("`!axis all` for every build card · `!axis <id>` for one")


def test_held_card_is_not_up_next(plugin, board):
    trades = next(c for c in board["cards"] if c["id"] == B)
    trades["body"] = "Goal.\n\nStart: by hand, the owner answers first\n"
    text = plugin.render(board, [], ITEMS)
    title = "✋ Held: will not start on its own"
    assert "1 held" in text
    assert "Up next" not in text
    assert part(text, title).endswith("Trades\n    ↳ the owner answers first")
    board["notes"][B] = "Waiting for a second check"
    assert part(plugin.render(board, [], ITEMS), title).endswith("↳ Waiting for a second check")
    trades["status"] = "running"
    text = plugin.render(board, [], ITEMS)
    assert "Held" not in text
    assert B in part(text, "🟢 In progress")


def test_board_and_vault_must_agree(plugin, board):
    text = plugin.render(board, [], [ITEMS[0], {**ITEMS[1], "id": "3"}])
    assert part(text, "⚠️ Board and vault disagree").splitlines() == [
        "• Tax 2030 #3 is open in the vault but has no open ticket",
        f"• `{J}` Tax 2030 #2 is settled in the vault; close the ticket",
    ]


def test_titles_link_to_the_card_thread(plugin, board, tmp_path, monkeypatch):
    state = tmp_path / "state.json"
    monkeypatch.setattr(plugin, "THREADS", state)
    assert plugin.load_threads() == {}
    state.write_text(json.dumps({"threads": {B: "12.34", C: "sending"}}))
    assert plugin.load_threads() == {B: "12.34"}
    text = plugin.render({**board, "threads": plugin.load_threads()}, [], ITEMS)
    assert "/p1234)" in part(text, "⏭️ Up next")


def test_all_lists_cards_under_their_step(plugin, board):
    prs = [pull(8, body=f"Card: {B}"), pull(5, "MERGED", body=f"Text\n\nCard: {A}")]
    text = plugin.render(board, prs, ITEMS, show_all=True)
    assert part(text, "Step 1 · Repo · [PR #5](https://x/5) merged") == "• done"
    assert part(text, "Step 2 · Import").splitlines() == [
        f"• `{B}` Step 2.1 · Trades · [PR #8](https://x/8) open · ready",
        f"• `{C}` Step 2.2 · Crypto · needs Step 2.1, Backup drive",
        f"• `{D}` Step 2.3 · Client · blocked",
    ]


@pytest.mark.parametrize("link", [{"branch": f"feat/{B}-trades"}, {"body": f"Card: `{B}`"}])
def test_card_with_open_pr_is_in_review(plugin, board, link):
    text = plugin.render(board, [pull(7, **link)], ITEMS)
    assert part(text, "👀 Awaiting your review") == "• [PR #7](https://x/7) Step 2.1 · Trades"
    assert "Up next" not in text


def test_card_with_draft_pr_is_in_progress(plugin, board):
    text = plugin.render(board, [{**pull(7, body=f"Card: {B}"), "isDraft": True}], ITEMS)
    assert "[PR #7](https://x/7) open" in part(text, "🟢 In progress")
    assert "Awaiting" not in text


def test_merged_pr_does_not_make_a_card_active(plugin, board):
    text = plugin.render(board, [pull(7, "MERGED", f"feat/{B}")], ITEMS)
    assert "In progress" not in text
    assert "Awaiting" not in text


def test_only_the_card_line_links_a_pr(plugin, board):
    text = plugin.render(board, [pull(7, body=f"Follows {B}.")], ITEMS)
    assert part(text, "👀 Awaiting your review").endswith("Change 7 (no card)")


def test_failed_sources_are_named(plugin, board):
    text = plugin.render(board, None, None)
    assert "Could not read GitHub" in text
    assert "Could not read the vault" in text
    assert "Could not read GitHub" in plugin.render_card(board, None, "2")


@pytest.mark.parametrize("key", ["2.2", "step 2.2", "Step 2.2", C])
def test_one_card(plugin, board, key):
    assert "Needs first: Step 2.1 · Trades" in plugin.render_card(board, [], key)


def test_one_step_lists_its_cards_and_all_prs(plugin, board):
    prs = [
        pull(9, body=f"Card: {B}"),
        pull(8, "CLOSED", body=f"Card: {B}"),
        pull(7, "MERGED", body=f"Card: {B}"),
    ]
    text = plugin.render_card(board, prs, "2")
    assert "Needs first" not in text
    assert "Trades · [PR #7](https://x/7) merged, [PR #9](https://x/9) open" in text


def test_unknown_card(plugin, board):
    assert "No such step" in plugin.render_card(board, [], "99")


def test_error_text_is_not_sent(plugin, monkeypatch):
    def fail():
        raise RuntimeError("private")

    monkeypatch.setattr(plugin, "load_board", fail)
    monkeypatch.setattr(plugin, "load_prs", list)
    assert "private" not in asyncio.run(plugin.handle("2"))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("!axis", "/axis"),
        ("<@U123> !axis all", "/axis all"),
        ("!AXIS 2", "/axis 2"),
        ("!axisx", None),
        ("what does !axis do", None),
    ],
)
def test_rewrite(plugin, text, expected):
    source = SimpleNamespace(platform=SimpleNamespace(value="slack"))
    result = plugin.rewrite(event=SimpleNamespace(source=source, text=text))
    assert (result and result["text"]) == expected


def run_open_items(vault):
    env = {**os.environ, "PYTHONPATH": str(ROOT), "AXIS_DATA_DIR": str(vault)}
    script = [sys.executable, str(PLUGIN / "open_items.py")]
    return subprocess.run(script, env=env, capture_output=True, text=True, check=False)


def test_open_items_leave_out_detail_and_settled_rows(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir(mode=0o700)
    year = vault / "tax" / "2030"
    year.mkdir(parents=True)
    (year / "open_items.csv").write_text(
        "id,topic,status,detail,settled_by\n"
        "1,ABC lot,open,SECRET 1234,owner\n"
        "2,Old,settled,SECRET,owner\n"
    )
    out = run_open_items(vault)
    assert json.loads(out.stdout) == [
        {"year": "2030", "id": "1", "topic": "ABC lot", "settled_by": "owner"}
    ]
    assert "SECRET" not in out.stdout + out.stderr


def test_open_items_refuse_a_shared_vault(tmp_path):
    tmp_path.chmod(0o755)
    out = run_open_items(tmp_path)
    assert out.returncode == 1
    assert out.stderr.strip() == "VaultError"

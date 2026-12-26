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
    return {"id": id_, "title": title, "status": status, "tenant": tenant, "body": "Body."}


A, B, C, D, E, F, G = (f"t_{n * 8}" for n in "abcdef0")


@pytest.fixture
def board():
    return {
        "cards": [
            card(A, "Step 1 · Repo", "done"),
            card(B, "Step 2.1 · Trades"),
            card(C, "Step 2.2 · Crypto", "todo"),
            card(D, "Step 2.3 · Client", "blocked"),
            card(E, "Step 2 · Import", "todo"),
            card(F, "Backup drive", "blocked", "owner"),
            card(G, "File the return", "blocked", "owner"),
        ],
        "needs": {B: [A], C: [B], E: [B, C, D], G: [E]},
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


def test_summary_sorts_cards_and_items(plugin, board):
    text = plugin.render(board, [], ITEMS)
    assert "█░ 1 of 2 steps done, 1 of 4 cards done" in text
    assert part(text, "Next") == "• Step 2.1 · Trades"
    assert "Needs a login check" in part(text, "Blocked")
    assert part(text, "Project tasks for you") == "• Backup drive"
    assert part(text, "Tax items for you to settle") == "• 2030 #1 ABC lot: owner by 2030-12-31"
    assert "XYZ roll" in part(text, "Tax items waiting on something else")
    assert "Crypto" not in text


def test_all_lists_cards_under_their_step(plugin, board):
    prs = [pull(8, body=f"Card: {B}"), pull(5, "MERGED", body=f"Text\n\nCard: {A}")]
    text = plugin.render(board, prs, ITEMS, show_all=True)
    assert part(text, "Step 1 · Repo · [PR #5](https://x/5) merged") == "• done"
    assert part(text, "Step 2 · Import").splitlines() == [
        "• Step 2.1 · Trades · [PR #8](https://x/8) open · ready",
        "• Step 2.2 · Crypto · needs Step 2.1",
        "• Step 2.3 · Client · blocked",
    ]


@pytest.mark.parametrize("link", [{"branch": f"feat/{B}-trades"}, {"body": f"Card: `{B}`"}])
def test_card_with_open_pr_is_in_progress(plugin, board, link):
    text = plugin.render(board, [pull(7, **link)], ITEMS)
    assert "[PR #7](https://x/7) open" in part(text, "In progress")
    assert part(text, "PRs for you to review").endswith("Change 7: Step 2.1")
    assert "**Next**" not in text


def test_merged_pr_does_not_make_a_card_active(plugin, board):
    text = plugin.render(board, [pull(7, "MERGED", f"feat/{B}")], ITEMS)
    assert "In progress" not in text
    assert "PRs for you" not in text


def test_only_the_card_line_links_a_pr(plugin, board):
    text = plugin.render(board, [pull(7, body=f"Follows {B}.")], ITEMS)
    assert part(text, "PRs for you to review").endswith("Change 7: no card")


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

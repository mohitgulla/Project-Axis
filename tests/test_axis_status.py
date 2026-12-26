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


@pytest.fixture
def board():
    return {
        "cards": [
            card("t_1", "Step 1 · Repo", "done"),
            card("t_2", "Step 2 · Import"),
            card("t_3", "Step 3 · Report", "todo"),
            card("t_4", "Step 4 · Client", "blocked"),
            card("t_9", "Backup drive", "blocked", "owner"),
        ],
        "needs": {"t_2": ["t_1"], "t_3": ["t_2"]},
        "notes": {"t_4": "Needs a login check"},
    }


ITEMS = [
    {"year": "2030", "id": "1", "topic": "ABC lot", "settled_by": "owner by 2030-12-31"},
    {"year": "2030", "id": "2", "topic": "XYZ roll", "settled_by": "tax preparer"},
]


def part(text, title):
    return text.split(f"**{title}**\n")[1].split("\n\n")[0]


def test_summary_sorts_cards_and_items(plugin, board):
    text = plugin.render(board, [], ITEMS)
    assert "█░░░ 1 of 4 build steps done" in text
    assert part(text, "Next") == "• Step 2 · Import (`t_2`)"
    assert "Needs a login check" in part(text, "Blocked")
    assert "Backup drive" in part(text, "Project tasks for you")
    assert part(text, "Tax items for you to settle") == "• 2030 #1 ABC lot: owner by 2030-12-31"
    assert "XYZ roll" in part(text, "Tax items waiting on something else")
    assert "Step 3" not in text


def test_all_adds_waiting_and_done(plugin, board):
    text = plugin.render(board, [], ITEMS, show_all=True)
    assert part(text, "Waiting on other steps").endswith("needs Step 2")
    assert "Step 1" in part(text, "Done")


def test_card_with_open_pr_is_in_progress(plugin, board):
    pr = {"number": 7, "title": "Import", "url": "https://x/7", "headRefName": "feat/t_2-x"}
    text = plugin.render(board, [pr], ITEMS)
    assert "Step 2" in part(text, "In progress")
    assert "**Next**" not in text
    assert "[PR #7](https://x/7)" in text


def test_failed_sources_are_named(plugin, board):
    text = plugin.render(board, None, None)
    assert "Could not read GitHub" in text
    assert "Could not read the vault" in text


@pytest.mark.parametrize("key", ["3", "step 3", "Step 3", "t_3"])
def test_one_card(plugin, board, key):
    assert "Needs first: Step 2 · Import" in plugin.render_card(board, key)


def test_unknown_card(plugin, board):
    assert "No such step" in plugin.render_card(board, "99")


def test_error_text_is_not_sent(plugin, monkeypatch):
    def fail():
        raise RuntimeError("private")

    monkeypatch.setattr(plugin, "load_board", fail)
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

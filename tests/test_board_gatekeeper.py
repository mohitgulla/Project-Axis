import copy
import importlib.util
import sqlite3
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "hermes" / "scripts" / "axis_board_gatekeeper.py"
A, B, C, D, E = (f"t_{n * 8}" for n in "abcde")


@pytest.fixture
def gk(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("gatekeeper", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "STATE", tmp_path / "state" / "gatekeeper.json")
    return module


def card(id_, title, status="todo", tenant="build", assignee=None):
    return {"id": id_, "title": title, "status": status, "tenant": tenant, "assignee": assignee}


def pull(number, card_id="", state="OPEN"):
    return {
        "number": number,
        "title": f"Change {number}",
        "url": f"https://x/{number}",
        "headRefName": "feat/x",
        "state": state,
        "body": f"Card: {card_id}",
    }


@pytest.fixture
def board():
    return {
        "cards": [
            card(A, "Step 2.1 · Trades", "ready"),
            card(B, "Step 2.2 · Rows & <types>"),
            card(C, "Step 2 · Import", "ready"),
            card(D, "Backup drive", "ready", "owner"),
            card(E, "Step 1 · Repo", "done"),
        ],
        "needs": {A: [E], B: [A], C: [A, B]},
    }


class World:
    """Runs the gatekeeper against a fake Slack and keeps its state between runs."""

    def __init__(self, gk, board):
        self.gk, self.board, self.state, self.posts, self.fail = gk, board, {}, [], None

    def send(self, method, **payload):
        if self.fail:
            raise self.fail
        self.posts.append((method, payload.get("thread_ts"), payload["text"]))
        return f"ts{len(self.posts)}"

    def run(self, *prs):
        self.posts.clear()

        def save(state):
            self.state = copy.deepcopy(state)

        state = copy.deepcopy(self.state)
        self.gk.Gatekeeper(state, save, self.send, self.gk.load_plugin()).run(self.board, list(prs))
        return [text for _, _, text in self.posts]

    def set(self, id_, **changes):
        next(c for c in self.board["cards"] if c["id"] == id_).update(changes)


@pytest.fixture
def world(gk, board):
    return World(gk, board)


def test_only_startable_build_cards_get_a_thread_and_only_once(world):
    posts = world.run()
    assert len(posts) == 1
    assert A in posts[0]
    assert world.run() == []


def test_pr_life_is_posted_in_the_card_thread(world):
    world.run()
    ts = world.state["threads"][A]
    assert world.run(pull(5, A)) == ["<https://x/5|PR #5> is open: Change 5"]
    assert world.posts[0][1] == ts
    assert "stays open until its work is checked" in world.run(pull(5, A, "MERGED"))[0]
    world.set(A, status="done")
    world.set(B, status="ready")
    posts = world.run(pull(5, A, "MERGED"))
    assert posts[0].startswith(":white_check_mark:")
    assert "PR #5" in posts[0]
    assert "Rows &amp; &lt;types&gt;" in posts[1]
    assert world.run(pull(5, A, "MERGED")) == []


def test_closed_pr_and_reopened_card(world):
    world.run()
    assert world.run(pull(5, A, "CLOSED")) == ["<https://x/5|PR #5> was closed without merging."]
    world.set(A, status="done")
    world.run(pull(5, A, "CLOSED"))
    world.set(A, status="ready")
    assert "Reopened" in world.run(pull(5, A, "CLOSED"))[0]


def test_old_finished_cards_stay_quiet(world):
    world.set(A, status="done")
    assert world.run(pull(1, A, "MERGED"), pull(2, E, "MERGED")) == []


@pytest.mark.parametrize(
    ("changes", "pr", "expected"),
    [
        ({}, pull(5), "has no card"),
        ({}, pull(5, "t_99999999"), "has no card"),
        ({"status": "done"}, pull(5, A), "marked done, but"),
        ({}, pull(5, B), "still needs Step 2.1"),
        ({"assignee": "axis"}, pull(5, A), "has an assignee"),
    ],
)
def test_broken_rules_are_flagged_once(world, changes, pr, expected):
    world.set(A, **changes)
    flags = [t for t in world.run(pr) if t.startswith(":warning:")]
    assert len(flags) == 1
    assert expected in flags[0]
    assert world.run(pr) == []


def test_fixed_rule_is_flagged_again_if_it_comes_back(world):
    world.run(pull(5))
    assert not any(":warning:" in t for t in world.run(pull(5, A)))
    assert any(":warning:" in t for t in world.run(pull(5)))


def test_step_pr_does_not_wait_for_its_own_cards(world):
    assert not any(":warning:" in t for t in world.run(pull(5, C)))


def test_refused_message_is_sent_on_the_next_run(gk, world):
    world.fail = gk.NotSent("rate limit")
    with pytest.raises(gk.NotSent):
        world.run()
    world.fail = None
    assert len(world.run()) == 1


def test_dropped_connection_never_posts_twice(world):
    world.fail = TimeoutError()
    with pytest.raises(TimeoutError):
        world.run()
    world.fail = None
    assert world.run() == []


def test_failures_are_reported_once_and_reset(gk, monkeypatch, capsys):
    def fail(*_args):
        raise RuntimeError("could not read GitHub")

    monkeypatch.setattr(gk, "check", fail)
    output = []
    for _ in range(7):
        assert gk.main() == 0
        output.append(capsys.readouterr().out)
    assert [bool(o) for o in output] == [False] * 4 + [True] + [False] * 2
    monkeypatch.setattr(gk, "check", lambda *_args: None)
    gk.main()
    assert "failures" not in gk.load_state()


def test_github_failure_sends_nothing(gk, monkeypatch):
    plugin = gk.load_plugin()
    monkeypatch.setattr(plugin, "load_prs", lambda: None)
    monkeypatch.setattr(gk, "load_plugin", lambda: plugin)
    with pytest.raises(RuntimeError, match="GitHub"):
        gk.check({}, None, None)


def test_damaged_state_stops_the_run(gk):
    gk.STATE.parent.mkdir()
    gk.STATE.write_text("{")
    with pytest.raises(ValueError):
        gk.main()


def test_board_is_opened_read_only(gk, tmp_path, monkeypatch):
    monkeypatch.setattr(gk, "DB", tmp_path / "missing.db")
    with pytest.raises(sqlite3.OperationalError):
        gk.load_board()
    assert not gk.DB.exists()

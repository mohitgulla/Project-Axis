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
    return {
        "id": id_,
        "title": title,
        "body": "",
        "status": status,
        "tenant": tenant,
        "assignee": assignee,
        "error": None,
    }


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
        "notes": {},
    }


class World:
    """Runs the gatekeeper against a fake Slack and keeps its state between runs."""

    def __init__(self, gk, board):
        self.gk, self.board, self.state, self.posts, self.fail = gk, board, {}, [], None
        self.changes = []
        self.runs = []  # check runs on main, newest first

    def send(self, method, **payload):
        if self.fail:
            raise self.fail
        self.posts.append((method, payload.get("thread_ts"), payload["text"]))
        return f"ts{len(self.posts)}"

    def change(self, *args):
        self.changes.append(args)

    def run(self, *prs):
        """Returns posts other than the start notice. Board changes are recorded, not applied."""
        self.posts.clear()
        self.changes.clear()

        def save(state):
            self.state = copy.deepcopy(state)

        state = copy.deepcopy(self.state)
        ax = self.gk.load_plugin()
        keeper = self.gk.Gatekeeper(state, save, self.send, ax, self.change)
        keeper.run(self.board, list(prs), self.runs)
        skip = ("Started.", "*Axis board*")
        return [text for _, _, text in self.posts if not text.startswith(skip)]

    @property
    def update(self):
        """The channel update of the last run, or "" when there was none."""
        found = [text for _, ts, text in self.posts if text.startswith("*Axis board*") and not ts]
        assert len(found) <= 1
        return "".join(found)

    @property
    def started(self):
        return [args[1] for args in self.changes if args[0] == "assign"]

    def set(self, id_, **changes):
        next(c for c in self.board["cards"] if c["id"] == id_).update(changes)


@pytest.fixture
def world(gk, board):
    return World(gk, board)


def test_every_planned_build_card_gets_a_thread_once_in_step_order(world):
    world.set(B, title="Step 2.10 · Rows", status="blocked")
    world.board["cards"].insert(0, card("t_12345678", "Step 2.2 · Later"))
    posts = world.run()
    assert [A in posts[0], "t_12345678" in posts[1], B in posts[2]] == [True] * 3
    assert len(posts) == 3
    assert "3 new: Step 2.1, Step 2.2, Step 2.10" in world.update
    assert world.run() == []
    assert world.update == ""


def test_channel_update_follows_a_card_from_start_to_done(world):
    world.run()
    assert "Started Step 2.1 · Trades" in world.update
    world.set(A, status="blocked", assignee="axis")
    world.run(pull(5, A))
    assert "<https://x/5|PR #5> is open for Step 2.1 · Trades" in world.update
    world.run(pull(5, A, "MERGED"))
    assert "is merged for Step 2.1" in world.update
    assert ":white_check_mark: Done" in world.update  # the same run closes the card


def test_refused_channel_update_is_sent_on_the_next_run(gk, world):
    send = world.send

    def refuse_update(method, **payload):
        if payload["text"].startswith("*Axis board*"):
            raise gk.NotSent("rate limit")
        return send(method, **payload)

    world.send = refuse_update
    with pytest.raises(gk.NotSent):
        world.run()
    world.send = send
    world.set(A, assignee="axis")
    assert world.run() == []
    assert "2 new: Step 2.1, Step 2.2" in world.update
    assert "Started Step 2.1" in world.update


def test_held_card_asks_the_owner_once(world):
    world.set(A, body="1. Which <year>?\n\nStart: by hand, the owner answers first")
    posts = world.run()
    asked = [p for p in world.posts if "mention @hermes" in p[2]]
    assert [ts for _, ts, _ in asked] == [world.state["threads"][A]]
    assert "1. Which &lt;year&gt;?" in asked[0][2]
    flags = [t for t in posts if t.startswith(":warning:")]
    assert len(flags) == 1
    assert "will not start on its own: the owner answers first" in flags[0]
    assert world.run() == []
    assert world.started == []


@pytest.mark.parametrize(
    "changes", [{"status": "running"}, {"status": "todo"}, {"tenant": "owner"}]
)
def test_card_that_is_not_held_asks_nothing(world, changes):
    world.set(A, body="Start: by hand, a login", **changes)
    assert not any("own: a login" in t or "@hermes" in t for t in world.run())


def test_held_card_with_an_open_pr_asks_nothing(world):
    world.set(A, body="Start: by hand, a login")
    assert not any("own: a login" in t or "@hermes" in t for t in world.run(pull(5, A)))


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
    assert world.run(pull(5, A, "MERGED")) == []


def test_titles_are_escaped(world):
    assert "Rows &amp; &lt;types&gt;" in world.run()[1]


def test_closed_pr_and_reopened_card(world):
    world.run()
    assert world.run(pull(5, A, "CLOSED")) == ["<https://x/5|PR #5> was closed without merging."]
    world.set(A, status="done")
    world.run(pull(5, A, "CLOSED"))
    world.set(A, status="ready")
    assert "Reopened" in world.run(pull(5, A, "CLOSED"))[0]


def test_old_finished_cards_stay_quiet(world):
    world.set(A, status="done")
    world.set(B, status="done")
    assert world.run(pull(1, A, "MERGED"), pull(2, E, "MERGED")) == []


@pytest.mark.parametrize(
    ("changes", "pr", "expected"),
    [
        ({}, pull(5), "has no card"),
        ({}, pull(5, "t_99999999"), "has no card"),
        ({"status": "done"}, pull(5, A), "marked done, but"),
        ({}, pull(5, B), "still needs Step 2.1"),
        ({"assignee": "axis", "body": "Start: by hand, login"}, pull(5, A), "has an assignee"),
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
    assert len(world.run()) == 2


def test_dropped_connection_never_posts_twice(world):
    world.fail = TimeoutError()
    with pytest.raises(TimeoutError):
        world.run()
    world.fail = None
    assert not any(A in text for text in world.run())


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
        gk.check({}, None, None, None)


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


def test_ready_card_is_told_the_rules_then_assigned(world):
    world.run()
    assert [c[:2] for c in world.changes] == [("comment", A), ("assign", A)]
    assert f"Card: {A}" in world.changes[0][2]
    assert world.changes[1][2] == "axis"
    assert any("Started." in text and ts for _, ts, text in world.posts)
    world.run()  # the assignment did not stick: assign again without repeating the comment
    assert [c[0] for c in world.changes] == ["assign"]


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "todo"},
        {"status": "blocked"},
        {"tenant": "owner"},
        {"title": "No step number"},
        {"body": "Goal\n\nStart: by hand, the owner logs in"},
    ],
)
def test_cards_that_never_start_on_their_own(world, changes):
    world.set(A, **changes)
    world.run()
    assert world.started == []


def test_step_cards_never_start(world):
    world.board["needs"] = {}
    world.set(A, status="done")
    world.run()
    assert world.started == []


@pytest.mark.parametrize("state", ["OPEN", "MERGED"])
def test_card_that_already_has_a_pr_is_not_started(world, state):
    world.run(pull(5, A, state))
    assert world.started == []


@pytest.mark.parametrize("status", ["ready", "running"])
def test_one_card_is_worked_on_at_a_time(world, status):
    world.set(A, status=status, assignee="axis")
    world.set(B, status="ready")
    world.board["needs"] = {}
    world.run(pull(5, A))
    assert world.changes == []


@pytest.mark.parametrize("status", ["blocked", "review", "triage"])
@pytest.mark.parametrize("prs", [[pull(5, A)], []])
def test_card_waiting_for_the_owner_does_not_hold_the_others(world, status, prs):
    world.set(A, status=status, assignee="axis")
    world.set(B, status="ready")
    world.board["needs"] = {}
    world.run(*prs)
    assert world.started == [B]


def test_card_that_depends_on_an_unmerged_one_waits(world):
    world.set(A, status="blocked", assignee="axis")
    world.set(B, status="ready")
    world.run(pull(5, A))
    assert world.started == []


def test_unassigned_running_card_holds_the_queue(world):
    world.set(A, status="running")
    world.set(B, status="ready")
    world.run()
    assert world.started == []


def test_merge_closes_the_card_then_the_next_one_starts(world):
    world.set(A, status="blocked", assignee="axis")
    world.run(pull(5, A))
    assert world.changes == []
    world.run(pull(5, A, "MERGED"))
    assert world.changes == [("complete", A, "--summary", "PR 5: merged")]
    world.set(B, status="ready")
    world.run(pull(5, A, "MERGED"))
    assert world.started == [B]


@pytest.mark.parametrize("prs", [[pull(5, A, "MERGED"), pull(6, A)], [pull(5, A, "CLOSED")]])
def test_card_stays_open_without_a_finished_merge(world, prs):
    world.set(A, status="blocked", assignee="axis")
    world.run(*prs)
    assert world.changes == []


def test_running_card_is_not_closed_under_its_worker(world):
    world.set(A, status="running", assignee="axis")
    world.run(pull(5, A, "MERGED"))
    assert world.changes == []


@pytest.mark.parametrize("prs", [[], [pull(5, A)], [pull(5, A, "CLOSED")]])
def test_worker_cannot_skip_approval_by_marking_its_card_done(world, prs):
    world.set(A, status="done", assignee="axis")
    world.set(B, status="ready")
    assert any("marked done" in t for t in world.run(*prs))
    assert world.started == []


def test_dependency_with_an_open_pr_holds_the_next_card(world):
    world.set(A, status="done")
    world.set(B, status="ready")
    world.run(pull(5, A))
    assert world.started == []
    world.run(pull(5, A, "MERGED"))
    assert world.started == [B]


def test_stuck_card_asks_the_owner_once(world):
    world.set(A, status="blocked", assignee="axis")
    world.board["notes"][A] = "Which <file> is right?"
    assert any("needs you: Which &lt;file&gt; is right?" in t for t in world.run())
    assert world.run() == []


def test_failed_board_change_is_an_error(gk, monkeypatch):
    failed = gk.subprocess.CompletedProcess([], 1, "", "no such card")
    monkeypatch.setattr(gk.subprocess, "run", lambda *_a, **_k: failed)
    with pytest.raises(RuntimeError, match="no such card"):
        gk.kanban("assign", A, "axis")


def test_dry_run_changes_nothing(gk, board, monkeypatch, capsys):
    plugin = gk.load_plugin()
    monkeypatch.setattr(plugin, "load_prs", list)
    monkeypatch.setattr(gk, "load_plugin", lambda: plugin)
    monkeypatch.setattr(gk, "load_board", lambda: board)
    monkeypatch.setattr(gk, "load_runs", list)
    monkeypatch.setattr(gk, "kanban", None)
    monkeypatch.setattr(gk, "slack", None)
    gk.dry_run()
    assert f"[kanban assign] {A} axis" in capsys.readouterr().out
    assert not gk.STATE.exists()


def check_run(conclusion, status="completed", name="ci"):
    return {"workflowName": name, "status": status, "conclusion": conclusion, "url": "https://x/r"}


def test_failing_check_on_main_is_flagged_once_and_again_after_a_fix(world):
    world.run()
    world.runs = [check_run("failure"), check_run("success")]
    assert "`ci` check is failing on main" in world.run()[0]
    assert world.run() == []
    world.runs.insert(0, check_run("success"))
    assert world.run() == []
    world.runs.insert(0, check_run("failure"))
    assert len(world.run()) == 1


def test_unfinished_and_cancelled_runs_do_not_hide_a_failure(world):
    world.run()
    world.runs = [check_run("", "in_progress"), check_run("cancelled"), check_run("failure")]
    assert len(world.run()) == 1


def test_each_workflow_is_judged_on_its_own(world):
    world.run()
    world.runs = [check_run("success"), check_run("failure", name="audit"), check_run("failure")]
    posts = world.run()
    assert len(posts) == 1
    assert "`audit`" in posts[0]

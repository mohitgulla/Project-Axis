"""Keep the project-axis board, its PRs and Slack in step. Runs as a no-agent Hermes cron job.

- Opens one Slack thread per build card, once the card is ready or has an open PR.
- Posts in that thread when a PR opens, merges or closes, and marks the thread when the card is done.
- Flags broken board rules in the channel, once each.

It never changes the board or GitHub. `--dry-run` prints the posts and sends and saves nothing.
Rules and install steps: docs/STATUS_COMMAND.md.
"""

from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERMES = Path.home() / ".hermes"
DB = HERMES / "kanban/boards/project-axis/kanban.db"
CHANNEL = "C0CV89Q5F39"  # #project-axis
# The repo and the axis profile both keep scripts/ next to plugins/.
PLUGIN = Path(__file__).resolve().parent.parent / "plugins/axis-status/__init__.py"
STATE = Path(__file__).resolve().parent / "state/axis_board_gatekeeper.json"
STARTED = ("ready", "running", "review")
ALERT_AFTER = 5  # failed runs in a row before the channel hears about it
SENDING = "sending"


class NotSent(RuntimeError):
    """Slack refused the message, so trying again is safe."""


def load_plugin():
    spec = importlib.util.spec_from_file_location("axis_status", PLUGIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_board() -> dict:
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        cards = conn.execute(
            "SELECT id, title, status, tenant, assignee FROM tasks "
            "WHERE status != 'archived' ORDER BY priority DESC, title"
        ).fetchall()
        needs: dict[str, list[str]] = {}
        for row in conn.execute("SELECT parent_id, child_id FROM task_links"):
            needs.setdefault(row["child_id"], []).append(row["parent_id"])
    finally:
        conn.close()
    return {"cards": [dict(c) for c in cards], "needs": needs}


def slack(method: str, **payload) -> str:
    """Call Slack and return the message id. NotSent means Slack did not accept it."""
    lines = (HERMES / ".env").read_text().splitlines()
    token = next(x.split("=", 1)[1] for x in lines if x.startswith("SLACK_BOT_TOKEN="))
    request = urllib.request.Request(
        f"https://slack.com/api/{method}",
        data=json.dumps({"channel": CHANNEL, **payload}).encode(),
        headers={
            "Authorization": f"Bearer {token.strip().strip(chr(34) + chr(39))}",
            "Content-Type": "application/json; charset=utf-8",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise NotSent("Slack rate limit") from None
        raise
    if not body.get("ok"):
        raise NotSent(f"Slack: {body.get('error')}")
    return body["ts"]


def escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def pr_link(pr: dict) -> str:
    return f"<{pr['url']}|PR #{pr['number']}>"


def find_problems(board: dict, prs: list[dict], ax) -> dict[str, str]:
    """Broken board rules, as {key: message}."""
    problems = {}
    by_id = {c["id"]: c for c in board["cards"]}
    for card in board["cards"]:
        if card["assignee"] and card["status"] != "done":
            problems[f"assignee:{card['id']}"] = (
                f"`{card['id']}` {escape(card['title'])} has an assignee, so Hermes can start an "
                "agent on it. Axis cards stay unassigned."
            )
    for pr in prs:
        if pr["state"] != "OPEN":
            continue
        cards = [by_id[i] for i in sorted(ax._card_ids(pr)) if i in by_id]
        if not cards:
            problems[f"no-card:{pr['number']}"] = (
                f"{pr_link(pr)} has no card. Add `Card: <id>` to its description."
            )
        for card in cards:
            key, name = f"{pr['number']}:{card['id']}", escape(card["title"])
            if card["status"] == "done":
                problems[f"done-early:{key}"] = f"{name} is marked done, but {pr_link(pr)} is open."
            children = ax._children(card, board)
            needs = [c for c in ax._open_needs(card, board) if c not in children]
            if needs:
                waiting = ", ".join(escape(ax._short(c)) for c in needs)
                problems[f"early:{key}"] = (
                    f"{pr_link(pr)} is for {name}, which still needs {waiting}. "
                    "Merge it after those are done."
                )
    return problems


class Gatekeeper:
    def __init__(self, state: dict, save, send, ax):
        self.state, self.save, self.send, self.ax = state, save, send, ax
        for name in ("threads", "sent", "flags"):
            state.setdefault(name, {})

    def once(self, group: str, key: str, method: str, **payload) -> None:
        """Send a message once.

        The entry is saved before sending. If the connection drops, Slack may already have the
        message, so the entry stays and the message is not sent again.
        """
        entries = self.state[group]
        if key in entries:
            return
        entries[key] = SENDING
        self.save(self.state)
        try:
            entries[key] = self.send(method, **payload)
        except NotSent:
            del entries[key]
            self.save(self.state)
            raise
        self.save(self.state)

    def run(self, board: dict, prs: list[dict]) -> None:
        for card in board["cards"]:
            if card["tenant"] != self.ax.OWNER and not self.ax._children(card, board):
                mine = [p for p in prs if card["id"] in self.ax._card_ids(p)]
                self.card(card, sorted(mine, key=lambda p: p["number"]))
        problems = find_problems(board, prs, self.ax)
        for key in [k for k in self.state["flags"] if k not in problems]:
            del self.state["flags"][key]  # fixed, so flag it again if it comes back
        for key, text in problems.items():
            self.once("flags", key, "chat.postMessage", text=f":warning: {text}")
        self.save(self.state)

    def card(self, card: dict, prs: list[dict]) -> None:
        id_, threads = card["id"], self.state["threads"]
        name = f"`{id_}` *{escape(card['title'])}*"
        is_open = any(p["state"] == "OPEN" for p in prs)
        if id_ not in threads and (card["status"] in STARTED or is_open):
            text = f":ticket: {name}\n_Thread for this card and its PRs._"
            self.once("threads", id_, "chat.postMessage", text=text)
        ts = threads.get(id_)
        if ts in (None, SENDING):
            return
        for pr in prs:
            if pr["state"] == "OPEN":
                text = f"{pr_link(pr)} is open: {escape(pr['title'])}"
            elif pr["state"] == "MERGED":
                text = f"{pr_link(pr)} is merged."
                if card["status"] != "done":
                    text += " The card stays open until its work is checked."
            else:
                text = f"{pr_link(pr)} was closed without merging."
            key = f"{id_}:{pr['number']}:{pr['state']}"
            self.once("sent", key, "chat.postMessage", thread_ts=ts, text=text)
        self.mark(id_, ts, name, card["status"] == "done" and not is_open, prs)

    def mark(self, id_: str, ts: str, name: str, closed: bool, prs: list[dict]) -> None:
        """Edit the thread's first message when the card closes or reopens. Repeats are harmless."""
        marks = self.state.setdefault("closed", [])
        if closed == (id_ in marks):
            return
        if closed:
            merged = ", ".join(pr_link(p) for p in prs if p["state"] == "MERGED")
            text = f":white_check_mark: {name}{f' · merged {merged}' if merged else ''}"
        else:
            text = f":ticket: {name}\n_Reopened._"
        self.send("chat.update", ts=ts, text=text)
        marks.append(id_) if closed else marks.remove(id_)
        self.save(self.state)


def load_state() -> dict:
    """An unreadable file is an error: starting again would repeat every post."""
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save_state(state: dict) -> None:
    temp = STATE.with_suffix(".tmp")
    temp.write_text(json.dumps(state, indent=2, sort_keys=True))
    os.replace(temp, STATE)


def check(state: dict, save, send) -> None:
    ax = load_plugin()
    prs = ax.load_prs()
    if prs is None:
        raise RuntimeError("could not read GitHub")
    Gatekeeper(state, save, send, ax).run(load_board(), prs)


def dry_run() -> None:
    def show(method: str, **payload) -> str:
        print(f"[{method}{' in thread' if 'thread_ts' in payload else ''}] {payload['text']}\n")
        return "dry-run"

    check(load_state(), lambda _state: None, show)


def main() -> int:
    """Hermes posts stdout to the channel, so print only when a failure needs attention."""
    STATE.parent.mkdir(mode=0o700, exist_ok=True)
    with STATE.with_suffix(".lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        state = load_state()
        try:
            check(state, save_state, slack)
        except Exception as exc:  # noqa: BLE001 (any failure is counted, then reported once)
            state["failures"] = state.get("failures", 0) + 1
            save_state(state)
            print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
            if state["failures"] == ALERT_AFTER:
                print(f"Axis board gatekeeper failed {ALERT_AFTER} times in a row: {exc}")
            return 0
        if state.pop("failures", 0):
            save_state(state)
    return 0


if __name__ == "__main__":
    sys.exit(dry_run() if "--dry-run" in sys.argv else main())

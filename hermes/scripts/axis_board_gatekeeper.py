"""Keep the project-axis board, its PRs and Slack in step. Runs as a no-agent Hermes cron job.

- Opens one Slack thread per unfinished build card, as soon as the card is on the board.
- Posts in that thread when a PR opens, merges or closes, and marks it when the card is done.
- Starts the next build card when no other is being worked on, even while PRs wait for approval.
- Closes a card it started once the owner has merged its PR.
- Asks the owner once when a ready card is held for him (`Start: by hand`).
- Sums up what changed in one channel message per run.
- Flags broken board rules, stuck cards and failing checks on main in the channel, once each.

It never merges a PR. `--dry-run` prints what it would do and sends, changes and saves nothing.
Rules and install steps: docs/STATUS_COMMAND.md.
"""

from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERMES = Path.home() / ".hermes"
DB = HERMES / "kanban/boards/project-axis/kanban.db"
CHANNEL = "C0CV89Q5F39"  # #project-axis
# The repo and the axis profile both keep scripts/ next to plugins/.
PLUGIN = Path(__file__).resolve().parent.parent / "plugins/axis-status/__init__.py"
STATE = Path(__file__).resolve().parent / "state/axis_board_gatekeeper.json"
ALERT_AFTER = 5  # failed runs in a row before the channel hears about it
SENDING = "sending"
# Hermes starts an agent on a ready card once this profile is its assignee.
WORKER = "axis"
REPO = "mohitgulla/Project-Axis"
MAX_BODY = 3000  # characters of a card quoted in its thread
PAUSE_S = 1  # Slack accepts about one message a second per channel
INSTRUCTIONS = """How to work on this card. These rules replace the general advice on finishing \
a card.
- Work in a fresh clone inside your workspace: `gh repo clone mohitgulla/Project-Axis`, then \
`git config core.hooksPath .githooks`. Do not work in ~/GitHub/Project-Axis.
- Follow AGENTS.md and docs/PLAN.md. `uv` is in ~/.hermes/tools/uv-*/.
- Use branch `feat/{id}-<name>`. Open one PR that ends with `Card: {id}`. Never merge it.
- When the PR is open and its checks pass, call `kanban_block` with the reason \
"waiting for the owner to merge PR <number>". Do not call `kanban_complete` or \
`kanban_request_review`: the card closes by itself after the merge.
- If you need a decision or an action from the owner, call `kanban_block` with the question.
- Never put figures, tickers or account numbers in a comment, a reason or the PR."""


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
            "SELECT id, title, body, status, tenant, assignee, last_failure_error AS error "
            "FROM tasks "
            "WHERE status != 'archived' ORDER BY priority DESC, title"
        ).fetchall()
        needs: dict[str, list[str]] = {}
        for row in conn.execute("SELECT parent_id, child_id FROM task_links"):
            needs.setdefault(row["child_id"], []).append(row["parent_id"])
        notes = dict(conn.execute("SELECT task_id, body FROM task_comments ORDER BY id").fetchall())
    finally:
        conn.close()
    return {"cards": [dict(c) for c in cards], "needs": needs, "notes": notes}


def load_runs() -> list[dict]:
    """The latest check runs on main, newest first."""
    fields = "workflowName,status,conclusion,url"
    command = ["gh", "run", "list", "--repo", REPO, "--branch", "main", "--limit", "50"]
    done = subprocess.run(
        [*command, "--json", fields], check=False, capture_output=True, text=True, timeout=60
    )
    if done.returncode:
        raise RuntimeError("could not read the check runs from GitHub")
    return json.loads(done.stdout)


def find_failing_checks(runs: list[dict]) -> dict[str, str]:
    """One problem for each workflow whose newest finished run on main did not pass."""
    newest: dict[str, dict] = {}
    for run in runs:
        if run["status"] == "completed" and run["conclusion"] not in ("cancelled", "skipped"):
            newest.setdefault(run["workflowName"], run)
    return {
        f"main:{name}": f"The `{escape(name)}` check is failing on main: "
        f"<{run['url']}|latest run>. Fix it before merging anything else."
        for name, run in newest.items()
        if run["conclusion"] != "success"
    }


def kanban(*args: str) -> None:
    """Change the board through the Hermes CLI."""
    command = ["hermes", "kanban", "--board", "project-axis", *args]
    done = subprocess.run(command, check=False, capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise RuntimeError(f"kanban {args[0]} {args[1]}: {done.stderr.strip()[:200]}")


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
    time.sleep(PAUSE_S)
    return body["ts"]


def escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def pr_link(pr: dict) -> str:
    return f"<{pr['url']}|PR #{pr['number']}>"


def prs_of(card: dict, prs: list[dict], ax, state: str) -> list[dict]:
    return [p for p in prs if p["state"] == state and card["id"] in ax._card_ids(p)]


def is_automatic(card: dict, board: dict, ax) -> bool:
    """A build card the gatekeeper may start: not a ticket, a step or marked `Start: by hand`."""
    return (
        card["tenant"] != ax.OWNER
        and bool(ax._step(card))
        and not ax._children(card, board)
        and not ax.BY_HAND.search(card["body"] or "")
    )


def is_merged(card: dict, prs: list[dict], ax) -> bool:
    return bool(prs_of(card, prs, ax, "MERGED")) and not prs_of(card, prs, ax, "OPEN")


def next_card(board: dict, prs: list[dict], ax) -> dict | None:
    """The card to start now, or None.

    One card is worked on at a time. A card waiting for approval or an answer does not hold the
    others, but a card that depends on it waits for the merge. A worker that marks its card done
    without a PR stops the queue.
    """
    for card in board["cards"]:
        if card["status"] == "running" and card["tenant"] != ax.OWNER:
            return None
        if card["assignee"] and card["status"] == "ready":
            return None  # Hermes is about to start it
        has_pr = any(prs_of(card, prs, ax, state) for state in ("OPEN", "MERGED"))
        if card["assignee"] and card["status"] == "done" and not has_pr:
            return None
    by_id = {c["id"]: c for c in board["cards"]}
    for card in board["cards"]:
        needs = [by_id[i] for i in board["needs"].get(card["id"], []) if i in by_id]
        if (
            card["status"] == "ready"
            and is_automatic(card, board, ax)
            and not any(prs_of(card, prs, ax, state) for state in ("OPEN", "MERGED"))
            and all(n["status"] == "done" and not prs_of(n, prs, ax, "OPEN") for n in needs)
        ):
            return card
    return None


def is_held(card: dict, board: dict, prs: list[dict], ax) -> bool:
    """A build card that could start now but is marked `Start: by hand`, with no open PR."""
    return (
        card["tenant"] != ax.OWNER
        and card["status"] == "ready"
        and bool(ax.held_reason(card, board))
        and not ax._open_needs(card, board)
        and not prs_of(card, prs, ax, "OPEN")
    )


def find_problems(board: dict, prs: list[dict], ax) -> dict[str, str]:
    """Broken board rules, as {key: message}."""
    problems = {}
    by_id = {c["id"]: c for c in board["cards"]}
    for card in board["cards"]:
        id_, name = card["id"], f"`{card['id']}` {escape(card['title'])}"
        if is_held(card, board, prs, ax):
            why = escape(ax.held_reason(card, board)[:500])
            problems[f"held:{id_}"] = f"{name} is ready but will not start on its own: {why}"
        if not card["assignee"]:
            continue
        if card["status"] != "done" and not is_automatic(card, board, ax):
            problems[f"assignee:{id_}"] = (
                f"{name} has an assignee, so Hermes can start an agent on it. "
                "It is not a card that starts on its own."
            )
        elif card["status"] == "done" and not any(
            prs_of(card, prs, ax, state) for state in ("OPEN", "MERGED")
        ):
            problems[f"no-merge:{id_}"] = (
                f"{name} is marked done without a merged PR, so no new card starts. "
                "Reopen it, or remove its assignee to accept it."
            )
        elif card["status"] in ("blocked", "triage") and not any(
            prs_of(card, prs, ax, state) for state in ("OPEN", "MERGED")
        ):
            why = card["error"] or board["notes"].get(id_) or "no reason recorded"
            problems[f"stuck:{id_}"] = f"{name} stopped and needs you: {escape(why[:500])}"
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
    def __init__(self, state: dict, save, send, ax, change):
        self.state, self.save, self.send, self.ax = state, save, send, ax
        self.change = change  # runs one `hermes kanban` command
        for name in ("threads", "sent", "flags"):
            state.setdefault(name, {})
        state.setdefault("news", [])  # kept until sent, so a failed run loses nothing

    def once(self, group: str, key: str, method: str, news: str = "", **payload) -> None:
        """Send a message once. `news` is its line in the channel update.

        The entry is saved before sending. If the connection drops, Slack may already have the
        message, so the entry stays and the message is not sent again.
        """
        entries = self.state[group]
        if key in entries:
            return
        entries[key] = SENDING
        if news:
            self.state["news"].append(news)
        self.save(self.state)
        try:
            entries[key] = self.send(method, **payload)
        except NotSent:
            del entries[key]
            if news:
                self.state["news"].remove(news)
            self.save(self.state)
            raise
        self.save(self.state)

    def run(self, board: dict, prs: list[dict], runs: list[dict]) -> None:
        self.finish_merged(board, prs)
        for card in sorted(board["cards"], key=self.ax.step_order):
            if card["tenant"] != self.ax.OWNER and not self.ax._children(card, board):
                mine = [p for p in prs if card["id"] in self.ax._card_ids(p)]
                self.card(card, sorted(mine, key=lambda p: p["number"]))
                if is_held(card, board, prs, self.ax) and not mine:
                    self.ask(card, board)
        problems = find_problems(board, prs, self.ax) | find_failing_checks(runs)
        for key in [k for k in self.state["flags"] if k not in problems]:
            del self.state["flags"][key]  # fixed, so flag it again if it comes back
        for key, text in problems.items():
            self.once("flags", key, "chat.postMessage", text=f":warning: {text}")
        self.save(self.state)
        if card := next_card(board, prs, self.ax):
            self.start(card)
        self.tell()

    def tell(self) -> None:
        """Post what changed as one channel message."""
        if not (news := self.state["news"]):
            return
        added = [line[1:] for line in news if line.startswith("+")]
        lines = [f"• {line}" for line in news if not line.startswith("+")]
        if added:
            lines.insert(0, f"• {len(added)} new: {', '.join(added)}")
        self.state["news"] = []
        self.save(self.state)
        try:
            self.send("chat.postMessage", text="*Axis board*\n" + "\n".join(lines))
        except NotSent:
            self.state["news"] = news
            self.save(self.state)
            raise

    def ask(self, card: dict, board: dict) -> None:
        """Put a held card's text in its thread, so the owner can answer there."""
        ts = self.state["threads"].get(card["id"])
        if ts in (None, SENDING):
            return
        text = (
            f"This card is ready but held: {escape(self.ax.held_reason(card, board)[:500])}\n"
            f"Reply here and mention @hermes.\n\n{escape((card['body'] or '')[:MAX_BODY])}"
        )
        self.once("sent", f"{card['id']}:held", "chat.postMessage", thread_ts=ts, text=text)

    def finish_merged(self, board: dict, prs: list[dict]) -> None:
        """Close started cards whose PR the owner has merged. A running worker ends first."""
        for card in board["cards"]:
            if (
                card["assignee"]
                and card["status"] in ("ready", "blocked", "review")
                and is_automatic(card, board, self.ax)
                and is_merged(card, prs, self.ax)
            ):
                merged = prs_of(card, prs, self.ax, "MERGED")
                numbers = ", ".join(str(p["number"]) for p in merged)
                self.change("complete", card["id"], "--summary", f"PR {numbers}: merged")
                card["status"] = "done"

    def start(self, card: dict) -> None:
        """Assign the card, which makes Hermes start an agent on it."""
        id_, told = card["id"], self.state.setdefault("told", [])
        if id_ not in told:
            self.change("comment", id_, INSTRUCTIONS.format(id=id_))
            told.append(id_)
            self.save(self.state)
        self.change("assign", id_, WORKER)
        ts = self.state["threads"].get(id_)
        if ts not in (None, SENDING):
            text = "Started. Cards that depend on this one wait until you merge its PR."
            news = f":arrow_forward: Started {escape(card['title'])}"
            key = f"{id_}:started"
            self.once("sent", key, "chat.postMessage", news, thread_ts=ts, text=text)

    def card(self, card: dict, prs: list[dict]) -> None:
        id_, threads = card["id"], self.state["threads"]
        name = f"`{id_}` *{escape(card['title'])}*"
        is_open = any(p["state"] == "OPEN" for p in prs)
        if id_ not in threads and (card["status"] != "done" or is_open):
            text = f":ticket: {name}\n_Thread for this card and its PRs._"
            news = f"+{escape(self.ax._short(card))}"
            self.once("threads", id_, "chat.postMessage", news, text=text)
        ts = threads.get(id_)
        if ts in (None, SENDING):
            return
        for pr in prs:
            title = escape(card["title"])
            if pr["state"] == "OPEN":
                text = f"{pr_link(pr)} is open: {escape(pr['title'])}"
                news = f":eyes: {pr_link(pr)} is open for {title}"
            elif pr["state"] == "MERGED":
                text = f"{pr_link(pr)} is merged."
                news = f":twisted_rightwards_arrows: {pr_link(pr)} is merged for {title}"
                if card["status"] != "done":
                    text += " The card stays open until its work is checked."
            else:
                text = f"{pr_link(pr)} was closed without merging."
                news = f"{pr_link(pr)} was closed without merging, for {title}"
            key = f"{id_}:{pr['number']}:{pr['state']}"
            self.once("sent", key, "chat.postMessage", news, thread_ts=ts, text=text)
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
        what = ":white_check_mark: Done" if closed else ":ticket: Reopened"
        self.state["news"].append(f"{what}: {name}")
        self.save(self.state)


def load_state() -> dict:
    """An unreadable file is an error: starting again would repeat every post."""
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save_state(state: dict) -> None:
    temp = STATE.with_suffix(".tmp")
    temp.write_text(json.dumps(state, indent=2, sort_keys=True))
    os.replace(temp, STATE)


def check(state: dict, save, send, change) -> None:
    ax = load_plugin()
    prs = ax.load_prs()
    if prs is None:
        raise RuntimeError("could not read GitHub")
    Gatekeeper(state, save, send, ax, change).run(load_board(), prs, load_runs())


def dry_run() -> None:
    def show(method: str, **payload) -> str:
        print(f"[{method}{' in thread' if 'thread_ts' in payload else ''}] {payload['text']}\n")
        return "dry-run"

    def show_change(*args: str) -> None:
        print(f"[kanban {args[0]}] {' '.join(args[1:])}\n")

    check(load_state(), lambda _state: None, show, show_change)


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
            check(state, save_state, slack, kanban)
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

# ruff: noqa: N999 (Hermes plugin folders use hyphens)
"""!axis: read-only status for Project Axis.

    !axis            build progress, open PRs, what is next, open tickets
    !axis all        also list every step with its cards and their PRs
    !axis <id|step>  one step or card, for example `!axis 2` or `!axis 2.1`

Every row is a card on the `project-axis` board. PRs come from GitHub. The vault adds the
topic of each open tax item and who settles it; never the detail or a figure.

Install in the `axis` profile, not the default one. See docs/STATUS_COMMAND.md.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import sys
import time
from pathlib import Path

logger = logging.getLogger(__name__)

BOARD = "project-axis"
OWNER = "owner"  # tenant on tickets that are not build work
REPO = Path(os.environ.get("AXIS_REPO_DIR", str(Path.home() / "GitHub" / "Project-Axis")))
VAULT = Path.home() / "Axis-Vault"
THREADS = Path(__file__).parents[2] / "scripts/state/axis_board_gatekeeper.json"
SLACK_URL = "https://arc-4174.slack.com/archives/C0CV89Q5F39"  # #project-axis
TIMEOUT_S = 12
MAX_NEXT = 6
MAX_RECENT = 5
CARD_ID = re.compile(r"\bt_[0-9a-f]{8}")
CARD_LINE = re.compile(r"^\s*cards?:(.*)$", re.IGNORECASE | re.MULTILINE)
STEP = re.compile(r"Step (\d+(?:\.\d+)?) · ")
BY_HAND = re.compile(r"^Start: by hand\b[,:]?[ \t]*(.*)$", re.IGNORECASE | re.MULTILINE)
TAX = re.compile(r"Tax (\d{4}) #(\w+) · ")
COMMAND = re.compile(r"^(?:\s*<@[A-Z0-9]+>)*\s*!axis(?=\s|$)(.*)$", re.IGNORECASE | re.DOTALL)


def load_board() -> dict:
    from hermes_cli.kanban_db_connect import connect_closing

    with connect_closing(board=BOARD) as conn:
        cards = [
            dict(row)
            for row in conn.execute(
                "SELECT id, title, body, status, priority, tenant, completed_at FROM tasks "
                "WHERE status != 'archived' ORDER BY priority DESC, title"
            )
        ]
        needs: dict[str, list[str]] = {}
        for row in conn.execute("SELECT parent_id, child_id FROM task_links"):
            needs.setdefault(row["child_id"], []).append(row["parent_id"])
        notes = {
            row["task_id"]: row["body"]
            for row in conn.execute("SELECT task_id, body FROM task_comments ORDER BY id")
        }
    return {"cards": cards, "needs": needs, "notes": notes, "threads": load_threads()}


def load_threads() -> dict[str, str]:
    """Card id to Slack thread, saved by the board gatekeeper. Empty when it is not running."""
    try:
        threads = json.loads(THREADS.read_text())["threads"]
        return {i: ts for i, ts in threads.items() if re.fullmatch(r"\d+\.\d+", ts)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def load_prs() -> list[dict] | None:
    """Every PR, newest first, or None when GitHub could not be read."""
    fields = "number,title,url,headRefName,isDraft,state,body"
    try:
        out = subprocess.run(
            ["gh", "pr", "list", "--state", "all", "--limit", "500", "--json", fields],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=True,
        )
        return json.loads(out.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        logger.warning("axis-status: PR list failed: %s", type(exc).__name__)
        return None


def load_items() -> list[dict] | None:
    """Open tax items, or None when the vault could not be read."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV"))}
    env.update(PYTHONPATH=str(REPO), PYTHONDONTWRITEBYTECODE="1")
    env.setdefault("AXIS_DATA_DIR", str(VAULT))
    try:
        out = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("open_items.py"))],
            cwd=REPO,
            env=env,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=True,
        )
        return json.loads(out.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        logger.warning("axis-status: open items failed: %s", type(exc).__name__)
        return None


def _open_needs(card: dict, board: dict) -> list[dict]:
    by_id = {c["id"]: c for c in board["cards"]}
    parents = [by_id[p] for p in board["needs"].get(card["id"], []) if p in by_id]
    return [p for p in parents if p["status"] != "done"]


def _short(card: dict) -> str:
    return card["title"].split(" · ")[0]


def _step(card: dict) -> str:
    """ "2.1" for "Step 2.1 · Import", or "" for a card that is not a build step."""
    match = STEP.match(card["title"])
    return match[1] if match else ""


def step_order(card: dict) -> tuple:
    """Sorts 2.2 before 2.10 before 10.1, with cards that have no step number last."""
    step = _step(card)
    return (not step, [int(n) for n in step.split(".") if n], card["title"])


def held_reason(card: dict, board: dict) -> str:
    """Why a card marked `Start: by hand` is waiting: its latest note, or the reason on it."""
    match = BY_HAND.search(card["body"] or "")
    if not match:
        return ""
    return board["notes"].get(card["id"]) or match[1].strip() or "no reason recorded"


def _children(card: dict, board: dict) -> list[dict]:
    step = _step(card)
    return [c for c in board["cards"] if step and _step(c).startswith(f"{step}.")]


def _card_ids(pr: dict) -> set[str]:
    """Cards named on the PR's `Card:` line or in its branch name."""
    lines = CARD_LINE.findall(pr.get("body") or "")
    return set(CARD_ID.findall(" ".join([pr["headRefName"], *lines])))


def _linked(card: dict, prs: list[dict] | None) -> str:
    """Links to the card's PRs, oldest first. PRs closed without a merge are left out."""
    found = [p for p in prs or [] if p["state"] != "CLOSED" and card["id"] in _card_ids(p)]
    links = [
        f"[PR #{p['number']}]({p['url']}) {p['state'].lower()}"
        for p in sorted(found, key=lambda p: p["number"])
    ]
    return f" · {', '.join(links)}" if links else ""


def _name(card: dict, board: dict) -> str:
    """The title, linked to the card's Slack thread when it has one."""
    ts = board.get("threads", {}).get(card["id"])
    link = f"{SLACK_URL}/p{ts.replace('.', '')}" if ts else ""
    return f"[{card['title']}]({link})" if link else card["title"]


def _line(card: dict, board: dict, prs: list[dict] | None = None) -> str:
    return f"• `{card['id']}` {_name(card, board)}{_linked(card, prs)}"


def _pr_line(pr: dict, board: dict) -> str:
    cards = [_name(c, board) for c in board["cards"] if c["id"] in _card_ids(pr)]
    return f"• [PR #{pr['number']}]({pr['url']}) {', '.join(cards) or pr['title'] + ' (no card)'}"


def _ago(then: int | None, now: float) -> str:
    minutes = int(max(0, now - int(then or now)) // 60)
    if minutes < 60:
        return f"{minutes}m ago"
    return f"{minutes // 60}h ago" if minutes < 1440 else f"{minutes // 1440}d ago"


def _tax_key(card: dict) -> tuple[str, str] | None:
    match = TAX.match(card["title"])
    return (match[1], match[2]) if match else None


def _ticket_line(card: dict, board: dict, items: dict[tuple[str, str], dict]) -> str:
    """An owner or tax ticket, who or what it is waiting on and the build cards it holds up."""
    item = items.get(_tax_key(card))
    name = f"{card['title'].split(' · ')[0]} · {item['topic']}" if item else card["title"]
    waits = [_short(c) for c in _open_needs(card, board)]
    why = board["notes"].get(card["id"]) or (item["settled_by"] if item else "")
    if waits:
        who = ", ".join(waits)
    elif card["status"] == "blocked":
        who = why or "something not recorded"
    else:
        more = re.sub(rf"^{OWNER}\b\s*", "", why)
        who = f"you: {more}" if more else "you"
    held = [
        _short(c)
        for c in board["cards"]
        if "." in _step(c)
        and c["status"] != "done"
        and card["id"] in board["needs"].get(c["id"], [])
    ]
    holds = f" · holds up {', '.join(held)}" if held else ""
    return f"• `{card['id']}` {name}\n    ↳ waiting on {who}{holds}"


def _tax_mismatches(tickets: list[dict], items: dict[tuple[str, str], dict]) -> list[str]:
    """Where the board and the vault's open items disagree."""
    keys = {_tax_key(c) for c in tickets}
    rows = [
        f"• Tax {y} #{i} is open in the vault but has no open ticket"
        for y, i in items
        if (y, i) not in keys
    ]
    return rows + [
        f"• `{c['id']}` {_short(c)} is settled in the vault; close the ticket"
        for c in tickets
        if _tax_key(c) and _tax_key(c) not in items
    ]


def _tree_line(card: dict, board: dict, prs: list[dict] | None) -> str:
    needs = _open_needs(card, board)
    if card["status"] == "done":
        state = "done"
    elif card["status"] == "blocked":
        state = "blocked"
    elif needs:
        state = f"needs {', '.join(_short(c) for c in needs)}"
    else:
        state = card["status"]
    return f"{_line(card, board, prs)} · {state}"


def render(
    board: dict, prs: list[dict] | None, items: list[dict] | None, show_all: bool = False
) -> str:
    build = [c for c in board["cards"] if c["tenant"] != OWNER]
    cards = [c for c in build if not _children(c, board)]
    done = [c for c in cards if c["status"] == "done"]
    left = [c for c in cards if c["status"] != "done"]
    open_prs = [p for p in prs or [] if p["state"] == "OPEN"]
    to_review = [p for p in open_prs if not p.get("isDraft")]
    in_review = {i for p in to_review for i in _card_ids(p)}
    drafted = {i for p in open_prs for i in _card_ids(p)} - in_review
    review = [c for c in left if c["id"] in in_review or c["status"] == "review"]
    active = [
        c for c in left if c not in review and (c["status"] == "running" or c["id"] in drafted)
    ]
    rest = [c for c in left if c not in review and c not in active]
    blocked = [c for c in rest if c["status"] == "blocked"]
    startable = [c for c in rest if c not in blocked and not _open_needs(c, board)]
    held = [c for c in startable if held_reason(c, board)]
    ready = [c for c in startable if c not in held]
    waiting = len(rest) - len(blocked) - len(startable)

    tickets = [c for c in board["cards"] if c["tenant"] == OWNER and c["status"] != "done"]
    yours = [c for c in tickets if c["status"] != "blocked" and not _open_needs(c, board)]
    others = [c for c in tickets if c not in yours]
    open_items = {(i["year"], i["id"]): i for i in items or []}

    percent = round(100 * len(done) / len(cards)) if cards else 0
    bar = round(percent / 10)
    counts = [
        (len(active), "in progress"),
        (len(review), "in review"),
        (len(blocked), "blocked"),
        (len(held), "held"),
        (len(ready), "ready"),
        (waiting, "waiting"),
    ]
    lines = [
        f"**Project Axis — board `{BOARD}`**",
        f"{'█' * bar}{'░' * (10 - bar)} "
        + " · ".join(
            [f"{len(done)}/{len(cards)} build cards done ({percent}%)"]
            + [f"{n} {label}" for n, label in counts if n]
        ),
    ]
    if tickets:
        lines.append(f"Tickets: {len(yours)} waiting on you · {len(others)} on others")

    def section(title: str, rows: list[str]) -> None:
        if rows:
            lines.extend(["", f"**{title}**", *rows])

    section("🟢 In progress", [_line(c, board, prs) for c in active])
    rows = [_pr_line(p, board) for p in to_review]
    rows += [_line(c, board) for c in review if c["id"] not in in_review]
    section("👀 Awaiting your review", ["• Could not read GitHub."] if prs is None else rows)
    section(
        "⛔ Build blocked",
        [
            f"{_line(c, board)}\n    ↳ {board['notes'].get(c['id'], 'no reason recorded')}"
            for c in blocked
        ],
    )
    section(
        "✋ Held: will not start on its own",
        [f"{_line(c, board, prs)}\n    ↳ {held_reason(c, board)}" for c in held],
    )
    rows = [_line(c, board) for c in ready[:MAX_NEXT]]
    if len(ready) > MAX_NEXT:
        rows.append(f"…and {len(ready) - MAX_NEXT} more")
    section("⏭️ Up next", rows)
    section("🎫 Open tickets", [_ticket_line(c, board, open_items) for c in yours + others])
    if items is None:
        section("⚠️ Tax items", ["• Could not read the vault, so tax topics are missing."])
    else:
        section("⚠️ Board and vault disagree", _tax_mismatches(tickets, open_items))
    now = time.time()
    recent = sorted(done, key=lambda c: int(c.get("completed_at") or 0), reverse=True)
    section(
        "✅ Recently done",
        [f"• {_name(c, board)} — {_ago(c['completed_at'], now)}" for c in recent[:MAX_RECENT]],
    )
    if show_all:
        for step in (c for c in build if "." not in _step(c)):
            rows = [_tree_line(c, board, prs) for c in _children(step, board)]
            section(f"{step['title']}{_linked(step, prs)}", rows or [f"• {step['status']}"])
    else:
        lines += ["", "`!axis all` for every build card · `!axis <id>` for one"]
    return "\n".join(lines)


def render_card(board: dict, prs: list[dict] | None, key: str) -> str:
    key = key.lower()
    wanted = key.removeprefix("step").strip()
    card = next((c for c in board["cards"] if c["id"] == key or _step(c) == wanted), None)
    if card is None:
        return "No such step or card. Try `!axis all`."
    children = _children(card, board)
    lines = [f"**{_name(card, board)}**{_linked(card, prs)}", f"`{card['id']}`, {card['status']}"]
    if prs is None:
        lines.append("Could not read GitHub, so PRs are missing.")
    needs = [c for c in _open_needs(card, board) if c not in children]
    if needs:
        lines.append(f"Needs first: {', '.join(c['title'] for c in needs)}")
    if card["body"]:
        lines += ["", card["body"]]
    if children:
        lines += ["", "**Cards**", *(_tree_line(c, board, prs) for c in children)]
    if card["id"] in board["notes"]:
        lines += ["", f"Latest note: {board['notes'][card['id']]}"]
    return "\n".join(lines)


async def handle(raw_args: str) -> str:
    arg = (raw_args or "").strip()
    try:
        if arg.lower() not in ("", "all"):
            board, prs = await asyncio.gather(
                asyncio.to_thread(load_board), asyncio.to_thread(load_prs)
            )
            return render_card(board, prs, arg)
        board, prs, items = await asyncio.gather(
            asyncio.to_thread(load_board),
            asyncio.to_thread(load_prs),
            asyncio.to_thread(load_items),
        )
        return render(board, prs, items, show_all=bool(arg))
    except Exception:
        logger.exception("axis-status failed")
        return "`!axis` failed. The reason is in the gateway log."


def rewrite(event=None, **_kwargs) -> dict | None:
    """Turn `!axis` into `/axis`.

    Slack only does this for the default profile's commands, and this plugin lives in
    the `axis` profile. The rewritten message still goes through the normal access check.
    """
    platform = getattr(getattr(event, "source", None), "platform", None)
    if getattr(platform, "value", None) != "slack":
        return None
    match = COMMAND.match(getattr(event, "text", "") or "")
    return {"action": "rewrite", "text": f"/axis {match[1].strip()}".strip()} if match else None


def register(ctx) -> None:
    ctx.register_command(
        "axis", handler=handle, args_hint="[all|<step>]", description="Project Axis status"
    )
    ctx.register_hook("pre_gateway_dispatch", rewrite)

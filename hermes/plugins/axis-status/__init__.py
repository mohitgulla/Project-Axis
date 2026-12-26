# ruff: noqa: N999 (Hermes plugin folders use hyphens)
"""!axis: read-only status for Project Axis.

    !axis            progress, open PRs, what needs the owner, what is next
    !axis all        also list every step with its cards and their PRs
    !axis <id|step>  one step or card, for example `!axis 2` or `!axis 2.1`

Sources: the `project-axis` board, GitHub PRs, and the open tax items in the vault
(topic and who settles it only; never the detail or a figure).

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
from pathlib import Path

logger = logging.getLogger(__name__)

BOARD = "project-axis"
OWNER = "owner"  # tenant on cards that only the owner can do
REPO = Path(os.environ.get("AXIS_REPO_DIR", str(Path.home() / "GitHub" / "Project-Axis")))
VAULT = Path.home() / "Axis-Vault"
TIMEOUT_S = 12
CARD_ID = re.compile(r"\bt_[0-9a-f]{8}")
CARD_LINE = re.compile(r"^\s*cards?:(.*)$", re.IGNORECASE | re.MULTILINE)
STEP = re.compile(r"Step (\d+(?:\.\d+)?) · ")
COMMAND = re.compile(r"^(?:\s*<@[A-Z0-9]+>)*\s*!axis(?=\s|$)(.*)$", re.IGNORECASE | re.DOTALL)


def load_board() -> dict:
    from hermes_cli.kanban_db_connect import connect_closing

    with connect_closing(board=BOARD) as conn:
        cards = [
            dict(row)
            for row in conn.execute(
                "SELECT id, title, body, status, priority, tenant FROM tasks "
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
    return {"cards": cards, "needs": needs, "notes": notes}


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


def _line(card: dict, prs: list[dict] | None = None) -> str:
    return f"• {card['title']}{_linked(card, prs)}"


def _pr_line(pr: dict, board: dict) -> str:
    draft = " (draft)" if pr.get("isDraft") else ""
    cards = [_short(c) for c in board["cards"] if c["id"] in _card_ids(pr)]
    return (
        f"• [PR #{pr['number']}]({pr['url']}) {pr['title']}{draft}: {', '.join(cards) or 'no card'}"
    )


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
    return f"{_line(card, prs)} · {state}"


def render(
    board: dict, prs: list[dict] | None, items: list[dict] | None, show_all: bool = False
) -> str:
    build = [c for c in board["cards"] if c["tenant"] != OWNER]
    steps = [c for c in build if "." not in _step(c)]
    cards = [c for c in build if not _children(c, board)]
    done = [c for c in cards if c["status"] == "done"]
    left = [c for c in cards if c["status"] != "done"]
    open_prs = [p for p in prs or [] if p["state"] == "OPEN"]
    with_pr = {i for p in open_prs for i in _card_ids(p)}
    active = [c for c in left if c["status"] in ("running", "review") or c["id"] in with_pr]
    blocked = [c for c in left if c["status"] == "blocked" and c not in active]
    ready = [c for c in left if c not in active and c not in blocked and not _open_needs(c, board)]
    todo_owner = [
        c
        for c in board["cards"]
        if c["tenant"] == OWNER and c["status"] != "done" and not _open_needs(c, board)
    ]

    steps_done = sum(c["status"] == "done" for c in steps)
    bar = "█" * steps_done + "░" * (len(steps) - steps_done)
    lines = [
        "**Project Axis**",
        f"{bar} {steps_done} of {len(steps)} steps done, {len(done)} of {len(cards)} cards done",
    ]

    def section(title: str, rows: list[str]) -> None:
        if rows:
            lines.extend(["", f"**{title}**", *rows])

    section("In progress", [_line(c, prs) for c in active])
    if prs is None:
        section("PRs for you to review", ["• Could not read GitHub."])
    else:
        section("PRs for you to review", [_pr_line(p, board) for p in open_prs])
    section(
        "Blocked",
        [f"{_line(c)}: {board['notes'].get(c['id'], 'no reason recorded')}" for c in blocked],
    )
    section("Next", [_line(c) for c in ready])
    section("Project tasks for you", [_line(c) for c in todo_owner])
    if items is None:
        section("Open tax items", ["• Could not read the vault."])
    else:
        rows = [f"• {i['year']} #{i['id']} {i['topic']}: {i['settled_by']}" for i in items]
        mine = [r for r, i in zip(rows, items, strict=True) if "owner" in i["settled_by"].lower()]
        section("Tax items for you to settle", mine)
        section("Tax items waiting on something else", [r for r in rows if r not in mine])
    if show_all:
        for step in steps:
            rows = [_tree_line(c, board, prs) for c in _children(step, board)]
            section(f"{step['title']}{_linked(step, prs)}", rows or [f"• {step['status']}"])
    else:
        lines += ["", "`!axis all` for every card, `!axis 2` or `!axis 2.1` for one."]
    return "\n".join(lines)


def render_card(board: dict, prs: list[dict] | None, key: str) -> str:
    key = key.lower()
    wanted = key.removeprefix("step").strip()
    card = next((c for c in board["cards"] if c["id"] == key or _step(c) == wanted), None)
    if card is None:
        return "No such step or card. Try `!axis all`."
    children = _children(card, board)
    lines = [f"**{card['title']}**{_linked(card, prs)}", f"`{card['id']}`, {card['status']}"]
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

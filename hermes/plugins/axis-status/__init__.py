# ruff: noqa: N999 (Hermes plugin folders use hyphens)
"""!axis: read-only status for Project Axis.

    !axis            progress, open PRs, what needs the owner, what is next
    !axis all        also list steps waiting on other steps, and finished steps
    !axis <id|step>  one card, for example `!axis 2`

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
    """Open PRs, or None when GitHub could not be read."""
    fields = "number,title,url,headRefName,isDraft"
    try:
        out = subprocess.run(
            ["gh", "pr", "list", "--state", "open", "--json", fields],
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


def _line(card: dict) -> str:
    return f"• {card['title']} (`{card['id']}`)"


def _pr_line(pr: dict) -> str:
    draft = " (draft)" if pr.get("isDraft") else ""
    return f"• [PR #{pr['number']}]({pr['url']}) {pr['title']}{draft}"


def render(
    board: dict, prs: list[dict] | None, items: list[dict] | None, show_all: bool = False
) -> str:
    steps = [c for c in board["cards"] if c["tenant"] != OWNER]
    todo_owner = [c for c in board["cards"] if c["tenant"] == OWNER and c["status"] != "done"]
    done = [c for c in steps if c["status"] == "done"]
    left = [c for c in steps if c["status"] != "done"]
    with_pr = {c["id"] for c in left for p in prs or [] if c["id"] in p["headRefName"]}
    active = [c for c in left if c["status"] in ("running", "review") or c["id"] in with_pr]
    blocked = [c for c in left if c["status"] == "blocked" and c not in active]
    rest = [c for c in left if c not in active and c not in blocked]
    ready = [c for c in rest if not _open_needs(c, board)]
    waiting = [c for c in rest if _open_needs(c, board)]

    bar = "█" * len(done) + "░" * len(left)
    lines = ["**Project Axis**", f"{bar} {len(done)} of {len(steps)} build steps done"]

    def section(title: str, rows: list[str]) -> None:
        if rows:
            lines.extend(["", f"**{title}**", *rows])

    section("In progress", [_line(c) for c in active])
    if prs is None:
        section("PRs for you to review", ["• Could not read GitHub."])
    else:
        section("PRs for you to review", [_pr_line(p) for p in prs])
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
        section(
            "Waiting on other steps",
            [
                f"{_line(c)}: needs {', '.join(_short(p) for p in _open_needs(c, board))}"
                for c in waiting
            ],
        )
        section("Done", [_line(c) for c in done])
    else:
        lines += ["", "`!axis all` for every step, `!axis 2` for one step."]
    return "\n".join(lines)


def render_card(board: dict, key: str) -> str:
    key = key.lower()
    wanted = f"step {key.removeprefix('step').strip()}"
    card = next(
        (c for c in board["cards"] if key == c["id"].lower() or wanted == _short(c).lower()), None
    )
    if card is None:
        return "No such step or card. Try `!axis all`."
    lines = [f"**{card['title']}**", f"`{card['id']}`, status: {card['status']}"]
    needs = _open_needs(card, board)
    if needs:
        lines.append(f"Needs first: {', '.join(c['title'] for c in needs)}")
    if card["body"]:
        lines += ["", card["body"]]
    if card["id"] in board["notes"]:
        lines += ["", f"Latest note: {board['notes'][card['id']]}"]
    return "\n".join(lines)


async def handle(raw_args: str) -> str:
    arg = (raw_args or "").strip()
    try:
        if arg.lower() not in ("", "all"):
            return render_card(await asyncio.to_thread(load_board), arg)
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

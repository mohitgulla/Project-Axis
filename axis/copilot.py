"""Pull balances, holdings and net worth history from Copilot Money into the vault.

    uv run python -m axis.copilot
    uv run python -m axis.copilot --scheduled    # says something only when the owner should know

Copilot's read-only connector accepts listed apps only, so this runs Claude Code with that one
connector and the four tools in `TOOLS`, and no shell, file or web tools. This module takes the
tools' answers from Claude Code's output. The model's own words are never used.

A pull is saved whole as a new dated folder in `library/snapshots/copilot/`, or not at all. An
existing snapshot is never overwritten. Errors and the summary never show an amount or a name.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from axis.copilot_snapshot import COUNT_KINDS, SnapshotError, dates, load, root, totals_match
from axis.vault import VaultError, open_vault

SERVER = "copilot-money"
URL = "https://mcp.copilot.money/mcp"
PREFIX = f"mcp__{SERVER}__"
# Adding a tool here needs the owner's approval.
TOOLS = (
    "get-accounts",
    "get-investment-holdings",
    "get-networth-history",
    "get-transactions-summary",
)
MODEL = "sonnet"
BUDGET_USD = "2"
TIMEOUT_S = 600
# Above this, Claude Code replaces an answer with a notice. The full net worth history is long.
MAX_ANSWER_TOKENS = "400000"
NEW_YORK = ZoneInfo("America/New_York")
NOTES = """# Copilot snapshot {day}: notes and data gaps

Pulled read-only from Copilot Money by `axis.copilot`. Values are Copilot's, not broker statements.

## Files
- accounts.json: every linked account with its balance, last four digits only.
- holdings.json: open positions per account.
- networth_history.json: daily assets and debt, for all dates.
- transaction_counts.json: how many transfers and income transactions, not the transactions.

## Known gaps
- No trades, so no realized gains, lot dates or holding periods.
- Options are priced at 0. Use an account's balance for its total, not the sum of its holdings.
- No points or rewards.
"""
_TEXT_FIELD = re.compile(r'("(?:mask|name)"\s*:\s*")((?:[^"\\]|\\.)*)(")')
_LONG = re.compile(r"[0-9]+([0-9]{4})")

Call = tuple[str, dict[str, object]]
Runner = Callable[[list[str], Path], str]


class PullError(RuntimeError):
    """The pull failed or is incomplete, and nothing was saved."""


class AlreadySaved(PullError):
    """This day already has a snapshot."""


def calls_for(today: date, previous: str | None) -> list[Call]:
    """Return the calls of one pull. Counts also run to the previous snapshot's day, so the two
    can be compared over the same period."""
    calls: list[Call] = [
        ("get-accounts", {}),
        ("get-investment-holdings", {}),
        ("get-networth-history", {"timeFrame": "ALL"}),
    ]
    for through in sorted({today.isoformat(), previous or today.isoformat()}):
        for kind in COUNT_KINDS:
            period = {"from": f"{through[:4]}-01-01", "to": through}
            calls.append(
                ("get-transactions-summary", {"filter": {"dates": [period], "types": [kind]}})
            )
    return calls


def command(calls: list[Call]) -> list[str]:
    steps = "\n".join(f"{i}. {name} {json.dumps(args)}" for i, (name, args) in enumerate(calls, 1))
    server = {"mcpServers": {SERVER: {"type": "http", "url": URL}}}
    return [
        shutil.which("claude") or str(Path.home() / ".local/bin/claude"),
        "-p",
        "Make each of these tool calls exactly once, with exactly these inputs. Then reply only "
        f'"done". Never repeat, summarise or comment on the data.\n{steps}',
        *("--model", MODEL),
        *("--tools", ""),  # no built-in tools
        "--strict-mcp-config",  # no other connector
        *("--mcp-config", json.dumps(server)),
        *("--allowedTools", ",".join(PREFIX + name for name in TOOLS)),
        *("--permission-mode", "dontAsk"),
        *("--output-format", "stream-json"),
        "--verbose",
        "--no-session-persistence",
        *("--max-budget-usd", BUDGET_USD),
    ]


def run_claude(args: list[str], folder: Path) -> str:
    try:
        done = subprocess.run(
            args,
            cwd=folder,
            env={**os.environ, "MAX_MCP_OUTPUT_TOKENS": MAX_ANSWER_TOKENS},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise PullError(f"Claude Code did not finish ({type(error).__name__})") from None
    if done.returncode:
        raise PullError(f"Claude Code stopped with exit code {done.returncode}")
    return done.stdout


def leftovers(folder: Path) -> Path:
    """Where Claude Code keeps files for a run in `folder`. It writes long answers there even
    when told not to keep the session."""
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    return base / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(folder))


def _key(name: str, args: object) -> str:
    return f"{name} {json.dumps(args, sort_keys=True)}"


def read_answers(output: str, calls: list[Call]) -> list[str]:
    """Return each call's answer as the connector sent it, in the order of `calls`."""
    asked: dict[str, str] = {}
    answers: dict[str, str] = {}
    connected = finished = False
    try:
        for line in filter(None, output.splitlines()):
            event = json.loads(line)
            kind, subtype = event.get("type"), event.get("subtype")
            if (kind, subtype) == ("system", "init"):
                status = {s["name"]: s["status"] for s in event["mcp_servers"]}
                if status.get(SERVER) == "needs-auth":
                    raise PullError("the Copilot sign-in has expired; the owner signs in again")
                connected = status == {SERVER: "connected"}
                if any(not tool.startswith(PREFIX) for tool in event["tools"]):
                    raise PullError("Claude Code offered a tool outside Copilot")
            elif kind == "result":
                finished = subtype == "success" and not event.get("is_error")
            elif kind in ("assistant", "user") and isinstance(event["message"]["content"], list):
                for part in event["message"]["content"]:
                    if part["type"] == "tool_use":
                        key = _key(part["name"].removeprefix(PREFIX), part["input"])
                        if key in asked.values():
                            raise PullError("a call was made twice")
                        asked[part["id"]] = key
                    elif part["type"] == "tool_result":
                        if part.get("is_error"):
                            raise PullError("Copilot answered a call with an error")
                        # The part itself can be shortened. This field holds the whole answer.
                        content = event["tool_use_result"]["content"]
                        if isinstance(content, str):
                            raise PullError("Claude Code shortened an answer")
                        answers[asked[part["tool_use_id"]]] = "".join(c["text"] for c in content)
    except (KeyError, TypeError, ValueError, AttributeError):
        raise PullError("Claude Code's output was not in the expected form") from None
    if not connected:
        raise PullError("Claude Code did not connect to Copilot")
    if not finished:
        raise PullError("Claude Code did not finish the run")
    expected = [_key(name, args) for name, args in calls]
    if set(asked.values()) != set(expected) or answers.keys() != set(expected):
        raise PullError("the calls made were not the calls asked for")
    return [answers[key] for key in expected]


def mask(text: str) -> str:
    """Cut long numbers in account numbers and names to the last four digits."""
    return _TEXT_FIELD.sub(lambda m: m[1] + _LONG.sub(r"\1", m[2]) + m[3], text)


def files_for(calls: list[Call], answers: list[str]) -> dict[str, str]:
    """Check the answers are complete and return the snapshot's files."""
    accounts, holdings, history, *counts = (mask(a) for a in answers)
    try:
        for text, name in ((accounts, "accounts"), (holdings, "holdings")):
            body = json.loads(text)
            if not body[name] or len(body[name]) != body["summary"]["count"]["total"]:
                raise PullError(f"the list of {name} is incomplete")
        if not json.loads(history):
            raise PullError("the net worth history is empty")
        rows = []
        for (_, args), text in zip(calls[3:], counts, strict=True):
            if not isinstance(json.loads(text)["transactionsCount"], int):
                raise PullError("a transaction count is missing")
            head = json.dumps(
                {"kind": args["filter"]["types"][0], "through": args["filter"]["dates"][0]["to"]}
            )
            rows.append(f'{head[:-1]}, "answer": {text}}}')  # keep the answer's own digits
    except (KeyError, TypeError, ValueError):
        raise PullError("an answer was not in the expected form") from None
    return {
        "accounts.json": accounts,
        "holdings.json": holdings,
        "networth_history.json": history,
        "transaction_counts.json": "[" + ",\n".join(rows) + "]",
        "NOTES.md": NOTES.format(day=calls[-1][1]["filter"]["dates"][0]["to"]),
    }


def save(vault: Path, day: str, files: dict[str, str]) -> Path:
    """Write the folder whole, or not at all."""
    target = root(vault) / day
    root(vault).mkdir(mode=0o700, parents=True, exist_ok=True)
    partial = Path(tempfile.mkdtemp(prefix=".partial-", dir=root(vault)))  # owner only
    try:
        for name, text in files.items():
            with os.fdopen(os.open(partial / name, os.O_CREAT | os.O_WRONLY, 0o600), "w") as file:
                file.write(text)
        if target.exists():
            raise AlreadySaved(f"snapshot {day} already exists")
        partial.rename(target)
    finally:
        shutil.rmtree(partial, ignore_errors=True)
    index = vault / "library" / "INDEX.md"
    if index.is_file():
        lines = index.read_text().splitlines()
        # After the table's last row; notes can follow the table.
        end = max(
            (i for i, line in enumerate(lines, 1) if line.startswith("|")), default=len(lines)
        )
        lines.insert(
            end,
            f"| snapshots/copilot/{day}/ | Copilot Money | as of {day} | Connector answers as"
            " JSON: accounts, holdings, daily net worth, transaction counts |",
        )
        index.write_text("\n".join(lines) + "\n")
    return target


def pull(vault: Path, now: datetime, run: Runner = run_claude) -> str:
    """Save one snapshot and return its date, which is the New York date."""
    today = now.astimezone(NEW_YORK).date()
    day = today.isoformat()
    saved = dates(vault)
    if day in saved:
        raise AlreadySaved(f"snapshot {day} already exists")
    calls = calls_for(today, saved[-1] if saved else None)
    with tempfile.TemporaryDirectory(prefix="axis-copilot-") as name:
        folder = Path(name).resolve()
        try:
            output = run(command(calls), folder)
        finally:
            shutil.rmtree(leftovers(folder), ignore_errors=True)
    save(vault, day, files_for(calls, read_answers(output, calls)))
    return day


def scheduled(vault: Path, now: datetime, run: Runner = run_claude) -> str:
    """Pull once and return what the owner should know, without figures. Empty when all is well."""
    try:
        day = pull(vault, now, run)
        matches = totals_match(load(vault, day))
    except AlreadySaved:
        return ""
    except (PullError, SnapshotError) as error:
        saved = dates(vault)
        last = f"The last snapshot is {saved[-1]}." if saved else "There is no snapshot yet."
        return f"The Copilot pull failed: {error}. {last}"
    if not matches:
        return f"Copilot snapshot {day} is saved, but its balances do not add up to net worth."
    return ""


def main(argv: Sequence[str] = ()) -> int:
    if list(argv) not in ([], ["--scheduled"]):
        print("usage: python -m axis.copilot [--scheduled]", file=sys.stderr)
        return 2
    if argv:
        try:
            message = scheduled(open_vault(), datetime.now(UTC))
        except VaultError as error:
            message = f"The Copilot pull failed: {error}."
        if message:
            print(message)
        return 0
    try:
        vault = open_vault()
        day = pull(vault, datetime.now(UTC))
    except (PullError, VaultError) as error:
        print(f"Stopped, nothing saved: {error}", file=sys.stderr)
        return 1
    snapshot = load(vault, day)
    print(
        f"Saved snapshot {day}: {len(snapshot.accounts)} accounts, "
        f"{len(snapshot.holdings)} holdings, {len(snapshot.history)} days of net worth"
    )
    print(f"Balances add up to net worth: {'yes' if totals_match(snapshot) else 'NO'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""Copilot pull and comparison on made-up data. Claude Code and Copilot are never called."""

import csv
import importlib.util
import json
import re
import stat
import subprocess
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from axis import copilot
from axis.copilot import MAX_PAGES, PAGE, PREFIX, PullError, calls_for, command, pull
from axis.copilot_snapshot import SnapshotError, compare, load, main, totals_match
from axis.mask import mask_reference
from axis.vault import ENV_VAR

NOW = datetime(2030, 3, 2, 17, tzinfo=UTC)
TODAY = "2030-03-02"


def account(id, mask, balance, type="depository", sub="checking", name="Sample", **flags):
    return {
        "id": id,
        "mask": mask,
        "balance": balance,
        "type": type,
        "subType": sub,
        "name": name,
        "isUserHidden": False,
        "isUserClosed": False,
        "isManual": False,
        **flags,
    }


def holding(account_id, symbol, quantity, type="ETF"):
    return {
        "account": {"id": account_id},
        "security": {"symbol": symbol, "name": "Sample Fund", "type": type},
        "quantity": quantity,
    }


ACCOUNTS = [
    account("a", "900001", 100.10, name="Checking 12345678"),
    account("b", "0002", 200, "investment", "brokerage"),
    account("c", None, 50.05, "credit", "credit card"),
    account("d", "0004", 999, isUserHidden=True),
]
HOLDINGS = [holding("b", "SMPL", 1.5), holding("b", None, 2, "CASH")]
HISTORY = [
    {"date": "2030-03-01", "assets": None, "debt": 0},
    {"date": "2030-03-02T17:00:00Z", "assets": 300.10, "debt": 50.05},
]


def transaction(n, day, amount=10.5, type="REGULAR", name="Sample Shop"):
    return {
        "id": f"t{n}",
        "date": day,
        "amount": amount,
        "type": type,
        "name": name,
        "account": {"id": "a", "mask": "900001", "name": "Checking 12345678"},
        "category": None,
    }


# 230 on one day, so that half month takes three pages, and two on their own.
TRANSACTIONS = [
    transaction("first", "2025-01-01", 1234567.12, name="Sample Pay ref 12345678"),
    *(transaction(n, "2029-05-20") for n in range(230)),
    transaction("last", TODAY, -7, "INTERNAL_TRANSFER"),
]


def search(args, rows=TRANSACTIONS):
    """Answer as Copilot does: at most `first` rows, and a cursor when there are more."""
    [period] = args["filter"]["dates"]
    found = [t for t in rows if period["from"] <= t["date"] <= period["to"]]
    start = int(args.get("after", "cursor0").removeprefix("cursor"))
    end = start + args["first"]
    return {
        "pageInfo": {"endCursor": f"cursor{end}", "hasNextPage": end < len(found)},
        "edges": [{"node": t} for t in found[start:end]],
    }


def answer(name, args):
    if name == "search-transactions":
        return search(args)
    if name == "get-transactions-summary" and "types" not in args["filter"]:
        return {"transactionsCount": len(TRANSACTIONS)}
    if name == "get-accounts":
        return {"summary": {"count": {"total": len(ACCOUNTS)}}, "accounts": ACCOUNTS}
    if name == "get-investment-holdings":
        return {"summary": {"count": {"total": len(HOLDINGS)}}, "holdings": HOLDINGS}
    if name == "get-networth-history":
        return HISTORY
    return {"transactionsCount": 7, "totalIncome": 1.0}


def events(
    calls, answers=answer, end="success", status="connected", tools=(PREFIX + "get-accounts",)
):
    yield {
        "type": "system",
        "subtype": "init",
        "mcp_servers": [{"name": "copilot-money", "status": status}],
        "tools": list(tools),
    }
    for i, (name, args) in enumerate(calls):
        use = {"type": "tool_use", "id": str(i), "name": PREFIX + name, "input": args}
        yield {"type": "assistant", "message": {"content": [use]}}
        text = json.dumps(answers(name, args))
        yield {
            "type": "user",
            "message": {
                "content": [{"type": "tool_result", "tool_use_id": str(i), "content": "shortened"}]
            },
            "tool_use_result": {"content": [{"type": "text", "text": text}]},
        }
    yield {"type": "result", "subtype": end, "is_error": end != "success", "result": "done"}


def output(items):
    return "\n".join(json.dumps(item) for item in items)


@pytest.fixture
def vault(tmp_path, monkeypatch):
    path = tmp_path / "vault"
    (path / "library").mkdir(parents=True)
    path.chmod(0o700)
    (path / "library" / "INDEX.md").write_text("| file |\n\nA note.\n")
    monkeypatch.setenv(ENV_VAR, str(path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    return path


def fake(change=lambda items: items, change_transactions=lambda items: items, **options):
    """Return a stand-in for Claude Code that makes the calls it is asked for. `change` edits
    the events of the first run and `change_transactions` those of the runs after it."""

    def run(args, folder):
        lines = re.findall(r"^[0-9]+\. (\S+) (.*)$", args[args.index("-p") + 1], re.M)
        asked = [(name, json.loads(inputs)) for name, inputs in lines]
        if "--max-turns" in args:
            end = {"end": "error_max_turns"} | options
            return output(change_transactions(list(events(asked, **end))))
        return output(change(list(events(asked, **options))))

    return run


def snapshots(vault):
    folder = vault / "library/snapshots/copilot"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def test_a_pull_is_saved_whole_and_private(vault):
    assert pull(vault, NOW, fake()) == TODAY
    folder = vault / "library/snapshots/copilot" / TODAY
    assert snapshots(vault) == [TODAY]
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert {stat.S_IMODE(p.stat().st_mode) for p in folder.iterdir()} == {0o600}
    index = (vault / "library/INDEX.md").read_text().splitlines()
    assert index[1].startswith(f"| snapshots/copilot/{TODAY}/ |")
    assert index[2:] == ["", "A note."]

    snapshot = load(vault, TODAY)
    assert [a.last4 for a in snapshot.accounts] == ["0001", "0002", "", "0004"]
    assert snapshot.accounts[0].balance == Decimal("100.1")
    assert snapshot.holdings["0002", "ETF", "SMPL"] == Decimal("1.5")
    assert snapshot.counts == {("INTERNAL_TRANSFER", TODAY): 7, ("INCOME", TODAY): 7}
    assert totals_match(snapshot)


def test_long_numbers_are_cut_and_amounts_are_not():
    text = '{"mask": "900001", "name": "Card \\" 12345678", "balance": 1234567.123456789}'
    assert (
        copilot.mask(text)
        == '{"mask": "0001", "name": "Card \\" 5678", "balance": 1234567.123456789}'
    )


def test_every_page_of_transactions_is_saved(vault):
    runs = []

    def run(args, folder):
        runs.append(args)
        return fake()(args, folder)

    pull(vault, NOW, run)
    assert len(runs) == 4  # the first answers, then three rounds of transactions
    assert [args.count("--max-turns") for args in runs] == [0, 1, 1, 1]
    prompts = [args[args.index("-p") + 1] for args in runs]
    assert '"after"' not in prompts[1]
    assert '"after": "cursor100"' in prompts[2] and "summary" not in prompts[2]
    assert '"after": "cursor200"' in prompts[3]

    path = vault / "library/snapshots/copilot" / TODAY / "transactions.json"
    rows = json.loads(path.read_text())
    assert len(rows) == 232
    assert rows[0] == {
        "date": "2025-01-01",
        "amount": "1234567.12",
        "type": "REGULAR",
        "name": "Sample Pay ref 5678",
        "account_id": "a",
    }
    assert "900001" not in path.read_text()  # the account's number is not kept
    saved = load(vault, TODAY).transactions
    assert (saved[0].day, saved[0].amount) == (date(2025, 1, 1), Decimal("1234567.12"))
    assert (saved[-1].day, saved[-1].amount) == (date(2030, 3, 2), Decimal(-7))


def test_transactions_are_asked_for_in_half_months_without_a_gap():
    *searches, (name, args) = copilot.transaction_calls(date(2028, 3, 20))
    periods = [a["filter"]["dates"][0] for _, a in searches]
    assert periods[0] == {"from": "2025-01-01", "to": "2025-01-15"}
    assert periods[-3:] == [
        {"from": "2028-02-16", "to": "2028-02-29"},
        {"from": "2028-03-01", "to": "2028-03-15"},
        {"from": "2028-03-16", "to": "2028-03-20"},
    ]
    for one, two in zip(periods, periods[1:], strict=False):
        assert date.fromisoformat(two["from"]) - date.fromisoformat(one["to"]) == timedelta(days=1)
    assert {(n, a["first"]) for n, a in searches} == {("search-transactions", PAGE)}
    assert (name, args["filter"]["dates"]) == (
        "get-transactions-summary",
        [{"from": "2025-01-01", "to": "2028-03-20"}],
    )


def test_a_snapshot_without_transactions_still_loads(vault):
    pull(vault, NOW, fake())
    (vault / "library/snapshots/copilot" / TODAY / "transactions.json").unlink()
    snapshot = load(vault, TODAY)
    assert snapshot.transactions is None
    assert len(snapshot.accounts) == 4


def test_a_damaged_transactions_file_makes_the_snapshot_unusable(vault):
    pull(vault, NOW, fake())
    path = vault / "library/snapshots/copilot" / TODAY / "transactions.json"
    for text in ("[", '[{"date": "2030-03-02"}]', path.read_text().replace("10.5", "ten", 1)):
        path.write_text(text)
        with pytest.raises(SnapshotError):
            load(vault, TODAY)


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("Sample Shop 1234", "Sample Shop 1234"),
        ("Store #5186 on 12 May", "Store #5186 on 12 May"),
        ("Pay 12345678", "Pay 5678"),
        ("Ship 12345", "Ship 2345"),
        ("Card 1234-5678 9012.3456", "Card 3456"),
        ("Id 12-345-6789", "Id 6789"),
        ("Transfer P001AB02C3 X9Y8Z7W6 end", "Transfer [ref] [ref] end"),
        ("Shop*4k5678jx9", "Shop*[ref]"),
        ("Grocery24 Westside", "Grocery24 Westside"),
    ],
)
def test_reference_numbers_in_descriptions_are_cut(text, masked):
    assert mask_reference(text) == masked


def test_the_date_is_new_yorks(vault):
    late = datetime(2030, 3, 3, 3, tzinfo=UTC)
    assert pull(vault, late, fake()) == TODAY


def test_a_snapshot_is_never_overwritten(vault):
    pull(vault, NOW, fake())
    with pytest.raises(PullError, match="already exists"):
        pull(vault, NOW, lambda *a: pytest.fail("called Claude Code"))
    with pytest.raises(PullError, match="already exists"):
        copilot.save(vault, TODAY, {"accounts.json": "new"})
    assert snapshots(vault) == [TODAY]


def test_counts_also_cover_the_previous_snapshots_period():
    calls = calls_for(date(2030, 1, 5), "2029-12-24")
    periods = [args["filter"]["dates"][0] for name, args in calls[3:]]
    assert (
        periods
        == [{"from": "2029-01-01", "to": "2029-12-24"}] * 2
        + [{"from": "2030-01-01", "to": "2030-01-05"}] * 2
    )


def test_claude_code_gets_only_the_five_read_tools():
    args = command(calls_for(date(2030, 3, 2), None))
    after = {a: args[i + 1] for i, a in enumerate(args[:-1])}
    assert after["--tools"] == ""
    assert after["--permission-mode"] == "dontAsk"
    assert after["--allowedTools"].split(",") == [
        PREFIX + "get-accounts",
        PREFIX + "get-investment-holdings",
        PREFIX + "get-networth-history",
        PREFIX + "get-transactions-summary",
        PREFIX + "search-transactions",
    ]
    assert list(json.loads(after["--mcp-config"])["mcpServers"]) == ["copilot-money"]
    assert "--strict-mcp-config" in args
    assert "--no-session-persistence" in args


def drop_answer(items):
    return [e for e in items if e["type"] != "user"]


def drop_last_call(items):
    return items[:-3] + items[-1:]


def repeat_call(items):
    return [*items[:-1], items[1], items[-1]]


def tool_error(items):
    items[2]["message"]["content"][0]["is_error"] = True
    return items


def shortened(items):
    items[2]["tool_use_result"]["content"] = "Error: result exceeds the limit. Saved to a file."
    return items


def failed_run(items):
    items[-1]["subtype"] = "error_max_budget_usd"
    return items


def other_input(items):
    items[5]["message"]["content"][0]["input"] = {"timeFrame": "YTD"}
    return items


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"status": "needs-auth"}, "sign-in has expired"),
        ({"status": "failed"}, "did not connect"),
        ({"tools": ["Bash"]}, "outside Copilot"),
        ({"change": lambda items: items[1:]}, "did not connect"),
        ({"change": lambda items: items[:-1]}, "did not finish"),
        ({"change": failed_run}, "did not finish"),
        ({"change": drop_answer}, "not the calls"),
        ({"change": drop_last_call}, "not the calls"),
        ({"change": other_input}, "not the calls"),
        ({"change": repeat_call}, "twice"),
        ({"change": tool_error}, "with an error"),
        ({"change": shortened}, "shortened an answer"),
        ({"change": lambda items: [*items, "text"]}, "expected form"),
        ({"answers": lambda n, a: {}}, "expected form"),
        (
            {
                "answers": lambda n, a: (
                    answer(n, a) | {"summary": {"count": {"total": 9}}}
                    if n == "get-accounts"
                    else answer(n, a)
                )
            },
            "accounts is incomplete",
        ),
        ({"answers": lambda n, a: [] if "networth" in n else answer(n, a)}, "history is empty"),
        (
            {
                "answers": lambda n, a: (
                    {"transactionsCount": None} if "summary" in n else answer(n, a)
                )
            },
            "count is missing",
        ),
    ],
)
def test_a_bad_run_saves_nothing(vault, options, message):
    with pytest.raises(PullError, match=message):
        pull(vault, NOW, fake(**options))
    assert snapshots(vault) == []
    assert (vault / "library/INDEX.md").read_text() == "| file |\n\nA note.\n"


def changed(match, new):
    """Answers with one change: `new(answer)` for the calls that `match(name, args)`."""
    return lambda n, a: new(answer(n, a)) if match(n, a) else answer(n, a)


def is_search(name, args):
    return name == "search-transactions"


def is_count(name, args):
    return name == "get-transactions-summary" and "types" not in args["filter"]


def is_next_page(name, args):
    return "after" in args


def endless(name, args):
    if is_search(name, args):
        page = search(args)
        return page | {"pageInfo": {**page["pageInfo"], "hasNextPage": True}}
    return answer(name, args)


def with_node(**fields):
    def change(body):
        return body | {"edges": [{"node": e["node"] | fields} for e in body["edges"]]}

    return change


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"answers": changed(is_count, lambda b: {"transactionsCount": 233})}, "is incomplete"),
        ({"answers": changed(is_count, lambda b: {"transactionsCount": None})}, "is incomplete"),
        ({"answers": changed(is_next_page, lambda b: b | {"edges": []})}, "is incomplete"),
        (
            {
                "answers": changed(
                    is_next_page,
                    lambda b: (
                        search(
                            {
                                "first": 100,
                                "filter": {"dates": [{"from": "2029-05-20", "to": "2029-05-20"}]},
                            }
                        )
                        | {"pageInfo": {"hasNextPage": False}}
                    ),
                )
            },
            "is incomplete",
        ),
        (
            {
                "answers": changed(
                    lambda n, a: is_search(n, a) or is_count(n, a),
                    lambda b: (
                        b
                        | {"edges": [], "transactionsCount": 0, "pageInfo": {"hasNextPage": False}}
                    ),
                )
            },
            "is incomplete",
        ),
        ({"answers": endless}, "did not end"),
        ({"answers": changed(is_search, lambda b: b | {"pageInfo": {}})}, "expected form"),
        ({"answers": changed(is_search, with_node(amount=None))}, "expected form"),
        ({"answers": changed(is_search, with_node(amount="NaN"))}, "expected form"),
        ({"answers": changed(is_search, with_node(date="soon"))}, "expected form"),
        ({"answers": changed(is_search, with_node(name=None))}, "expected form"),
        ({"change_transactions": drop_answer}, "not the calls"),
        ({"change_transactions": drop_last_call}, "not the calls"),
        ({"change_transactions": shortened}, "shortened an answer"),
        ({"change_transactions": tool_error}, "with an error"),
        ({"change_transactions": failed_run}, "did not finish"),
    ],
)
def test_a_partial_list_of_transactions_saves_nothing(vault, options, message):
    with pytest.raises(PullError, match=message):
        pull(vault, NOW, fake(**options))
    assert snapshots(vault) == []


def test_the_first_run_may_not_stop_at_a_turn_limit(vault):
    with pytest.raises(PullError, match="did not finish"):
        pull(vault, NOW, fake(end="error_max_turns"))


def test_the_scheduled_job_outlasts_the_longest_pull(job):
    assert job.TIMEOUT_S > copilot.TIMEOUT_S * (1 + MAX_PAGES)


@pytest.mark.parametrize("fails", [False, True])
def test_claude_codes_own_copy_is_removed(vault, tmp_path, fails):
    def run(args, folder):
        kept = copilot.leftovers(folder) / "session/tool-results"
        kept.mkdir(parents=True)
        (kept / "answer.json").write_text("{}")
        if fails:
            raise PullError("stopped")
        return fake()(args, folder)

    if fails:
        with pytest.raises(PullError):
            pull(vault, NOW, run)
    else:
        pull(vault, NOW, run)
    assert list((tmp_path / "claude/projects").iterdir()) == []


def test_claude_code_may_return_long_answers(tmp_path):
    script = 'echo "$MAX_MCP_OUTPUT_TOKENS"'
    assert copilot.run_claude(["/bin/sh", "-c", script], tmp_path).strip() == "400000"


def test_claude_code_failures_show_no_output(tmp_path, monkeypatch):
    with pytest.raises(PullError, match="exit code 3"):
        copilot.run_claude(["/bin/sh", "-c", "echo private; exit 3"], tmp_path)
    limited = ["/bin/sh", "-c", "echo said; exit $1", "--max-turns"]
    assert copilot.run_claude([*limited, "1"], tmp_path) == "said\n"
    with pytest.raises(PullError, match="exit code 2"):
        copilot.run_claude([*limited, "2"], tmp_path)
    with pytest.raises(PullError, match="exit code 1"):
        copilot.run_claude(["/bin/sh", "-c", "exit 1"], tmp_path)
    with pytest.raises(PullError, match="FileNotFoundError"):
        copilot.run_claude([str(tmp_path / "missing")], tmp_path)

    def slow(*args, **options):
        raise subprocess.TimeoutExpired("claude", 1, output="private")

    monkeypatch.setattr(subprocess, "run", slow)
    with pytest.raises(PullError, match="TimeoutExpired") as error:
        copilot.run_claude(["claude"], tmp_path)
    assert "private" not in str(error.value)


def test_main_reports_counts_only(vault, monkeypatch, capsys):
    monkeypatch.setattr(copilot, "pull", lambda v, now: pull(v, NOW, fake()))
    assert copilot.main() == 0
    text = capsys.readouterr().out
    assert "4 accounts, 2 holdings, 2 days of net worth, 232 transactions" in text
    assert "net worth: yes" in text
    assert "300" not in text
    assert copilot.main() == 1
    assert "nothing saved" in capsys.readouterr().err


def test_a_snapshot_explains_itself(vault):
    pull(vault, NOW, fake())
    folder = vault / "library/snapshots/copilot" / TODAY
    notes = (folder / "NOTES.md").read_text()
    assert notes.startswith(f"# Copilot snapshot {TODAY}:")
    assert all(p.name in notes for p in folder.glob("*.json"))


def test_a_good_scheduled_run_is_silent_and_so_is_a_second_one(vault):
    assert copilot.scheduled(vault, NOW, fake()) == ""
    assert snapshots(vault) == [TODAY]
    again = copilot.scheduled(vault, NOW, lambda *a: pytest.fail("called Claude Code"))
    assert again == ""


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"status": "needs-auth"}, "the Copilot sign-in has expired; the owner signs in again"),
        ({"change": failed_run}, "Claude Code did not finish the run"),
        ({"change": drop_last_call}, "the calls made were not the calls asked for"),
    ],
)
def test_a_failed_scheduled_run_keeps_the_last_snapshot_and_says_so(vault, options, message):
    said = copilot.scheduled(vault, NOW, fake(**options))
    assert said == f"The Copilot pull failed: {message}. There is no snapshot yet."
    pull(vault, NOW, fake())
    folder = vault / "library/snapshots/copilot" / TODAY
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    later = datetime(2030, 3, 3, 17, tzinfo=UTC)
    said = copilot.scheduled(vault, later, fake(**options))
    assert said == f"The Copilot pull failed: {message}. The last snapshot is {TODAY}."
    assert snapshots(vault) == [TODAY]
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before


def test_a_scheduled_run_reports_balances_that_do_not_add_up(vault):
    def answers(name, args):
        return HISTORY[:1] if "networth" in name else answer(name, args)

    said = copilot.scheduled(vault, NOW, fake(answers=answers))
    assert said == (
        f"Copilot snapshot {TODAY} is saved, but its balances do not add up to net worth."
    )


def test_main_scheduled_prints_only_problems(vault, monkeypatch, capsys):
    monkeypatch.setattr(copilot, "scheduled", lambda v, now: "")
    assert copilot.main(["--scheduled"]) == 0
    assert capsys.readouterr().out == ""
    monkeypatch.setattr(copilot, "scheduled", lambda v, now: "A problem.")
    assert copilot.main(["--scheduled"]) == 0
    assert capsys.readouterr().out == "A problem.\n"
    monkeypatch.delenv(ENV_VAR)
    assert copilot.main(["--scheduled"]) == 0
    assert "is not set" in capsys.readouterr().out
    assert copilot.main(["--other"]) == 2


@pytest.fixture
def job(tmp_path, monkeypatch):
    """The Hermes script, with a stand-in for the installed copy."""
    path = Path(__file__).parent.parent / "hermes/scripts/axis_copilot_pull.py"
    spec = importlib.util.spec_from_file_location("axis_copilot_pull", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "APP", tmp_path / "app")
    monkeypatch.setenv(ENV_VAR, "made-up")

    def run(source):
        (tmp_path / "app/axis").mkdir(parents=True, exist_ok=True)
        (tmp_path / "app/axis/__init__.py").touch()  # or Python finds the real package
        (tmp_path / "app/axis/copilot.py").write_text(source)
        return module.main()

    module.run = run
    return module


def test_the_job_posts_only_what_the_pull_says(job, capsys):
    assert job.run("") == 0
    assert capsys.readouterr().out == ""
    assert job.run("import os, sys; print(sys.argv[1], os.environ['AXIS_DATA_DIR'])") == 0
    assert capsys.readouterr().out == "--scheduled made-up\n"


def test_the_job_never_posts_a_crash_text(job, capsys):
    assert job.run("print('private'); raise ValueError('private')") == 0
    said = capsys.readouterr()
    assert "crashed (exit code 1)" in said.out
    assert "private" not in said.out + said.err


def test_the_job_says_when_it_is_not_installed(job, capsys):
    assert job.main() == 0
    assert "did not run (FileNotFoundError)" in capsys.readouterr().out


def write_csv(folder, name, rows):
    with (folder / name).open("w", newline="") as file:
        writer = csv.DictWriter(file, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


@pytest.fixture
def first(vault):
    """A snapshot in the first one's CSV form."""
    folder = vault / "library/snapshots/copilot/2030-02-28"
    folder.mkdir(parents=True)
    keys = ("type", "subtype", "mask_last4", "balance")
    flags = {"hidden": "false", "closed": "false", "is_manual": "false", "name": "Sample"}
    write_csv(
        folder,
        "accounts.csv",
        [
            dict(zip(keys, row, strict=True)) | flags
            for row in [
                ("depository", "checking", "0001", "90.10"),
                ("investment", "brokerage", "0002", "200"),
                ("depository", "savings", "0009", "5"),
            ]
        ],
    )
    keys = ("account_last4", "symbol", "security_type", "quantity")
    write_csv(
        folder,
        "holdings.csv",
        [
            dict(zip(keys, row, strict=True))
            for row in [("0002", "SMPL", "ETF", "1"), ("", "OLDX", "EQUITY", "3")]
        ],
    )
    write_csv(
        folder, "networth_history_all.csv", [{"date": "2030-03-01", "assets": "1", "debt": "0"}]
    )
    write_csv(folder, "transfers_2026_all.csv", [{"date": "x"}] * 6)
    write_csv(folder, "income_transactions_2026.csv", [{"date": "x"}] * 7)
    return "2030-02-28"


def test_the_comparison_names_each_difference_without_figures(vault, first, capsys):
    pull(vault, NOW, fake())
    assert main([first, TODAY]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "accounts: 3 before, 4 now",
        "  added: 2 (checking ..0004, credit card (no number))",
        "  gone: 1 (savings ..0009)",
        "  balance changed: 1 (checking ..0001)",
        "holdings: 2 before, 2 now",
        "  added: 1 (1 x CASH ..0002)",
        "  gone: 1 (1 x EQUITY (no number))",
        "  quantity changed: 1 (1 x ETF ..0002)",
        "net worth history: 1 days before, 2 now",
        "  days gone: 0",
        "  days restated: 1 (2030-03-01)",
        "balances add up to net worth: yes",
        "income transactions through 2030-02-28: 7 before, 7 now",
        "internal_transfer transactions through 2030-02-28: 6 before, 7 now",
    ]


def test_the_comparison_flags_totals_and_periods_that_do_not_match(vault):
    pull(vault, NOW, fake())
    good = load(vault, TODAY)
    empty = type(good)([], {}, {}, {})
    lines = compare(good, empty)
    assert "balances add up to net worth: NO" in lines
    assert "transaction counts: no shared period to compare" in lines
    short = type(good)(good.accounts[:1], good.holdings, good.history, good.counts)
    assert not totals_match(short)


def test_a_missing_or_broken_snapshot_stops_the_comparison(vault, capsys):
    assert main([TODAY, TODAY]) == 1
    assert "missing or incomplete" in capsys.readouterr().err
    pull(vault, NOW, fake())
    (vault / "library/snapshots/copilot" / TODAY / "holdings.json").write_text("{}")
    with pytest.raises(SnapshotError):
        load(vault, TODAY)
    assert main([]) == 2
    assert main(["../../x", TODAY]) == 2

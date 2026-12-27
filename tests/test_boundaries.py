"""Keep network code, AI code and the clock out of everything that handles tax figures."""

import ast
from pathlib import Path

import pytest

PACKAGE = Path(__file__).parent.parent / "axis"
# The only modules that may use the network or read the clock. The rest cannot import them.
ONLINE = {"axis.copilot", "axis.robinhood_login", "axis.tower", "axis.tower_sample"}
# What the rest may import. Adding a name here needs the owner's approval.
ALLOWED = {
    "collections",
    "contextlib",
    "csv",
    "dataclasses",
    "datetime",
    "decimal",
    "enum",
    "functools",
    "hashlib",
    "io",
    "itertools",
    "json",
    "operator",
    "os",
    "pathlib",
    "re",
    "sqlite3",
    "stat",
    "sys",
    "typing",
}
CLOCK = {"now", "today", "utcnow"}


def module_name(path):
    parts = path.relative_to(PACKAGE.parent).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


MODULES = {module_name(path): path for path in PACKAGE.rglob("*.py")}


def problems(source):
    found = []
    for node in ast.walk(ast.parse(source)):
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                found.append("relative import")
                continue
            names = [node.module]
            if node.module.split(".")[0] == "axis":
                names += [f"{node.module}.{alias.name}" for alias in node.names]
        elif isinstance(node, ast.Attribute) and node.attr in CLOCK:
            found.append(f"clock: {node.attr}")
        elif isinstance(node, ast.Name) and node.id == "__import__":
            found.append("import: __import__")
        for name in names:
            root = name.split(".")[0]
            if name in ONLINE or root not in ALLOWED | {"axis"}:
                found.append(f"import: {name}")
    return found


def test_online_modules_exist():
    assert MODULES.keys() >= ONLINE


@pytest.mark.parametrize("name", sorted(MODULES.keys() - ONLINE))
def test_module_stays_offline_and_ignores_the_clock(name):
    assert problems(MODULES[name].read_text()) == []


@pytest.mark.parametrize(
    "source",
    [
        "import anthropic",
        "import urllib.request",
        "from http import client",
        "import time",
        "from axis import robinhood_login",
        "from axis.tower import main",
        "from . import tower",
        "def f():\n    import socket",
        "__import__('socket')",
        "from datetime import date\ndate.today()",
        "import datetime\ndatetime.datetime.now()",
    ],
)
def test_the_check_catches(source):
    assert problems(source)

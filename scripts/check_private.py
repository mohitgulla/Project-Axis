#!/usr/bin/env python3
"""Block personal files, SSNs and full account numbers from git.

Default: check what is staged. With --all: check every tracked file.
Prints the file and line number only, never the matching text.
"""

import re
import subprocess
import sys

BLOCKED = re.compile(
    r"\.(pdf|png|jpe?g|heic|csv|xlsx?|zip|db|sqlite3?)$|(^|/)\.env|(^|/)Axis-Vault/", re.IGNORECASE
)
PATTERNS = {
    "SSN": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "long number (account or tax ID)": re.compile(r"(?<![\w.-])\d{9,17}(?![\w-])"),
}
SKIP_TEXT = {"uv.lock"}
# The Home Screen icon of Axis Tower. Allowed by exact path; every other image stays blocked.
ALLOWED = {"web/public/apple-touch-icon.png"}


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def problems(name: str, data: bytes) -> list[str]:
    """Return a description of each problem in one file."""
    if name in ALLOWED:
        return []
    if BLOCKED.search(name):
        return [f"{name}: file type or location is not allowed"]
    if name in SKIP_TEXT:
        return []
    if b"\0" in data:
        return [f"{name}: binary file"]
    found = []
    for number, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
        found += [f"{name}:{number}: {label}" for label, p in PATTERNS.items() if p.search(line)]
    return found


def main() -> int:
    if "--all" in sys.argv:
        names = git("ls-files", "-z")
    else:
        names = git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
    found = []
    for name in filter(None, names.decode().split("\0")):
        found += problems(name, git("show", f":{name}"))
    for item in found:
        print(f"BLOCKED {item}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

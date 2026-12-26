import importlib.util
from pathlib import Path

import pytest

from axis.mask import last4, mask_text

SCRIPT = Path(__file__).parents[1] / "scripts" / "check_private.py"
spec = importlib.util.spec_from_file_location("check_private", SCRIPT)
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)

# Built at run time so this file passes the check it tests.
FAKE_SSN = f"{0:03}-{0:02}-{0:04}"
FAKE_ACCOUNT = "1" * 5 + "2345"


@pytest.mark.parametrize("name", ["a.pdf", "x/b.CSV", "c.png", "d.db", ".env", "Axis-Vault/n.md"])
def test_personal_files_are_blocked(name):
    assert check.problems(name, b"")


@pytest.mark.parametrize("text", [FAKE_SSN, f"account {FAKE_ACCOUNT}"])
def test_numbers_are_blocked_without_being_printed(text):
    found = check.problems("notes.md", text.encode())
    assert found
    assert FAKE_SSN not in str(found) and FAKE_ACCOUNT not in str(found)


def test_only_the_app_icon_is_allowed():
    icon = "web/public/apple-touch-icon.png"
    assert check.problems(icon, b"\0") == []
    for name in (f"x/{icon}", f"{icon}.png", "web/public/other.png", "web/public/icon.jpg"):
        assert check.problems(name, b"")


def test_ordinary_text_passes():
    assert check.problems("notes.md", b"Sold 1,000 shares on 2026-01-02 in ..2345") == []


def test_masking():
    assert last4(FAKE_ACCOUNT) == "2345"
    assert mask_text(f"{FAKE_ACCOUNT} {FAKE_SSN}") == "..2345 <ssn>"

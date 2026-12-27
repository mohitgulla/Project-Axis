"""Cut account numbers to the last four digits and hide tax IDs."""

import re

_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_LONG = re.compile(r"\b\d{5,}(\d{4})\b")
# Letters and digits in one word of eight or more, with at least four digits.
_REFERENCE = re.compile(r"\b(?=[0-9]*[A-Za-z])(?=(?:[A-Za-z]*[0-9]){4})[A-Za-z0-9]{8,}\b")
# Nine or more digits, also when written in groups, or five or more in one run.
_DIGITS = re.compile(r"[0-9](?:[ .-]?[0-9]){8,}|[0-9]{5,}")


def last4(account: str) -> str:
    """Return only the last four characters of an account number."""
    return account.strip()[-4:]


def mask_reference(text: str) -> str:
    """Hide reference codes in a transaction's description and cut long numbers to four digits."""
    return _DIGITS.sub(lambda m: re.sub(r"[^0-9]", "", m[0])[-4:], _REFERENCE.sub("[ref]", text))


def mask_text(text: str) -> str:
    """Hide SSNs and shorten runs of nine or more digits to their last four."""
    return _LONG.sub(r"..\1", _SSN.sub("<ssn>", text))

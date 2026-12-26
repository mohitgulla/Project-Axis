"""Cut account numbers to the last four digits and hide tax IDs."""

import re

_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_LONG = re.compile(r"\b\d{5,}(\d{4})\b")


def last4(account: str) -> str:
    """Return only the last four characters of an account number."""
    return account.strip()[-4:]


def mask_text(text: str) -> str:
    """Hide SSNs and shorten runs of nine or more digits to their last four."""
    return _LONG.sub(r"..\1", _SSN.sub("<ssn>", text))

"""Print the open tax items as JSON, without their detail text.

Runs as its own process so the vault path is never set in the gateway's environment.
The detail column holds figures. It is never read into the output.
"""

import csv
import json
import sys

from axis.mask import mask_text
from axis.vault import VaultError, open_vault


def load() -> list[dict]:
    """Return year, id, topic and settled_by for every open item, oldest year first."""
    items = []
    for path in sorted(open_vault().glob("tax/[0-9][0-9][0-9][0-9]/open_items.csv")):
        with path.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                if row["status"].strip().lower() != "open":
                    continue
                item = {k: mask_text(row[k].strip()) for k in ("id", "topic", "settled_by")}
                items.append({"year": path.parent.name, **item})
    return items


if __name__ == "__main__":
    try:
        print(json.dumps(load()))
    except (VaultError, OSError, KeyError, AttributeError) as exc:
        # The type only: a message could quote a row.
        print(type(exc).__name__, file=sys.stderr)
        sys.exit(1)

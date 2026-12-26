"""The Axis database: one SQLite file in the vault's `db/` folder, open to the owner only."""

import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

DB_NAME = "axis.db"


class ImportStopped(RuntimeError):
    """The files cannot be loaded safely. The message holds no value from a file."""


def db_path(vault: Path) -> Path:
    return vault / "db" / DB_NAME


@contextmanager
def transaction(vault: Path) -> Iterator[sqlite3.Connection]:
    """Yield a connection. Everything inside is saved together, or not at all."""
    path = db_path(vault)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    path.parent.chmod(0o700)
    os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
    path.chmod(0o600)  # SQLite gives its journal file the same permissions
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")

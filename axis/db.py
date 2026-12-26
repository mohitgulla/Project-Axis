"""The Axis database: one SQLite file in the vault's `db/` folder, open to the owner only."""

import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from axis.migrations import MIGRATIONS

DB_NAME = "axis.db"


class ImportStopped(RuntimeError):
    """The files cannot be loaded safely. The message holds no value from a file."""


def db_path(vault: Path) -> Path:
    return vault / "db" / DB_NAME


def upgrade(conn: sqlite3.Connection) -> None:
    """Run the steps this database has not had yet, inside the caller's transaction."""
    done = conn.execute("PRAGMA user_version").fetchone()[0]
    if done > len(MIGRATIONS):
        raise ImportStopped("the database was made by a newer version of Axis; update the code")
    for number, step in enumerate(MIGRATIONS[done:], done + 1):
        for statement in step:
            conn.execute(statement)
        conn.execute(f"PRAGMA user_version = {number}")


@contextmanager
def transaction(vault: Path) -> Iterator[sqlite3.Connection]:
    """Yield a connection to an up-to-date database. All of it is saved, or none of it."""
    path = db_path(vault)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    path.parent.chmod(0o700)
    os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
    path.chmod(0o600)  # SQLite gives its journal file the same permissions
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        try:
            upgrade(conn)
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")

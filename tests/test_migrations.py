import hashlib
import sqlite3

import pytest

from axis import db
from axis.db import ImportStopped, db_path, transaction
from axis.migrations import MIGRATIONS

# Add the hash of each new step. Never change one that is already here.
MERGED = [
    "6c446f1bddc1a5d9b7d805845ce8cee89bd412c664eabf9d648d690e4e33dc42",
]


def read(vault, query):
    conn = sqlite3.connect(db_path(vault))
    try:
        return conn.execute(query).fetchall()
    finally:
        conn.close()


def make_old_database(vault):
    """A database from before steps existed: the first tables, one row and no step count."""
    db_path(vault).parent.mkdir()
    conn = sqlite3.connect(db_path(vault))
    for statement in MIGRATIONS[0]:
        conn.execute(statement)
    conn.execute("INSERT INTO activity_file (sha256, path, account) VALUES ('a', 'b', '0000')")
    conn.commit()
    conn.close()


def test_merged_steps_never_change():
    hashes = [hashlib.sha256("\n".join(step).encode()).hexdigest() for step in MIGRATIONS]
    assert hashes == MERGED


def test_new_database_gets_every_step(tmp_path):
    with transaction(tmp_path):
        pass
    assert read(tmp_path, "PRAGMA user_version") == [(len(MIGRATIONS),)]


def test_old_database_keeps_its_rows_through_a_table_change(tmp_path, monkeypatch):
    make_old_database(tmp_path)
    change = ("ALTER TABLE activity_file ADD COLUMN note TEXT NOT NULL DEFAULT ''",)
    monkeypatch.setattr(db, "MIGRATIONS", (*MIGRATIONS, change))
    for _ in range(2):  # the second run has nothing to do
        with transaction(tmp_path):
            pass
    assert read(tmp_path, "SELECT account, note FROM activity_file") == [("0000", "")]
    assert read(tmp_path, "PRAGMA user_version") == [(len(MIGRATIONS) + 1,)]


def test_failed_step_changes_nothing(tmp_path, monkeypatch):
    make_old_database(tmp_path)
    before = db_path(tmp_path).read_bytes()
    broken = ("DELETE FROM activity_file", "not sql")
    monkeypatch.setattr(db, "MIGRATIONS", (*MIGRATIONS, broken))
    with pytest.raises(sqlite3.OperationalError), transaction(tmp_path):
        pass
    assert db_path(tmp_path).read_bytes() == before


def test_database_from_newer_code_is_refused(tmp_path, monkeypatch):
    with transaction(tmp_path):
        pass
    monkeypatch.setattr(db, "MIGRATIONS", ())
    with pytest.raises(ImportStopped, match="newer version"), transaction(tmp_path):
        pass

"""SQLite connections, explicit schema creation and managed transactions."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path

from src.config import get_db_path


def connect_db(db_path: str | Path | None = None) -> sqlite3.Connection:
    """Open a database with named rows and foreign keys enabled.

    Missing parent directories are created for file databases. Opening a
    connection does not initialize the schema or commit application writes.
    The caller owns the returned connection and must close it.
    """
    target: str | Path
    if str(db_path) == ":memory:":
        target = ":memory:"
    else:
        target = get_db_path(db_path)
        target.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(target, timeout=5.0)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        if target != ":memory:":
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = FULL")
        if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise RuntimeError("SQLite foreign-key enforcement is unavailable")
    except BaseException:
        connection.close()
        raise
    return connection


def connect_readonly(db_path: str | Path | None = None, *, timeout: float = 5.0) -> sqlite3.Connection:
    """Open an existing file for inspection; never create a missing database."""
    connection = sqlite3.connect(get_db_path(db_path).as_uri() + "?mode=ro", uri=True, timeout=timeout)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA query_only = ON")
    return connection


def initialize_database(connection: sqlite3.Connection) -> None:
    """Apply schema.sql to an empty database; existing databases are refused.

    This is initial creation, not a migration or a startup check. Reject pending
    transactions because sqlite3.executescript() would commit them implicitly.
    The SQL script owns its creation transaction; roll it back on failure.
    """
    if connection.in_transaction:
        raise RuntimeError("Finish the active transaction before initialization")
    existing = connection.execute(
        "SELECT name FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*' LIMIT 1"
    ).fetchone()
    if existing is not None:
        raise RuntimeError("Schema initialization requires an empty database")

    schema = files("src.db").joinpath("schema.sql").read_text(encoding="utf-8")
    try:
        connection.executescript(schema)
    except BaseException:
        connection.rollback()
        raise


@contextmanager
def db_connection(db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """Commit on success, roll back on error, and always close the connection.

    Use one context per unit of work. Unlike sqlite3.Connection's own context
    manager, this helper also closes the connection when the block exits.
    Schema creation remains an explicit call to initialize_database().
    """
    connection = connect_db(db_path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()

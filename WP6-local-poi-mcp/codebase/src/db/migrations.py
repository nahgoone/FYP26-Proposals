"""Transactional upgrade of the uploaded five-table schema, version 0 to 1."""

import sqlite3
from functools import lru_cache
from importlib.resources import files

TABLES = {"pois", "poi_sources", "receipts", "poi_observations", "observation_decisions"}
SCHEMA_VERSION = 1
INDEXES = {
    "idx_poi_sources_poi": ("poi_id",),
    "idx_observations_source": ("provider_id", "provider_record_id"),
    "idx_decisions_poi": ("poi_id",),
    "idx_observations_expiry": ("expires_at",),
    "idx_observations_assigned": ("poi_id", "batch_id", "observation_id"),
    "idx_receipts_replay_until": ("replay_until",),
}


def _shape(connection: sqlite3.Connection, table: str) -> tuple:
    # Table names come exclusively from the constant above.
    columns = tuple(tuple(row) for row in connection.execute(f"PRAGMA table_info({table})"))
    keys = tuple(tuple(row) for row in connection.execute(f"PRAGMA foreign_key_list({table})"))
    strict = next(row[5] for row in connection.execute("PRAGMA table_list") if row[1] == table)
    return columns, keys, strict


@lru_cache(maxsize=1)
def _expected() -> dict:
    connection = sqlite3.connect(":memory:")
    try:
        connection.executescript(files("src.db").joinpath("schema.sql").read_text(encoding="utf-8"))
        return {table: _shape(connection, table) for table in TABLES}
    finally:
        connection.close()


def _validate(connection: sqlite3.Connection, legacy: bool = False, *, check_rows: bool = True) -> None:
    actual_tables = {row[0] for row in connection.execute(
        "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT GLOB 'sqlite_*'"
    )}
    if actual_tables != TABLES:
        raise RuntimeError("Unrecognized database schema; migration refused")
    for table, (columns, keys, strict) in _expected().items():
        if legacy and table == "receipts":
            columns = tuple(row for row in columns if row[1] not in {"input_hash", "receipt_json", "replay_until"})
        if _shape(connection, table) != (columns, keys, strict):
            raise RuntimeError("Database schema does not match the supported layout")
    for name, expected_columns in INDEXES.items():
        if legacy and name in {"idx_observations_expiry", "idx_observations_assigned", "idx_receipts_replay_until"}:
            continue
        actual_columns = tuple(row[2] for row in connection.execute(f"PRAGMA index_info({name})"))
        if actual_columns != expected_columns:
            raise RuntimeError("Database indexes do not match the supported layout")
    if check_rows and connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise RuntimeError("Database has foreign-key violations; migration refused")


def require_current_schema(connection: sqlite3.Connection) -> None:
    if connection.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
        raise RuntimeError("Database migration is required")
    _validate(connection, check_rows=False)


def migrate_database(connection: sqlite3.Connection) -> bool:
    """Upgrade an existing version-0 database; return whether it changed."""
    if connection.in_transaction:
        raise RuntimeError("Finish the active transaction before migration")
    connection.execute("BEGIN IMMEDIATE")
    try:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION:
            _validate(connection)
            connection.commit()
            return False
        if version != 0:
            raise RuntimeError("Unsupported database schema version")
        _validate(connection, legacy=True)
        connection.execute("ALTER TABLE receipts ADD COLUMN input_hash TEXT CHECK "
                           "(input_hash IS NULL OR (length(input_hash)=71 AND input_hash GLOB 'sha256:*'))")
        connection.execute("ALTER TABLE receipts ADD COLUMN receipt_json TEXT CHECK "
                           "(receipt_json IS NULL OR CASE WHEN json_valid(receipt_json) "
                           "THEN json_type(receipt_json)='object' ELSE 0 END)")
        connection.execute("ALTER TABLE receipts ADD COLUMN replay_until TEXT")
        connection.execute("CREATE INDEX idx_observations_expiry ON poi_observations (expires_at)")
        connection.execute("CREATE INDEX idx_observations_assigned ON observation_decisions (poi_id, batch_id, observation_id)")
        connection.execute("CREATE INDEX idx_receipts_replay_until ON receipts (replay_until)")
        connection.execute("PRAGMA user_version = 1")
        _validate(connection)
        connection.commit()
        return True
    except BaseException:
        connection.rollback()
        raise

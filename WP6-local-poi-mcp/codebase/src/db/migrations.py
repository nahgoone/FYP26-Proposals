"""Transactional upgrade of the uploaded five-table schema, version 0 to 1."""

# Student A proposal (commit 2): this module now upgrades version 0 to 1 (as
# before) and then version 1 to 2 (new), in one transaction. The version 1
# layout is checked against schema_v1.sql, an unchanged copy of the version 1
# schema; the current layout is checked against schema.sql as before.
# See docs/student-a-proposals.md, "Schema version 2".

import sqlite3
from functools import lru_cache
from importlib.resources import files

# Student A proposal (commit 2): two new tables and SCHEMA_VERSION 2.
# Original: TABLES = {"pois", "poi_sources", "receipts", "poi_observations",
#                     "observation_decisions"}; SCHEMA_VERSION = 1
TABLES_V1 = {"pois", "poi_sources", "receipts", "poi_observations", "observation_decisions"}
TABLES = TABLES_V1 | {"poi_merge_audit", "poi_match_index"}
SCHEMA_VERSION = 2
INDEXES_V1 = {
    "idx_poi_sources_poi": ("poi_id",),
    "idx_observations_source": ("provider_id", "provider_record_id"),
    "idx_decisions_poi": ("poi_id",),
    "idx_observations_expiry": ("expires_at",),
    "idx_observations_assigned": ("poi_id", "batch_id", "observation_id"),
    "idx_receipts_replay_until": ("replay_until",),
}
# Student A proposal (commit 2): indexes added in version 2.
INDEXES = {
    **INDEXES_V1,
    "idx_match_source": ("provider_id", "provider_record_id", "version"),
    "idx_match_exact_name": ("exact_name_key",),
    "idx_match_token_name": ("token_name_key",),
    "idx_match_address": ("street", "house_number"),
    "idx_match_postcode": ("postcode",),
    "idx_match_phone": ("phone_key",),
    "idx_match_website": ("website_key",),
    "idx_match_point": ("latitude", "longitude"),
    "idx_match_fallback": ("fallback_key",),
    "idx_audit_observation": ("batch_id", "observation_id"),
}


def _shape(connection: sqlite3.Connection, table: str) -> tuple:
    # Table names come exclusively from the constant above.
    columns = tuple(tuple(row) for row in connection.execute(f"PRAGMA table_info({table})"))
    keys = tuple(tuple(row) for row in connection.execute(f"PRAGMA foreign_key_list({table})"))
    strict = next(row[5] for row in connection.execute("PRAGMA table_list") if row[1] == table)
    return columns, keys, strict


# Student A proposal (commit 2): the expected layout per schema file.
# Original: _expected() read schema.sql only.
@lru_cache(maxsize=2)
def _expected(schema_file: str = "schema.sql") -> dict:
    connection = sqlite3.connect(":memory:")
    try:
        connection.executescript(files("src.db").joinpath(schema_file).read_text(encoding="utf-8"))
        tables = TABLES if schema_file == "schema.sql" else TABLES_V1
        return {table: _shape(connection, table) for table in tables}
    finally:
        connection.close()


def _validate(connection: sqlite3.Connection, legacy: bool = False, *, check_rows: bool = True,
              version: int = SCHEMA_VERSION) -> None:
    # Student A proposal (commit 2): `version` selects the layout to check
    # (1 = schema_v1.sql, 2 = schema.sql). Version 0 ("legacy") is checked
    # against version 1, as before.
    if legacy:
        version = 1
    tables, indexes = (TABLES, INDEXES) if version == SCHEMA_VERSION else (TABLES_V1, INDEXES_V1)
    actual_tables = {row[0] for row in connection.execute(
        "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT GLOB 'sqlite_*'"
    )}
    if actual_tables != tables:
        raise RuntimeError("Unrecognized database schema; migration refused")
    expected = _expected("schema.sql" if version == SCHEMA_VERSION else "schema_v1.sql")
    for table, (columns, keys, strict) in expected.items():
        if legacy and table == "receipts":
            columns = tuple(row for row in columns if row[1] not in {"input_hash", "receipt_json", "replay_until"})
        if _shape(connection, table) != (columns, keys, strict):
            raise RuntimeError("Database schema does not match the supported layout")
    for name, expected_columns in indexes.items():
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


def _upgrade_0_to_1(connection: sqlite3.Connection) -> None:
    """The original version 0 -> 1 steps, unchanged."""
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
    _validate(connection, version=1)


def _schema_statement(name: str) -> str:
    """One CREATE statement from schema.sql, by table or index name."""
    connection = sqlite3.connect(":memory:")
    try:
        connection.executescript(files("src.db").joinpath("schema.sql").read_text(encoding="utf-8"))
        return connection.execute("SELECT sql FROM sqlite_schema WHERE name = ?", (name,)).fetchone()[0]
    finally:
        connection.close()


# Student A proposal (commit 2): the version 1 -> 2 upgrade. Every row is
# kept. SQLite cannot change a column rule in place, so observation_decisions
# is rebuilt: a new table is created, the rows are copied, the old table is
# dropped and the new one renamed. Nothing references observation_decisions,
# so dropping it inside the transaction is safe with foreign keys on.
# See docs/student-a-proposals.md, "Schema version 2".
def _upgrade_1_to_2(connection: sqlite3.Connection) -> None:
    connection.execute("ALTER TABLE pois ADD COLUMN status TEXT NOT NULL DEFAULT 'normal' "
                       "CHECK (status IN ('normal', 'unresolved'))")
    connection.execute("ALTER TABLE pois ADD COLUMN possible_duplicate_of TEXT CHECK "
                       "(possible_duplicate_of IS NULL OR length(trim(possible_duplicate_of)) > 0)")
    connection.execute(_schema_statement("poi_merge_audit"))
    new_decisions = _schema_statement("observation_decisions").replace(
        "CREATE TABLE observation_decisions", "CREATE TABLE observation_decisions_v2", 1)
    connection.execute(new_decisions)
    connection.execute(
        "INSERT INTO observation_decisions_v2 "
        "(batch_id, observation_id, poi_id, decision, confidence, merge_audit_id) "
        "SELECT batch_id, observation_id, poi_id, decision, confidence, merge_audit_id "
        "FROM observation_decisions")
    connection.execute("DROP TABLE observation_decisions")
    connection.execute("ALTER TABLE observation_decisions_v2 RENAME TO observation_decisions")
    for name in ("idx_decisions_poi", "idx_observations_assigned"):
        connection.execute(_schema_statement(name))
    connection.execute(_schema_statement("poi_match_index"))
    for name in INDEXES:
        if name not in INDEXES_V1:
            connection.execute(_schema_statement(name))
    connection.execute("PRAGMA user_version = 2")


def migrate_database(connection: sqlite3.Connection) -> bool:
    """Upgrade an existing version-0 or version-1 database; return whether it changed."""
    if connection.in_transaction:
        raise RuntimeError("Finish the active transaction before migration")
    connection.execute("BEGIN IMMEDIATE")
    try:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION:
            _validate(connection)
            connection.commit()
            return False
        # Student A proposal (commit 2): version 0 goes through 1 to 2;
        # version 1 is checked against schema_v1.sql, then upgraded.
        # Original: only version 0 was accepted here.
        if version == 0:
            _upgrade_0_to_1(connection)
        elif version == 1:
            _validate(connection, version=1)
        else:
            raise RuntimeError("Unsupported database schema version")
        _upgrade_1_to_2(connection)
        _validate(connection)
        connection.commit()
        return True
    except BaseException:
        connection.rollback()
        raise

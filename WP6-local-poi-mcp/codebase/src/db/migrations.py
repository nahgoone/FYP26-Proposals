"""Transactional upgrades to the current schema defined in schema.sql.

Older database layouts are identified by frozen structural fingerprints. They
are not executable SQL resources: schema.sql is the only maintained schema file.
Migrations preserve existing rows; they do not rerun matching on old evidence.
"""

import hashlib
import json
import sqlite3
from functools import lru_cache
from importlib.resources import files

TABLES_V1 = {
    "pois",
    "poi_sources",
    "receipts",
    "poi_observations",
    "observation_decisions",
}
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
# Indexes added in version 2.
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
    columns = tuple(
        tuple(row) for row in connection.execute(f"PRAGMA table_info({table})")
    )
    keys = tuple(
        tuple(row) for row in connection.execute(f"PRAGMA foreign_key_list({table})")
    )
    strict = next(
        row[5] for row in connection.execute("PRAGMA table_list") if row[1] == table
    )
    return columns, keys, strict


# Frozen SHA-256 signatures of the original v0/v1 table layouts, obtained
# from the retired schema and its v0 variant. The signatures cover column
# order, type, nullability, defaults, primary/foreign keys and STRICT flags
# (the same structural checks as before). Do not recalculate them from v2:
# older versions must stay identifiable if the current schema changes again.
LEGACY_LAYOUT_HASHES = {
    0: "05fc72176e66edb06025cc1aaa70c4d7902a89ff1e9c2ce97ab4b82a575dc005",
    1: "265d0cd63ab2a5453133f3be02149e17f71c66f3acd6f0fae2e69161d3ef7a53",
}
INDEXES_V0 = {
    name: columns
    for name, columns in INDEXES_V1.items()
    if name
    not in {
        "idx_observations_expiry",
        "idx_observations_assigned",
        "idx_receipts_replay_until",
    }
}


def _layout_hash(connection: sqlite3.Connection, tables: set[str]) -> str:
    layout = {table: _shape(connection, table) for table in tables}
    encoded = json.dumps(layout, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@lru_cache(maxsize=1)
def _expected() -> dict:
    """Read the current schema layout from the sole packaged SQL file."""
    connection = sqlite3.connect(":memory:")
    try:
        connection.executescript(
            files("src.db").joinpath("schema.sql").read_text(encoding="utf-8")
        )
        return {table: _shape(connection, table) for table in TABLES}
    finally:
        connection.close()


def _validate(
    connection: sqlite3.Connection,
    *,
    check_rows: bool = True,
    version: int = SCHEMA_VERSION,
) -> None:
    if version == SCHEMA_VERSION:
        tables, indexes = TABLES, INDEXES
    elif version in LEGACY_LAYOUT_HASHES:
        tables = TABLES_V1
        indexes = INDEXES_V0 if version == 0 else INDEXES_V1
    else:
        raise RuntimeError("Unsupported database schema version")

    actual_tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT GLOB 'sqlite_*'"
        )
    }
    if actual_tables != tables:
        raise RuntimeError("Unrecognized database schema; migration refused")
    if version == SCHEMA_VERSION:
        for table, expected_shape in _expected().items():
            if _shape(connection, table) != expected_shape:
                raise RuntimeError(
                    "Database schema does not match the supported layout"
                )
    elif _layout_hash(connection, tables) != LEGACY_LAYOUT_HASHES[version]:
        raise RuntimeError("Database schema does not match the supported layout")

    for name, expected_columns in indexes.items():
        actual_columns = tuple(
            row[2] for row in connection.execute(f"PRAGMA index_info({name})")
        )
        if actual_columns != expected_columns:
            raise RuntimeError("Database indexes do not match the supported layout")
    if (
        check_rows
        and connection.execute("PRAGMA foreign_key_check").fetchone() is not None
    ):
        raise RuntimeError("Database has foreign-key violations; migration refused")


def require_current_schema(connection: sqlite3.Connection) -> None:
    if connection.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
        raise RuntimeError("Database migration is required")
    _validate(connection, check_rows=False)


def _upgrade_0_to_1(connection: sqlite3.Connection) -> None:
    """The original version 0 -> 1 steps, unchanged."""
    _validate(connection, version=0)
    connection.execute(
        "ALTER TABLE receipts ADD COLUMN input_hash TEXT CHECK "
        "(input_hash IS NULL OR (length(input_hash)=71 AND input_hash GLOB 'sha256:*'))"
    )
    connection.execute(
        "ALTER TABLE receipts ADD COLUMN receipt_json TEXT CHECK "
        "(receipt_json IS NULL OR CASE WHEN json_valid(receipt_json) "
        "THEN json_type(receipt_json)='object' ELSE 0 END)"
    )
    connection.execute("ALTER TABLE receipts ADD COLUMN replay_until TEXT")
    connection.execute(
        "CREATE INDEX idx_observations_expiry ON poi_observations (expires_at)"
    )
    connection.execute(
        "CREATE INDEX idx_observations_assigned ON observation_decisions (poi_id, batch_id, observation_id)"
    )
    connection.execute(
        "CREATE INDEX idx_receipts_replay_until ON receipts (replay_until)"
    )
    connection.execute("PRAGMA user_version = 1")
    _validate(connection, version=1)


def _schema_statement(name: str) -> str:
    """One CREATE statement from schema.sql, by table or index name."""
    connection = sqlite3.connect(":memory:")
    try:
        connection.executescript(
            files("src.db").joinpath("schema.sql").read_text(encoding="utf-8")
        )
        return connection.execute(
            "SELECT sql FROM sqlite_schema WHERE name = ?", (name,)
        ).fetchone()[0]
    finally:
        connection.close()


# Version 1 -> 2: existing rows are kept. SQLite cannot change a column rule in place, so observation_decisions
# is rebuilt: a new table is created, the rows are copied, the old table is
# dropped and the new one renamed. Nothing references observation_decisions,
# so dropping it inside the transaction is safe with foreign keys on.
# See docs/student-a-proposals.md, "Schema version 2".
def _upgrade_1_to_2(connection: sqlite3.Connection) -> None:
    connection.execute(
        "ALTER TABLE pois ADD COLUMN status TEXT NOT NULL DEFAULT 'normal' "
        "CHECK (status IN ('normal', 'unresolved'))"
    )
    connection.execute(
        "ALTER TABLE pois ADD COLUMN possible_duplicate_of TEXT CHECK "
        "(possible_duplicate_of IS NULL OR length(trim(possible_duplicate_of)) > 0)"
    )
    connection.execute(_schema_statement("poi_merge_audit"))
    new_decisions = _schema_statement("observation_decisions").replace(
        "CREATE TABLE observation_decisions", "CREATE TABLE observation_decisions_v2", 1
    )
    connection.execute(new_decisions)
    connection.execute(
        "INSERT INTO observation_decisions_v2 "
        "(batch_id, observation_id, poi_id, decision, confidence, merge_audit_id) "
        "SELECT batch_id, observation_id, poi_id, decision, confidence, merge_audit_id "
        "FROM observation_decisions"
    )
    connection.execute("DROP TABLE observation_decisions")
    connection.execute(
        "ALTER TABLE observation_decisions_v2 RENAME TO observation_decisions"
    )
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
        # Validate the legacy layout before any changes. Version 0 passes
        # through version 1; both upgrade steps share this transaction.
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

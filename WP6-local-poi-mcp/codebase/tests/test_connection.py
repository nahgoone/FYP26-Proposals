"""Check real connections, initialization, persistence and transaction cleanup."""

import sqlite3
from pathlib import Path

import pytest

from src.config import DEFAULT_DB_PATH, PROJECT_ROOT, get_db_path
from src.db.connection import connect_db, db_connection, initialize_database


def test_paths_are_anchored_to_codebase_even_from_another_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert PROJECT_ROOT == Path(__file__).resolve().parents[1]
    assert get_db_path() == DEFAULT_DB_PATH == PROJECT_ROOT / "src/db/runtime/local_poi.sqlite3"
    assert get_db_path("src/db/runtime/other.sqlite3") == DEFAULT_DB_PATH.with_name("other.sqlite3")
    assert get_db_path(tmp_path / "custom.sqlite3") == tmp_path / "custom.sqlite3"


def test_file_connections_create_parents_and_enable_foreign_keys_each_time(tmp_path):
    path = tmp_path / "nested" / "poi.sqlite3"
    with db_connection(path) as connection:
        assert path.exists()
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        initialize_database(connection)
        connection.execute(
            "INSERT INTO pois (poi_id, domain, canonical_name) VALUES ('p', 'restaurant', 'Cafe')"
        )
    with db_connection(path) as reopened:
        assert reopened.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        row = reopened.execute("SELECT * FROM pois").fetchone()
        assert row["canonical_name"] == "Cafe"
        with pytest.raises(sqlite3.IntegrityError):
            reopened.execute("INSERT INTO poi_sources VALUES ('google', 'abc', 'missing')")


def test_memory_connections_do_not_create_a_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with db_connection(":memory:") as connection:
        initialize_database(connection)
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        # Student A proposal (commit 2): two new tables (audit records and the
        # match index). See docs/student-a-proposals.md, changes 4 and 5.
        # Original: the five tables only.
        assert tables == {"pois", "poi_sources", "receipts", "poi_observations", "observation_decisions",
                          "poi_merge_audit", "poi_match_index"}
    assert not list(tmp_path.iterdir())


def test_managed_connection_rolls_back_failed_work_and_closes(tmp_path):
    path = tmp_path / "poi.sqlite3"
    with db_connection(path) as initial:
        initialize_database(initial)
    with pytest.raises(sqlite3.IntegrityError):
        with db_connection(path) as failed:
            failed.execute("INSERT INTO pois (poi_id, domain, canonical_name) VALUES ('p', 'restaurant', 'Cafe')")
            failed.execute("INSERT INTO poi_sources VALUES ('google', 'abc', 'missing')")
    with pytest.raises(sqlite3.ProgrammingError):
        failed.execute("SELECT 1")
    with db_connection(path) as reopened:
        assert reopened.execute("SELECT count(*) FROM pois").fetchone()[0] == 0
    with pytest.raises(sqlite3.ProgrammingError):
        reopened.execute("SELECT 1")


def test_initialization_refuses_existing_schema_without_changing_data():
    with db_connection(":memory:") as connection:
        initialize_database(connection)
        connection.execute("INSERT INTO pois (poi_id, domain, canonical_name) VALUES ('p', 'restaurant', 'Cafe')")
        connection.commit()
        with pytest.raises(RuntimeError, match="empty database"):
            initialize_database(connection)
        assert connection.execute("SELECT count(*) FROM pois").fetchone()[0] == 1


def test_initialization_does_not_commit_an_existing_transaction():
    with db_connection(":memory:") as connection:
        connection.execute("CREATE TABLE unrelated (value TEXT)")
        connection.execute("INSERT INTO unrelated VALUES ('uncommitted')")
        with pytest.raises(RuntimeError, match="active transaction"):
            initialize_database(connection)
        connection.rollback()
        assert connection.execute("SELECT count(*) FROM unrelated").fetchone()[0] == 0


def test_failed_initialization_rolls_back_partial_schema(tmp_path, monkeypatch):
    # Supply a broken packaged schema to exercise the real executescript failure.
    schema_dir = tmp_path / "broken-package"
    schema_dir.mkdir()
    (schema_dir / "schema.sql").write_text("BEGIN; CREATE TABLE partial (id TEXT); INVALID SQL; COMMIT;")
    monkeypatch.setattr("src.db.connection.files", lambda package: schema_dir)
    connection = connect_db(":memory:")
    try:
        with pytest.raises(sqlite3.OperationalError):
            initialize_database(connection)
        assert not connection.in_transaction
        assert connection.execute("SELECT name FROM sqlite_schema").fetchall() == []
    finally:
        connection.close()

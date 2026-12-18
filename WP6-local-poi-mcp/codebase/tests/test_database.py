"""Exercise actual SQLite keys and constraints without a running service."""

import json
import sqlite3
from importlib.resources import files
from pathlib import Path

import pytest

from src.models.contracts import POIObservationBatchV1


@pytest.fixture
def db():
    connection = sqlite3.connect(":memory:")
    connection.executescript(files("src.db").joinpath("schema.sql").read_text())
    yield connection
    connection.close()


def insert_receipt(db, batch_id="batch_001"):
    db.execute(
        """INSERT INTO receipts
        (batch_id, input_schema_version, receipt_schema_version, request_id,
         captured_at, query_context_json, status, counts_json, committed_at)
        VALUES (?, 'poi-observation-batch/1.0', 'poi-ingest-receipt/1.0',
                'request_001', '2026-08-20T10:30:00Z', '{"domain":"restaurant"}',
                'committed', '{}', '2026-08-20T10:30:01Z')""",
        (batch_id,),
    )


def insert_observation(db, batch_id="batch_001", observation_id="gmap:place:abc",
                       provider="google", record="abc"):
    db.execute(
        """INSERT INTO poi_observations
        (batch_id, observation_id, provider_id, provider_record_id, tool_name,
         observed_at, name, raw_payload_hash, retention_class)
        VALUES (?, ?, ?, ?, 'gmap.search', '2026-08-20T10:29:58Z',
                'Example Cafe', 'sha256:example', 'derived-fields-30d')""",
        (batch_id, observation_id, provider, record),
    )


def seed(db):
    insert_receipt(db)
    db.execute("INSERT INTO pois (poi_id, domain, canonical_name) VALUES ('poi_001', 'restaurant', 'Example Cafe')")
    db.execute("INSERT INTO poi_sources VALUES ('google', 'abc', 'poi_001')")
    insert_observation(db)


def test_exactly_five_tables_and_foreign_keys_enabled(db):
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    # Student A proposal (commit 2): two new tables (audit records and the
    # match index), so seven in all. See docs/student-a-proposals.md, changes 4 and 5.
    # Original: the five tables only.
    assert tables == {"pois", "poi_sources", "receipts", "poi_observations", "observation_decisions",
                      "poi_merge_audit", "poi_match_index"}
    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_observation_requires_receipt_and_exact_provider_pair(db):
    db.execute("INSERT INTO poi_sources VALUES ('google', 'abc', NULL)")
    with pytest.raises(sqlite3.IntegrityError):
        insert_observation(db)  # No receipt yet.
    insert_receipt(db)
    db.execute("INSERT INTO poi_sources VALUES ('yelp', 'xyz', NULL)")
    with pytest.raises(sqlite3.IntegrityError):
        insert_observation(db, provider="google", record="xyz")
    insert_observation(db)


def test_provider_identity_is_composite_and_nullable_mapping_is_allowed(db):
    db.execute("INSERT INTO poi_sources VALUES ('google', 'abc', NULL)")
    db.execute("INSERT INTO poi_sources VALUES ('yelp', 'abc', NULL)")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO poi_sources VALUES ('google', 'abc', NULL)")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO poi_sources VALUES ('google', 'def', 'missing')")


def test_same_observation_id_can_recur_in_different_batch(db):
    seed(db)
    insert_receipt(db, "batch_002")
    insert_observation(db, "batch_002")
    assert db.execute("SELECT count(*) FROM poi_observations").fetchone()[0] == 2
    with pytest.raises(sqlite3.IntegrityError):
        insert_observation(db, "batch_002")


def test_decision_uses_both_parts_of_observation_key(db):
    seed(db)
    insert_receipt(db, "batch_002")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO observation_decisions VALUES ('batch_002', 'gmap:place:abc', 'poi_001', 'exact_provider_id', 1, NULL)")
    db.execute("INSERT INTO observation_decisions VALUES ('batch_001', 'gmap:place:abc', 'poi_001', 'exact_provider_id', 1, NULL)")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO observation_decisions VALUES ('batch_001', 'gmap:place:abc', NULL, 'ambiguous', 0.5, NULL)")


def test_unresolved_source_observation_and_decision_can_all_be_retained(db):
    insert_receipt(db)
    db.execute("INSERT INTO poi_sources VALUES ('google', 'abc', NULL)")
    insert_observation(db)
    db.execute("INSERT INTO observation_decisions VALUES ('batch_001', 'gmap:place:abc', NULL, 'ambiguous', 0.5, NULL)")
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("column,value", [
    ("categories_json", "broken json"), ("categories_json", '{}'),
    ("categories_json", 'null'), ("latitude", 91),
    ("latitude", 1.3),  # Partial coordinates are invalid.
])
def test_poi_constraints_reject_bad_data(db, column, value):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(f"INSERT INTO pois (poi_id, domain, canonical_name, {column}) VALUES ('p', 'restaurant', 'Cafe', ?)", (value,))


@pytest.mark.parametrize("statement", [
    "UPDATE poi_observations SET rank = 0",
    "UPDATE poi_observations SET reviews_count = -1",
    "UPDATE poi_observations SET price_level = 'expensive'",
    "UPDATE poi_observations SET extensions_json = '[]'",
    "UPDATE receipts SET committed_at = NULL",
    "UPDATE receipts SET warnings_json = '{}'",
    "UPDATE receipts SET batch_id = NULL",
    "UPDATE poi_sources SET provider_record_id = NULL",
])
def test_storage_constraints(db, statement):
    seed(db)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(statement)


# Student A proposal (commit 2): an "ambiguous" decision may now select an
# (unresolved) place, so the first invalid case uses "rejected" instead.
# See docs/student-a-proposals.md, change 2. Original: ("poi_001", "ambiguous", 0.5)
@pytest.mark.parametrize("poi,decision,confidence", [
    ("poi_001", "rejected", 0.5), ("missing", "exact_provider_id", 1.0),
    ("poi_001", "exact_provider_id", 1.1),
])
def test_invalid_decisions_are_rejected(db, poi, decision, confidence):
    seed(db)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO observation_decisions VALUES ('batch_001', 'gmap:place:abc', ?, ?, ?, NULL)", (poi, decision, confidence))


def test_failed_transaction_rolls_back_parent_rows(db):
    with pytest.raises(sqlite3.IntegrityError):
        with db:
            insert_receipt(db)
            db.execute("INSERT INTO poi_sources VALUES ('google', 'abc', NULL)")
            insert_observation(db, provider="missing")
    assert db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM poi_sources").fetchone()[0] == 0


def test_parent_delete_does_not_silently_cascade(db):
    seed(db)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("DELETE FROM pois WHERE poi_id = 'poi_001'")


def test_validated_contract_maps_to_observation_columns(db):
    # This explicit mapping is test setup, not a repository implementation.
    fixture = Path(__file__).resolve().parents[1] / "synthetic-data/fixtures/example_batch.json"
    batch = POIObservationBatchV1.model_validate_json(fixture.read_text())
    values = batch.model_dump(mode="json")
    insert_receipt(db, batch.batch_id)
    row = values["observations"][0]
    db.execute("INSERT INTO poi_sources VALUES (?, ?, NULL)", (row["provider_id"], row["provider_record_id"]))
    row["batch_id"] = batch.batch_id
    coordinates = row.pop("coordinates")
    row.update(latitude=coordinates["latitude"], longitude=coordinates["longitude"])
    for key in ("categories", "field_presence", "extensions"):
        row[f"{key}_json"] = json.dumps(row.pop(key), allow_nan=False)
    columns = ", ".join(row)
    placeholders = ", ".join("?" for _ in row)
    db.execute(f"INSERT INTO poi_observations ({columns}) VALUES ({placeholders})", tuple(row.values()))
    stored = db.execute("SELECT rating, reviews_count, categories_json FROM poi_observations").fetchone()
    assert stored[:2] == (4.4, 120)
    assert json.loads(stored[2]) == ["cafe"]
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []

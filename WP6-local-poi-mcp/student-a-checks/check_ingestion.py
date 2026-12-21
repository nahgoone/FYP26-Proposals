"""Checks for the proposed storage changes (commit 2), on temporary databases.

1. The worked example through ingest_batch: decisions, places, audit records,
   match index rows and receipt counts.
2. The same unsure listing coming back finds its unresolved place (R1).
3. The plan rules ingestion now checks (each bad plan is refused, nothing written).
4. The same listing found by a search of another domain (the minimum
   cross-domain change, waiting for the supervisor).
5. The existing exact-ID resolver still works unchanged.
6. Upgrading version 0 and version 1 databases to version 2 keeps every row.
7. Expiry cleanup: index rows go with their records, audit records stay, and
   an unresolved place keeps its listing while the record is live.

Invented records only; no network; temporary databases only (deleted at the end).
Run from the repository root: python student-a-checks/check_ingestion.py
"""

import copy
import json
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import harness  # noqa: F401  (puts codebase/ on the import path)
import check_example
from src.db.connection import db_connection, initialize_database
from src.db.migrations import SCHEMA_VERSION, migrate_database, require_current_schema
from src.db.retention import purge_expired
from src.ingestion import ingest_batch
from src.resolution import SourceIdentityResolver, SuppliedPlanResolver
from src.resolution.staged import DEFAULT_POLICY, RepeatableIds, StagedResolver

NOW = datetime(2026, 12, 18, 2, 0, tzinfo=timezone.utc)
ok = fail = 0


def check(label, got, want):
    global ok, fail
    if got == want:
        ok += 1
    else:
        fail += 1
        print(f"FAIL {label}: got {got!r}, want {want!r}")


def new_db(folder, name):
    path = Path(folder) / name
    with db_connection(path) as connection:
        initialize_database(connection)
    return path


def rows(path, sql, params=()):
    with db_connection(path) as connection:
        return [tuple(r) for r in connection.execute(sql, params)]


def staged():
    return StagedResolver(DEFAULT_POLICY, ids=RepeatableIds(prefix="poi_"))


def obs(oid, pid, rid, name, address, lat, lon):
    return {
        "observation_id": oid,
        "rank": 1,
        "provider_id": pid,
        "provider_record_id": rid,
        "tool_name": "example.search",
        "observed_at": "2026-12-18T01:00:00Z",
        "name": name,
        "address": address,
        "coordinates": {"latitude": lat, "longitude": lon},
        "raw_payload_hash": "sha256:" + oid,
        "retention_class": "project-use",
    }


def batch(bid, domain, *observations):
    b = check_example.batch(bid, *observations)
    b["query_context"]["domain"] = domain
    return b


with tempfile.TemporaryDirectory() as tmp:
    # ---- 1. the worked example ---------------------------------------------------
    db = new_db(tmp, "example.sqlite3")
    resolver = staged()
    receipts = [
        ingest_batch(b, db, resolver=resolver, now=NOW) for b in check_example.BATCHES
    ]
    check(
        "example: both batches stored",
        [r.status for r in receipts],
        ["committed", "committed"],
    )
    check(
        "example: decisions",
        [(a.decision, a.poi_id, a.confidence) for r in receipts for a in r.assignments],
        [
            ("new_entity", "poi_0001", None),
            ("exact_provider_id", "poi_0001", None),
            ("match", "poi_0001", None),
            ("ambiguous", "poi_0002", None),
        ],
    )
    c = receipts[1].counts
    check(
        "example: batch 2 counts",
        (c.created_entities, c.linked_to_existing, c.ambiguous),
        (1, 2, 1),
    )
    check(
        "example: places and status",
        rows(
            db, "SELECT poi_id, status, possible_duplicate_of FROM pois ORDER BY poi_id"
        ),
        [("poi_0001", "normal", None), ("poi_0002", "unresolved", "poi_0001")],
    )
    check(
        "example: listings",
        rows(db, "SELECT provider_record_id, poi_id FROM poi_sources ORDER BY 1"),
        [
            ("g-noodle-1", "poi_0001"),
            ("y-noodle-1", "poi_0001"),
            ("y-noodle-2", "poi_0002"),
        ],
    )
    check(
        "example: one audit record per decision",
        rows(
            db, "SELECT count(*), count(DISTINCT observation_id) FROM poi_merge_audit"
        ),
        [(4, 4)],
    )
    check(
        "example: every decision links its audit record",
        rows(
            db,
            "SELECT count(*) FROM observation_decisions d JOIN poi_merge_audit a "
            "ON a.audit_id = d.merge_audit_id AND a.observation_id = d.observation_id",
        ),
        [(4,)],
    )
    audit_text = " ".join(
        r[0] for r in rows(db, "SELECT decision_json FROM poi_merge_audit")
    )
    check(
        "example: audit records hold no names or addresses",
        any(t in audit_text for t in ("Example Noodle", "Example St")),
        False,
    )
    check(
        "example: one index row per stored record",
        rows(db, "SELECT count(*) FROM poi_match_index"),
        [(4,)],
    )
    check(
        "example: the unsure record's place is hidden from live evidence",
        rows(
            db,
            "SELECT count(*) FROM observation_decisions WHERE decision = 'ambiguous' AND poi_id = 'poi_0002'",
        ),
        [(1,)],
    )
    check(
        "example: the database layout is version 2",
        rows(db, "PRAGMA user_version"),
        [(SCHEMA_VERSION,)],
    )

    # ---- 2. the unsure listing comes back -------------------------------------------
    again = batch(
        "example-batch-3",
        "restaurant",
        obs(
            "b3-yelp-2",
            "serpapi-yelp",
            "y-noodle-2",
            "Example Noodle House",
            "1 Example St, #02-05, Singapore 100001",
            1.300000,
            103.800100,
        ),
    )
    r3 = ingest_batch(again, db, resolver=resolver, now=NOW)
    check(
        "comes back: found by its listing ID, same unresolved place",
        [(a.decision, a.poi_id) for a in r3.assignments],
        [("exact_provider_id", "poi_0002")],
    )
    check("comes back: no new place", rows(db, "SELECT count(*) FROM pois"), [(2,)])
    check(
        "comes back: rule recorded",
        rows(
            db, "SELECT rule_id FROM poi_merge_audit WHERE observation_id='b3-yelp-2'"
        ),
        [("R1",)],
    )

    # ---- 3. plan rules ---------------------------------------------------------------
    good_db = new_db(tmp, "rules.sqlite3")
    b1 = check_example.BATCHES[0]
    ingest_batch(b1, good_db, resolver=staged(), now=NOW)
    b2 = check_example.BATCHES[1]
    with db_connection(good_db) as connection:
        from src.db.repository import Repository, ResolverView

        plan = (
            StagedResolver(DEFAULT_POLICY, ids=RepeatableIds(prefix="poi_", start=2))
            .resolve_detailed(b2, ResolverView(Repository(connection)))
            .plan_dict()
        )

    def refused(label, change):
        bad = copy.deepcopy(plan)
        change(bad)
        before = rows(good_db, "SELECT count(*) FROM poi_observations")
        receipt = ingest_batch(b2, good_db, resolver=SuppliedPlanResolver(bad), now=NOW)
        check(
            f"refused: {label}",
            (
                receipt.status,
                receipt.errors[0]["code"] if receipt.errors else None,
                rows(good_db, "SELECT count(*) FROM poi_observations") == before,
            ),
            ("rejected", "INVALID_RESOLUTION", True),
        )

    def to_normal(p):
        p["new_pois"][0]["status"] = "normal"

    refused("an ambiguous decision pointing to a normal place", to_normal)

    def ambiguous_on_stored_normal(p):
        p["assignments"][2]["poi_id"] = "poi_0001"
        p["audits"][2]["poi_id"] = "poi_0001"
        p["match_index"][2]["poi_id"] = "poi_0001"
        p["new_pois"] = []

    refused(
        "an ambiguous decision pointing to a stored normal place",
        ambiguous_on_stored_normal,
    )
    bad = copy.deepcopy(plan)
    bad["assignments"][2]["decision"] = "rejected"
    try:
        SuppliedPlanResolver(bad)
        check(
            "refused: a rejected decision that selects a place (shared model)",
            "accepted",
            "refused",
        )
    except ValueError:
        check(
            "refused: a rejected decision that selects a place (shared model)",
            "refused",
            "refused",
        )
    refused(
        "an audit record for the wrong record",
        lambda p: p["audits"][0].update(observation_id="b2-yelp-1"),
    )
    refused("a decision whose audit record is missing", lambda p: p["audits"].pop())
    refused(
        "an audit record no decision uses",
        lambda p: p["assignments"][0].update(merge_audit_id=None),
    )
    refused(
        "an index entry for another record's listing",
        lambda p: p["match_index"][1].update(observation_id="b2-yelp-2"),
    )
    refused(
        "an index entry with the wrong place",
        lambda p: p["match_index"][0].update(poi_id="poi_0002"),
    )
    refused(
        "two index entries for one record",
        lambda p: p["match_index"].append(copy.deepcopy(p["match_index"][0])),
    )
    refused(
        "a new place in another domain",
        lambda p: p["new_pois"][0].update(domain="hotel"),
    )
    good_receipt = ingest_batch(
        b2, good_db, resolver=SuppliedPlanResolver(plan), now=NOW
    )
    check("the unchanged plan is accepted", good_receipt.status, "committed")
    refused_again = ingest_batch(
        batch(
            "example-batch-2b",
            "restaurant",
            obs(
                "o-x",
                "serpapi-google-maps",
                "g-new",
                "Another Example",
                None,
                1.31,
                103.81,
            ),
        ),
        good_db,
        resolver=SuppliedPlanResolver(
            {
                "assignments": [
                    {
                        "observation_id": "o-x",
                        "poi_id": "poi_9",
                        "decision": "new_entity",
                        "confidence": None,
                        "merge_audit_id": plan["audits"][0]["merge_audit_id"],
                    }
                ],
                "new_pois": [{"poi_id": "poi_9", "domain": "restaurant"}],
                "audits": [
                    {**plan["audits"][0], "observation_id": "o-x", "poi_id": "poi_9"}
                ],
            }
        ),
        now=NOW,
    )
    check(
        "refused: an audit ID that is already stored", refused_again.status, "rejected"
    )

    # ---- 4. the same listing found by a search of another domain ---------------------
    cross = new_db(tmp, "cross.sqlite3")
    hotel = obs(
        "h-1",
        "openstreetmap",
        "way/77",
        "Example Lodge",
        "7 Example Road",
        1.32,
        103.82,
    )
    r_h = ingest_batch(
        batch("cross-1", "hotel", hotel), cross, resolver=staged(), now=NOW
    )
    seen_again = dict(hotel, observation_id="a-1")
    for name, res in (("staged", staged()), ("exact-ID", SourceIdentityResolver())):
        db_x = new_db(tmp, f"cross-{name}.sqlite3")
        ingest_batch(batch("cross-1", "hotel", hotel), db_x, resolver=res, now=NOW)
        r_a = ingest_batch(
            batch("cross-2", "attraction", seen_again), db_x, resolver=res, now=NOW
        )
        check(
            f"cross-domain ({name} resolver): same listing in an attraction search reuses the hotel place",
            (
                r_a.status,
                r_a.assignments[0].decision,
                r_a.assignments[0].poi_id
                == rows(db_x, "SELECT poi_id FROM poi_sources")[0][0],
            ),
            ("committed", "exact_provider_id", True),
        )
        check(
            f"cross-domain ({name} resolver): the place keeps its first domain",
            rows(db_x, "SELECT domain FROM pois"),
            [("hotel",)],
        )

    # ---- 5. the existing exact-ID resolver ------------------------------------------
    plain = new_db(tmp, "plain.sqlite3")
    r_p = [ingest_batch(b, plain, now=NOW) for b in check_example.BATCHES]
    check(
        "exact-ID resolver: stored, confidence 1.0, no audit records or index rows",
        (
            [r.status for r in r_p],
            {a.confidence for r in r_p for a in r.assignments},
            rows(plain, "SELECT count(*) FROM poi_merge_audit"),
            rows(plain, "SELECT count(*) FROM poi_match_index"),
        ),
        (["committed", "committed"], {1.0}, [(0,)], [(0,)]),
    )

    # ---- 6. upgrading older databases -----------------------------------------------
    for version in (1, 0):
        path = Path(tmp) / f"old-v{version}.sqlite3"
        connection = sqlite3.connect(path)
        connection.execute("PRAGMA foreign_keys = ON")
        initialize_database(connection)
        # Build an EMPTY old-layout fixture from the current schema. This
        # is test setup, not a downgrade command for an existing database.
        # The old decisions constraints must be restored before dropping
        # the new audit table; the legacy fingerprint is independent of
        # this fixture, so accidental structural drift is detected.
        connection.executescript("""
            BEGIN;
            DROP TABLE observation_decisions;
            DROP TABLE poi_match_index;
            DROP TABLE poi_merge_audit;
            ALTER TABLE pois DROP COLUMN possible_duplicate_of;
            ALTER TABLE pois DROP COLUMN status;
            CREATE TABLE observation_decisions (
                batch_id TEXT NOT NULL,
                observation_id TEXT NOT NULL,
                poi_id TEXT,
                decision TEXT NOT NULL CHECK (length(trim(decision)) > 0),
                confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
                merge_audit_id TEXT CHECK (
                    merge_audit_id IS NULL OR length(trim(merge_audit_id)) > 0
                ),
                PRIMARY KEY (batch_id, observation_id),
                FOREIGN KEY (batch_id, observation_id)
                    REFERENCES poi_observations (batch_id, observation_id),
                FOREIGN KEY (poi_id) REFERENCES pois (poi_id),
                CHECK (decision NOT IN ('ambiguous', 'rejected') OR poi_id IS NULL)
            ) STRICT;
            CREATE INDEX idx_decisions_poi ON observation_decisions (poi_id);
            CREATE INDEX idx_observations_assigned
                ON observation_decisions (poi_id, batch_id, observation_id);
            PRAGMA user_version = 1;
            COMMIT;
        """)
        if version == 0:  # the step 1 layout: no replay columns or later indexes
            connection.executescript(
                "BEGIN; DROP INDEX idx_observations_expiry; DROP INDEX idx_observations_assigned; "
                "DROP INDEX idx_receipts_replay_until; ALTER TABLE receipts DROP COLUMN replay_until; "
                "ALTER TABLE receipts DROP COLUMN receipt_json; ALTER TABLE receipts DROP COLUMN input_hash; "
                "PRAGMA user_version = 0; COMMIT;"
            )
        cols = (
            "batch_id, input_schema_version, receipt_schema_version, request_id, captured_at, "
            "query_context_json, status, counts_json, committed_at"
        )
        connection.execute(
            f"INSERT INTO receipts ({cols}) VALUES ('b', 'poi-observation-batch/1.0', "
            "'poi-ingest-receipt/1.0', 'r', 't', '{}', 'committed', '{}', 't')"
        )
        connection.execute(
            "INSERT INTO pois (poi_id, domain, canonical_name) VALUES ('p1', 'restaurant', 'Cafe')"
        )
        connection.execute("INSERT INTO poi_sources VALUES ('g', 'a', 'p1')")
        connection.execute(
            "INSERT INTO poi_observations (batch_id, observation_id, provider_id, provider_record_id, "
            "tool_name, observed_at, name, raw_payload_hash, retention_class) "
            "VALUES ('b', 'o', 'g', 'a', 't', 't', 'Cafe', 'h', 'x')"
        )
        connection.execute(
            "INSERT INTO observation_decisions VALUES ('b', 'o', 'p1', 'exact_provider_id', 1.0, NULL)"
        )
        connection.commit()
        connection.close()
        with db_connection(path) as connection:
            changed = migrate_database(connection)
            require_current_schema(connection)
            kept = [
                tuple(r)
                for r in connection.execute(
                    "SELECT d.decision, d.confidence, p.status FROM observation_decisions d JOIN pois p USING (poi_id)"
                )
            ]
        with db_connection(path) as connection:
            again = migrate_database(connection)
            counts = tuple(
                connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in (
                    "pois",
                    "poi_sources",
                    "receipts",
                    "poi_observations",
                    "observation_decisions",
                    "poi_match_index",
                    "poi_merge_audit",
                )
            )
            violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        check(
            f"upgrade from version {version}: changed, rows kept, then already current",
            (changed, kept, again),
            (True, [("exact_provider_id", 1.0, "normal")], False),
        )
        check(
            f"upgrade from version {version}: all old rows kept, empty new tables, no broken links",
            (counts, violations),
            ((1, 1, 1, 1, 1, 0, 0), []),
        )

    # ---- 7. expiry cleanup --------------------------------------------------------------
    with db_connection(db) as connection:
        connection.execute(
            "UPDATE poi_observations SET expires_at = '2026-12-19T00:00:00.000000Z' "
            "WHERE observation_id IN ('b1-google-1', 'b2-google-1', 'b2-yelp-1')"
        )
    purge_expired(db, now=datetime(2026, 12, 20, tzinfo=timezone.utc))
    check(
        "cleanup: index rows go with their records",
        rows(db, "SELECT observation_id FROM poi_match_index ORDER BY 1"),
        [("b2-yelp-2",), ("b3-yelp-2",)],
    )
    check(
        "cleanup: audit records are kept",
        rows(db, "SELECT count(*) FROM poi_merge_audit"),
        [(5,)],
    )
    check(
        "cleanup: the unresolved place keeps its live listing",
        rows(
            db, "SELECT poi_id FROM poi_sources WHERE provider_record_id = 'y-noodle-2'"
        ),
        [("poi_0002",)],
    )
    check("cleanup: no broken links", rows(db, "PRAGMA foreign_key_check"), [])

print(f"Ingestion checks: {ok} passed, {fail} failed")
sys.exit(1 if fail else 0)

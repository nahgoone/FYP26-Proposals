"""Local read-only previews and real WP6 ingestion for the adjacent codebase."""

import asyncio
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path
from time import perf_counter

FRONTEND = Path(__file__).resolve().parent
CODEBASE = FRONTEND.parent / "codebase"
sys.path.insert(0, str(CODEBASE))

from src.config import PROJECT_ROOT
from src.db.connection import connect_db, connect_readonly, initialize_database
from src.db.migrations import SCHEMA_VERSION, require_current_schema
from src.ingestion import ingest_batch
from src.resolution.staged import StagedResolver

# A separate DB for the v2 staged demo avoids old exact-ID-only rows with no
# match-index entries. Never migrate or delete the user's existing demo DB.
DB = FRONTEND / ".runtime" / "poi-demo-v2.sqlite3"
FIXTURES = PROJECT_ROOT / "synthetic-data" / "fixtures"
AS_OF = "2026-12-18T02:00:00Z"
STAGED_BATCHES = {
    "example-batch-1": "1 · Seed the noodle house (Google)",
    "example-batch-2": "2 · Repeated Google + two Yelp listings",
}
PREVIEW_LIMIT = 10

# Explicit allow-list: no table names or SQL expressions supplied by the browser.
# Each preview includes its complete primary key for stable row identity.
TABLE_PREVIEWS = {
    "pois": (
        "poi_id, canonical_name, domain, status, possible_duplicate_of, canonical_address",
        "canonical_name COLLATE NOCASE, poi_id",
    ),
    "poi_sources": (
        "provider_id, provider_record_id, poi_id",
        "provider_id, provider_record_id",
    ),
    "poi_observations": (
        "batch_id, observation_id, provider_id, provider_record_id, name, rating, expires_at",
        "observed_at DESC, batch_id, observation_id",
    ),
    "observation_decisions": (
        "batch_id, observation_id, decision, poi_id, confidence, merge_audit_id",
        "batch_id, observation_id",
    ),
    "poi_merge_audit": (
        "audit_id, batch_id, observation_id, poi_id, outcome, rule_id, reason_code, policy_version",
        "batch_id, observation_id, audit_id",
    ),
    "poi_match_index": (
        "batch_id, observation_id, provider_id, provider_record_id, version, "
        "exact_name_key, token_name_key, house_number, street, country, postcode",
        "batch_id, observation_id",
    ),
    "receipts": (
        "batch_id, request_id, status, committed_at",
        "committed_at DESC, batch_id",
    ),
}


def initialize_demo():
    """Initialize only the isolated demo DB; refuse an unexpected old schema."""
    with closing(connect_db(DB)) as connection:
        if connection.execute("PRAGMA user_version").fetchone()[0] == 0:
            try:
                initialize_database(connection)
            except (RuntimeError, sqlite3.OperationalError):
                # A concurrent state request might have initialized it first.
                require_current_schema(connection)
        require_current_schema(connection)
        if SCHEMA_VERSION != 2:
            raise RuntimeError("This demo requires the WP6 version 2 schema.")


def storage_snapshot(batch_id=None):
    """Read actual committed rows using one consistent read-only snapshot."""
    with closing(connect_readonly(DB)) as connection:
        connection.execute("BEGIN")
        counts = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in TABLE_PREVIEWS
        }
        if batch_id is None:
            return {"counts": counts}
        rows = connection.execute(
            """
            SELECT o.observation_id, o.provider_id, o.provider_record_id,
                   d.decision, d.confidence, d.merge_audit_id,
                   p.poi_id, p.canonical_name, p.canonical_address,
                   p.status AS poi_status, p.possible_duplicate_of,
                   a.rule_id, a.reason_code,
                   a.audit_id IS NOT NULL AS audit_saved,
                   m.observation_id IS NOT NULL AS index_saved,
                   s.provider_id IS NOT NULL AS source_linked
            FROM poi_observations AS o
            JOIN observation_decisions AS d USING (batch_id, observation_id)
            LEFT JOIN pois AS p ON p.poi_id = d.poi_id
            LEFT JOIN poi_sources AS s
                ON s.provider_id = o.provider_id AND s.provider_record_id = o.provider_record_id
                AND s.poi_id = d.poi_id
            LEFT JOIN poi_merge_audit AS a ON a.audit_id = d.merge_audit_id
            LEFT JOIN poi_match_index AS m
                ON m.batch_id = o.batch_id AND m.observation_id = o.observation_id
            WHERE o.batch_id = ?
            ORDER BY o.rank, o.observation_id
            """,
            (batch_id,),
        )
        return {"counts": counts, "stored": [dict(row) for row in rows]}


def table_preview(table):
    if table not in TABLE_PREVIEWS:
        return {"error": {"message": "Choose one of the seven demo tables."}}
    initialize_demo()
    columns, order = TABLE_PREVIEWS[table]
    with closing(connect_readonly(DB)) as connection:
        connection.execute("BEGIN")
        total = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        cursor = connection.execute(
            f"SELECT {columns} FROM {table} ORDER BY {order} LIMIT ?", (PREVIEW_LIMIT,)
        )
        return {
            "columns": [column[0] for column in cursor.description],
            "rows": [dict(row) for row in cursor],
            "total": total,
        }


def fixture_catalog():
    """Only expose bundled, manifest-listed batches, never arbitrary paths."""
    realistic = (FIXTURES / "realistic_demo").resolve()
    manifest_path = realistic / "ingestion_sequence.json"
    if not manifest_path.is_file():
        raise ValueError(
            "Realistic demo fixtures are missing. Apply the synthetic data update."
        )
    calls = json.loads(manifest_path.read_text(encoding="utf-8"))["calls"]
    catalog = {}
    providers = {
        "serpapi-google-maps": "Google Maps",
        "serpapi-yelp": "Yelp",
        "openstreetmap": "OpenStreetMap",
    }
    labels = ["Seed places", "Cross-provider search", "Google refresh", "Yelp refresh"]
    for call in calls:
        if call["expected_idempotent_replay"]:
            continue  # selecting the original batch again demonstrates replay
        path = (realistic / call["batch_file"]).resolve()
        if (
            path.parent != realistic / "batches"
            or path.suffix != ".json"
            or not path.is_file()
        ):
            raise ValueError(
                "The realistic demo manifest references a missing or invalid batch."
            )
        batch = json.loads(path.read_text(encoding="utf-8"))
        if batch.get("batch_id") != call["batch_id"] or not batch.get("observations"):
            raise ValueError("The realistic demo manifest and batch do not agree.")
        index = len(catalog) + 1
        provider_id = batch["observations"][0]["provider_id"]
        provider = providers.get(provider_id, provider_id)
        label = labels[index - 1] if index <= len(labels) else "Additional batch"
        catalog[f"realistic-{index}"] = {
            "path": path,
            "group": "Realistic Singapore demo",
            "label": f"{index} · {label} ({provider})",
        }
    for key, label in STAGED_BATCHES.items():
        path = FIXTURES / "staged_example" / f"{key}.json"
        if not path.is_file():
            raise ValueError("Kovan's staged-example fixtures are missing.")
        catalog[key] = {"path": path, "group": "Kovan's worked example", "label": label}
    return catalog


def batch_path(fixture):
    catalog = fixture_catalog()
    if fixture not in catalog:
        raise ValueError("Choose a bundled synthetic fixture.")
    return catalog[fixture]["path"]


class TracedResolver:
    """Wrap the real resolver at its existing interface, without changing WP6.

    The ingester calls resolve only after input validation and replay checks.
    A returned plan is still subject to ingestion's own checks/transaction.
    Do not represent a proposed plan as a committed SQLite write.
    """

    def __init__(self, emit):
        self.resolver = StagedResolver()
        self.emit = emit

    def resolve(self, batch, view):
        self.emit("resolving", {"observationCount": len(batch.observations)})
        plan = self.resolver.resolve(batch, view)
        self.emit("resolved", {"plan": plan.model_dump(mode="json")})
        return plan


def stream_ingest(fixture):
    start = perf_counter()

    def emit(stage, details):
        event = {
            "stage": stage,
            "elapsedMs": round((perf_counter() - start) * 1000, 2),
            **details,
        }
        print(json.dumps(event), flush=True)

    payload = batch_path(fixture).read_bytes()
    emit("received", {})
    initialize_demo()
    receipt = ingest_batch(
        payload,
        DB,
        now=datetime.fromisoformat(AS_OF),
        resolver=TracedResolver(emit),
    )
    emit("receipt", {"receipt": receipt.model_dump(mode="json")})
    try:
        batch_id = receipt.batch_id if receipt.status == "committed" else None
        snapshot = storage_snapshot(batch_id)
    except sqlite3.Error:
        snapshot = {"storageError": "SQLite read-back was unavailable."}
    emit("finished", snapshot)


async def search(query):
    from src.mcp.client import LocalPOIClient

    initialize_demo()
    filters = {
        "domain": "restaurant",
        "limit": 20,
        "center": {"latitude": 1.333, "longitude": 103.742},
    }
    if query:
        filters["query"] = query
    async with LocalPOIClient(DB, as_of=AS_OF) as client:
        return (await client.search(filters)).model_dump(mode="json")


def main():
    operation, *arguments = sys.argv[1:]
    if operation == "search":
        return asyncio.run(search(arguments[0]))
    if operation == "table":
        return table_preview(arguments[0])
    if operation == "state":
        initialize_demo()
        return {
            **storage_snapshot(),
            "asOf": AS_OF,
            "schemaVersion": SCHEMA_VERSION,
            "resolver": "StagedResolver",
            "database": "frontend/.runtime/poi-demo-v2.sqlite3",
            "fixtures": [
                {
                    "key": key,
                    "label": item["label"],
                    "group": item["group"],
                    "batch": json.loads(item["path"].read_bytes()),
                }
                for key, item in fixture_catalog().items()
            ],
        }
    raise ValueError("Unknown demo operation.")


if __name__ == "__main__":
    try:
        if sys.argv[1] == "ingest":
            stream_ingest(sys.argv[2])
        else:
            print(json.dumps(main()))
    except (RuntimeError, ValueError, sqlite3.Error, OSError) as exc:
        # Useful local troubleshooting without returning stack traces to the UI.
        message = (
            str(exc)
            if isinstance(exc, ValueError)
            else (
                "WP6 could not open the demo database or complete the request. "
                "Check that the v2 backend is installed and the terminal has no errors."
            )
        )
        print(f"WP6 demo: {exc}", file=sys.stderr)
        if len(sys.argv) > 1 and sys.argv[1] == "ingest":
            print(json.dumps({"stage": "error", "message": message}), flush=True)
        else:
            print(json.dumps({"error": {"message": message}}))

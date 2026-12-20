"""Local demo adapter for the adjacent WP6 package."""

import asyncio
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path
from time import perf_counter

from src.config import PROJECT_ROOT
from src.db.connection import connect_db, connect_readonly, initialize_database
from src.db.migrations import require_current_schema

DB = Path(__file__).resolve().parent / ".runtime" / "poi-demo.sqlite3"
FIXTURES = PROJECT_ROOT / "synthetic-data" / "fixtures"
# The bundled records are historical. Use the same fixture clock for writes and search.
AS_OF = "2026-08-20T11:15:00Z"
BATCHES = {
    "source_identity_demo_batch": "Repeated source + similar Yelp record",
    "example_batch": "Example Café",
    "same_name_batch": "Two cafés with the same name",
    "yelp_batch": "Example Café · Yelp",
}
PREVIEW_LIMIT = 10
# Select the columns needed to trace the batch, source identity and canonical POI.
TABLE_PREVIEWS = {
    "pois": (
        "poi_id, canonical_name, canonical_address, domain",
        "canonical_name COLLATE NOCASE, poi_id",
    ),
    "poi_sources": (
        "provider_id, provider_record_id, poi_id",
        "provider_id, provider_record_id",
    ),
    "poi_observations": (
        "observation_id, batch_id, provider_id, provider_record_id, name, rating",
        "observed_at DESC, batch_id, observation_id",
    ),
    "observation_decisions": (
        "observation_id, batch_id, decision, poi_id, confidence",
        "batch_id, observation_id",
    ),
    "receipts": (
        "batch_id, request_id, status, committed_at",
        "committed_at DESC, batch_id",
    ),
}


def initialize_demo():
    with closing(connect_db(DB)) as connection:
        if connection.execute("PRAGMA user_version").fetchone()[0] == 0:
            try:
                initialize_database(connection)
            except (RuntimeError, sqlite3.OperationalError):
                # Another demo process may have created the schema first.
                require_current_schema(connection)
        require_current_schema(connection)


def storage_snapshot(batch_id=None):
    with closing(connect_readonly(DB)) as connection:
        connection.execute("BEGIN")
        counts = dict(connection.execute("""
            SELECT (SELECT COUNT(*) FROM pois) AS pois,
                   (SELECT COUNT(*) FROM poi_sources) AS sources,
                   (SELECT COUNT(*) FROM poi_observations) AS observations
        """).fetchone())
        if batch_id is None:
            return {"counts": counts}
        rows = connection.execute(
            """
            SELECT o.observation_id, o.provider_id, o.provider_record_id,
                   p.poi_id, p.canonical_name, p.canonical_address,
                   s.provider_id IS NOT NULL AS source_linked
            FROM poi_observations AS o
            JOIN observation_decisions AS d USING (batch_id, observation_id)
            LEFT JOIN pois AS p ON p.poi_id = d.poi_id
            LEFT JOIN poi_sources AS s
                ON s.provider_id = o.provider_id AND s.provider_record_id = o.provider_record_id
                AND s.poi_id = d.poi_id
            WHERE o.batch_id = ?
        """,
            (batch_id,),
        )
        return {"counts": counts, "stored": [dict(row) for row in rows]}


def table_preview(table):
    if table not in TABLE_PREVIEWS:
        return {"error": {"message": "Choose one of the five demo tables."}}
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


def batch_path(fixture):
    return FIXTURES / f"{fixture}.json"


def stream_ingest(fixture):
    from src.ingestion import ingest_batch

    if fixture not in BATCHES:
        print(
            json.dumps({"stage": "error", "message": "Choose a bundled WP6 fixture."}),
            flush=True,
        )
        return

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
        payload, DB, now=datetime.fromisoformat(AS_OF), on_stage=emit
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
            "fixtures": [
                {
                    "key": key,
                    "label": label,
                    "batch": json.loads(batch_path(key).read_bytes()),
                }
                for key, label in BATCHES.items()
            ],
        }
    raise ValueError("Unknown demo operation.")


if __name__ == "__main__":
    if sys.argv[1] == "ingest":
        stream_ingest(sys.argv[2])
    else:
        print(json.dumps(main()))

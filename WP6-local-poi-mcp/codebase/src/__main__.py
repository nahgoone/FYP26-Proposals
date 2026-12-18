"""Project commands. Run from codebase with: uv run python -m src --help."""

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from pydantic import TypeAdapter, ValidationError

from src.config import get_db_path
from src.db.connection import connect_db, connect_readonly, initialize_database
# Student A proposal (commit 2): report the schema version from migrations.py (now 2).
from src.db.migrations import SCHEMA_VERSION, TABLES, migrate_database, require_current_schema
from src.ingestion import MAX_INPUT_BYTES, ingest_batch
from src.models.contracts import Timestamp
from src.db.retention import purge_expired
from src.resolution import SuppliedPlanResolver


def backup_database(db_path: str | Path | None, destination: str | Path) -> Path:
    output = get_db_path(destination)
    if output.exists():
        raise ValueError("Backup destination already exists; choose a new filename")
    output.parent.mkdir(parents=True, exist_ok=True)
    source = connect_readonly(db_path)
    target = None
    created = False
    succeeded = False
    try:
        # Exclusive filesystem creation prevents overwriting a racing destination.
        with output.open("xb"):
            pass
        created = True
        target = sqlite3.connect(output)
        source.backup(target)
        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Backup integrity check failed")
        succeeded = True
        return output
    finally:
        if target is not None:
            target.close()
        source.close()
        if created and not succeeded:
            output.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="WP6 SQLite storage and ingestion (steps 2–4)")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("init-db", "Create a new database and its tables once"),
        ("migrate-db", "Back up and upgrade an existing step 1 database"),
        ("db-info", "Show schema version, row counts and integrity status"),
        ("ingest", "Validate and ingest an external observation batch"),
        ("purge-expired", "Delete expired evidence and rebuild canonical fields"),
        ("backup", "Make a consistent backup without overwriting a file"),
    ):
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("--db", type=Path, help="Database file; relative paths are based on codebase/")
        if name == "ingest":
            sub.add_argument("batch", type=Path, help="Path to a POIObservationBatchV1 JSON file")
            sub.add_argument("--decisions", type=Path, help="Explicit ResolutionPlan JSON; not a matching algorithm")
            sub.add_argument("--as-of", help="Explicit UTC/offset time for historical fixture demonstrations")
        if name == "purge-expired":
            sub.add_argument("--as-of", help="Evaluate expiry at this explicit UTC/offset timestamp")
        if name == "backup":
            sub.add_argument("destination", type=Path)
    args = parser.parse_args()
    connection = None
    try:
        try:
            now = TypeAdapter(Timestamp).validate_python(args.as_of) if getattr(args, "as_of", None) else None
        except ValidationError as exc:
            raise ValueError("Invalid timestamp; use an ISO datetime with a timezone.") from exc
        if args.command == "init-db":
            connection = connect_db(args.db)
            initialize_database(connection)
            print(json.dumps({"status": "initialized", "database": str(get_db_path(args.db)), "schema_version": SCHEMA_VERSION}, indent=2))
        elif args.command == "migrate-db":
            # Inspection first: a missing path must never become a blank database.
            connection = connect_readonly(args.db)
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            connection.close()
            connection = None
            backup = None
            # Student A proposal (commit 2): back up any older version (now 0 or
            # 1), as the README says. Original: if version == 0:
            if version < SCHEMA_VERSION:
                filename = "pre-migration-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8] + ".sqlite3"
                backup = backup_database(args.db, get_db_path(args.db).parent / "backups" / filename)
            connection = connect_db(args.db)
            changed = migrate_database(connection)
            print(json.dumps({"status": "migrated" if changed else "already_current", "schema_version": SCHEMA_VERSION,
                              "backup": str(backup) if backup else None}, indent=2))
        elif args.command == "db-info":
            connection = connect_readonly(args.db)
            connection.execute("BEGIN")
            require_current_schema(connection)
            counts = {table: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in sorted(TABLES)}
            print(json.dumps({"database": str(get_db_path(args.db)), "schema_version": SCHEMA_VERSION, "rows": counts,
                              "integrity": connection.execute("PRAGMA integrity_check").fetchone()[0],
                              "foreign_key_violations": len(connection.execute("PRAGMA foreign_key_check").fetchall())}, indent=2))
        elif args.command == "ingest":
            with args.batch.open("rb") as handle:
                payload = handle.read(MAX_INPUT_BYTES + 1)
            resolver = None
            if args.decisions is not None:
                with args.decisions.open("rb") as handle:
                    decisions = handle.read(MAX_INPUT_BYTES + 1)
                if len(decisions) > MAX_INPUT_BYTES:
                    raise ValueError("Decision plan exceeds the size limit")
                resolver = SuppliedPlanResolver(json.loads(decisions))
            receipt = ingest_batch(payload, args.db, now=now, resolver=resolver)
            print(receipt.model_dump_json(indent=2))
            return 0 if receipt.status == "committed" else 1
        elif args.command == "purge-expired":
            print(json.dumps(purge_expired(args.db, now=now), indent=2))
        elif args.command == "backup":
            print(json.dumps({"backup": str(backup_database(args.db, args.destination))}, indent=2))
        return 0
    except ValidationError:
        print("Invalid decision plan; check its assignments and new_pois fields.", file=sys.stderr)
    except (OSError, sqlite3.Error):
        print("Database or input file is unavailable. Check the path and finish any open edits in your viewer.", file=sys.stderr)
    except (RuntimeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
    finally:
        if connection is not None:
            connection.close()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

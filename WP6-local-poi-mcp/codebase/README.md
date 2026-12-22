# WP6 Local POI Memory

Local POI Memory is a persistence and retrieval layer for MetaRec. It stores
place observations from external providers so that restaurants, hotels and
attractions discovered in one recommendation run can be reused in later runs.
Source observations are kept separately from canonical POIs to preserve their
provenance and conflicting values.

The codebase includes SQLite storage, batch ingestion, source-identity resolution,
retention handling and a read-only local-search interface exposed through MCP.

## Setup

Requirements: uv and Python with SQLite 3.38 or newer, including JSON functions.

Run the following commands from `codebase/`:

```sh
uv sync --python 3.12
uv run python -c "import sqlite3; print(sqlite3.sqlite_version)"
```

`uv sync` creates the Python environment and installs the dependencies declared
in `pyproject.toml`. Dependency versions are recorded in `uv.lock`. Commands run
through `uv run` do not require manual environment activation.

## Project structure

```text
codebase/
    README.md
    pyproject.toml
    uv.lock
    docs/
    src/
        db/
        ingestion/
        mcp/
        models/
        resolution/
        retrieval/
    synthetic-data/
        generate_synthetic.py
        configs/
        fixtures/
        generated/
    tests/
```

Application code is under `src/` and uses `src.*` imports. Documentation,
synthetic-data tooling and tests are kept in their respective root folders.
Local database files and backups are generated under `src/db/runtime/` and are
ignored by Git.

| Package/module    | Responsibility                                                 |
| ----------------- | -------------------------------------------------------------- |
| `src/config.py`   | Database location and path resolution.                         |
| `src/db/`         | Schema, connections, migrations, SQL operations and retention. |
| `src/ingestion/`  | Batch validation, replay checks and transactional ingestion.   |
| `src/mcp/`        | Read-only MCP server, client and search-tool handlers.         |
| `src/models/`     | Shared observation, receipt, resolution and search contracts.  |
| `src/resolution/` | POI identity resolution and supplied decision plans.           |
| `src/retrieval/`  | Local POI search and baseline ranking, independent of MCP.     |
| `src/__main__.py` | Database and ingestion command-line entry point.               |

Validation is defined by the shared models and enforced at each service boundary.
Batch idempotency belongs to ingestion; identity matching belongs to resolution.
See [code structure](docs/code-structure.md) for module locations and interfaces.

## Database

The default database is `src/db/runtime/local_poi.sqlite3`. SQLite reads and
writes this file directly; it does not require a separate database server.

Create a new database:

```sh
uv run python -m src init-db
```

For an existing database, apply any supported schema upgrade:

```sh
uv run python -m src migrate-db
```

Migration creates a backup before upgrading an older schema. Initialisation is
for an empty database and will refuse a file that already contains tables.

Inspect the schema version, table counts and database integrity:

```sh
uv run python -m src db-info
```

The current version-2 database contains seven tables, all defined in
`src/db/schema.sql` (the sole maintained SQL schema):

| Table                   | Contents                                                                                       |
| ----------------------- | ---------------------------------------------------------------------------------------------- |
| `pois`                  | Canonical POI identities, cached fields and resolution status.                                 |
| `poi_sources`           | Provider-record identities and their current POI mappings.                                     |
| `receipts`              | Committed batch outcomes and replay metadata.                                                  |
| `poi_observations`      | Provider observations retained for each batch.                                                 |
| `observation_decisions` | The resolution outcome for each observation.                                                   |
| `poi_merge_audit`       | Decision IDs, rules, reasons and evidence words. Retained when observations expire.            |
| `poi_match_index`       | Cleaned searchable keys and source bundles for the staged resolver. Deleted with observations. |

Supported v0/v1 databases can still be migrated transactionally. Migration
does not reconstruct matching index rows or audits for existing observations.
For a fresh synthetic experiment without overwriting the previous database:

```sh
uv run python -m src init-db --db src/db/runtime/local_poi_v2.sqlite3
uv run python -m src db-info --db src/db/runtime/local_poi_v2.sqlite3
```

Use the same new database path when reingesting fixtures through the staged
resolver. The CLI ingestion command still defaults to the exact-ID resolver.
See [docs/student-a-proposals.md](docs/student-a-proposals.md) and
[docs/matching.md](docs/matching.md).

Append `--db path/to/database.sqlite3` to a command to use another database.
Relative database paths are resolved from `codebase/`. A SQLite viewer can open
the database file to browse tables and records.

## Ingestion

Ingest a JSON batch:

```sh
uv run python -m src ingest synthetic-data/fixtures/example_batch.json
```

Input follows `POIObservationBatchV1`; the command returns a
`POIIngestReceiptV1`. A committed batch exits with code 0. Rejected or failed
calls exit with code 1 and return an error code.

The complete batch is validated before writing. Accepted observations, decisions,
source mappings, POI changes and the receipt are written in one transaction.
A failed write rolls back the batch. Repeating a committed batch ID with the
same normalized content returns its original receipt with
`idempotent_replay: true`. Different content under that ID is rejected.

The default resolver links exact `(provider_id, provider_record_id)` identities.
Previously unseen provider identities receive separate POIs. Cross-provider
matching can be supplied through the resolver interface or an explicit decision
plan:

```sh
uv run python -m src ingest path/to/batch.json --decisions path/to/decisions.json
```

> **Student A proposal (commit 2):** the staged resolver
> (`src/resolution/staged/`, Match Guide Part A) is used from Python:
> `ingest_batch(batch, db_path, resolver=StagedResolver())`, with
> `from src.resolution import StagedResolver`. An unsure ("ambiguous") record
> gets its own place with status `unresolved`; `confidence` is empty (null);
> every decision gets an audit record. How it decides:
> [docs/matching.md](docs/matching.md). What it changes in existing files:
> [docs/student-a-proposals.md](docs/student-a-proposals.md).

The fixed fixtures contain historical timestamps. Their observations may already
be expired. Use `--as-of` with an explicit timestamp when reproducing a historical
case, for example `--as-of 2026-08-20T11:00:00Z`.

## Python contracts and API

```python
from pathlib import Path

from src.ingestion import ingest_batch
from src.models.contracts import POIObservationBatchV1

payload = Path("synthetic-data/fixtures/example_batch.json").read_bytes()
batch = POIObservationBatchV1.model_validate_json(payload)
receipt = ingest_batch(batch)
print(receipt.model_dump_json(indent=2))
```

The Pydantic models validate types, identifiers, coordinates and timezone-aware
timestamps. JSON Schemas can be generated with `model_json_schema()`.

Resolvers implement `resolve(batch, view)` and return a `ResolutionPlan`
containing observation assignments and new POI identities. The ingester checks
the plan and owns all writes. Repository methods use a caller-owned connection
and do not commit independently.

## Local search and MCP

Discover the search tool or query the default database:

```sh
uv run python -m src.mcp.client list-tools
uv run python -m src.mcp.client search --domain restaurant --query Cafe
```

The client starts and closes a local MCP server automatically. The server exposes
`search_local_pois` and returns structured POI results with source provenance.
Search uses live evidence and supports text, category, location, rating, source
and freshness filters. The database connection is read-only; ingestion remains
available through the separate ingestion API and commands.

Append `--db path/to/database.sqlite3` to select another file. For a historical
fixture, pass `--as-of` to the client as well as the ingest command.

See [local search and MCP](docs/local-search.md) for the runnable fixture example,
filter contract, server command and Python client interface.

## Retention and backups

Observations whose `expires_at` has passed are excluded from live evidence.
Remove expired records and rebuild canonical fields with:

```sh
uv run python -m src purge-expired
```

Cleanup is explicit. It removes dependent decisions before observations, updates
POIs from the remaining evidence and removes unused source mappings and POIs.
Receipts remain available for at least 90 days, extended where their batches
contain longer-lived evidence. Replay protection ends once an eligible receipt
has been removed.

Create a consistent backup at a new filename:

```sh
uv run python -m src backup src/db/runtime/backups/manual-copy.sqlite3
```

See [ingestion and retention rules](docs/ingestion-and-retention.md) for the
resolution interface, field-selection rules and receipt-retention policy.

## Synthetic data

Generate a reproducible dataset in a new output directory:

```sh
uv run python synthetic-data/generate_synthetic.py --output synthetic-data/generated/run_001
```

Settings are in `synthetic-data/configs/`. The default produces 20 fictional
Singapore-style entities, two providers, three collection rounds and an exact
batch replay. The development generator now maps simulated provider results
through the actual WP6 producer. Additional profiles cover a small frontend
demo, restaurant/hotel/attraction evaluation and a larger 2,000-observation
input. Outputs include validated ingestion batches, CSV exports and independent
ground-truth groupings. Generation writes files; ingestion loads batches into
SQLite. Existing output directories are not overwritten. Historical fixtures
and Kovan's staged examples remain available.

See [synthetic-data/README.md](synthetic-data/README.md) for configuration and
output details, and [docs/er-model.md](docs/er-model.md) for the database model.

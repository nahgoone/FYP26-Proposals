# Code structure

`codebase/` is the project root. Application code uses the `src` Python package;
documentation, synthetic data and existing tests remain in their root folders.

```text
src/
    __init__.py
    __main__.py
    config.py
    db/
        __init__.py
        connection.py
        migrations.py
        repository.py
        match_index.py       # Student A proposal (commit 2): matching lookups
        retention.py
        shown_values.py      # Student A proposal: which source's value is shown
        schema.sql           # sole SQL schema; current version 2
        runtime/             # local databases and backups; ignored by Git
    ingestion/
        __init__.py
        service.py
    mcp/
        __init__.py
        client.py
        server.py
        tools.py
    models/
        __init__.py
        contracts.py
        resolution.py
        search.py
    producer/                # Student A (commit 1): saved MetaRec outputs -> batches
    resolution/
        __init__.py
        resolvers.py
        staged/              # Student A (commit 1): Match Guide Part A, see docs/matching.md
    retrieval/
        __init__.py
        search.py
```

## Boundaries

| Package      | Responsibility                                                                                                                     |
| ------------ | ---------------------------------------------------------------------------------------------------------------------------------- |
| `ingestion`  | Accept normalized batches, validate them and the resolution plan, check replay/conflicts, and commit all writes atomically.        |
| `mcp`        | Advertise the read-only tool, validate tool arguments, return structured responses, and manage the local client/server connection. |
| `resolution` | Decide which observations refer to the same POI; return a plan through the shared resolver interface.                              |
| `retrieval`  | Select live evidence, apply filters and rank results independently of the transport.                                               |
| `db`         | Connections, schema, migrations, SQL operations, shared evidence projection and explicit retention cleanup.                        |
| `models`     | Shared validation contracts used by both paths and by matching/retrieval implementations.                                          |

The write path calls ingestion, which obtains a resolution plan and writes through
the repository in one transaction. The read path calls the MCP tool handler,
which calls retrieval using a read-only database connection. Both paths share the
model contracts and storage layer. Retention stays in `db` because ingestion and
retrieval use the same field projection, and cleanup is a storage operation.

`mcp/tools.py` contains the current tool handlers. A separate generic `tools/`
package is unnecessary; this file can become `mcp/tools/` if multiple tools need
their own modules later.

## Validation, matching and replay

These are separate responsibilities:

- **Validation:** `models` defines the accepted data shapes; ingestion and MCP
  enforce service-specific rules at their boundaries. The ingester also checks
  that a resolver's plan is consistent with the batch and stored identities.
- **Matching/deduplication:** `resolution` is the home for Kovan's identity
  matching code. `models/resolution.py` defines the handoff. The current
  `SourceIdentityResolver` is an exact-provider-identity baseline, and
  `SuppliedPlanResolver` accepts explicit decisions. Neither implements fuzzy
  cross-provider matching.
- **Idempotency:** ingestion checks committed batch IDs, content hashes and
  stored receipts inside its write transaction. This is part of reliable
  storage; it does not belong in the identity matcher.

Kovan's retrieval/ranking code can evolve under `retrieval` while preserving the
shared search response contract. The existing implementation remains a baseline.

## Imports and commands

The main Python entry points are:

```python
from src.ingestion import ingest_batch
from src.resolution import SourceIdentityResolver, SuppliedPlanResolver
from src.retrieval import search_local_pois
from src.db.retention import purge_expired
from src.mcp.client import LocalPOIClient
from src.mcp.tools import execute_search
```

The ingestion, resolution and retrieval package initializers export their public
APIs, so imports such as `from src.ingestion import ingest_batch` remain valid.
Implementation details live in the modules beneath those packages.

Run commands from `codebase/`:

```sh
uv run python -m src db-info
uv run python -m src.mcp.client list-tools
uv run python -m src.mcp.client search --domain restaurant --query Cafe
uv run python -m src.mcp.server
```

The client starts its own server. The final command is only for a host that
needs to launch the server directly. Database and ingestion commands using
`python -m src` are unchanged. No database migration is needed for these moves.

## Updating an existing checkout

The restructured archive contains source, documentation, configuration, fixtures
and the existing tests. It excludes virtual environments, packaging metadata,
Python caches and runtime databases.

1. Stop the local server and close any database viewer connections.
2. Keep a copy of the current project. Move `src/db/runtime/` to a temporary
   location so its SQLite files and backups are preserved together.
3. Replace the old `src/` directory with the archive's `src/`. Restore the saved
   `runtime/` directory under `src/db/`.
4. Copy the archive's root files and `docs/` into the project. Existing
   `synthetic-data/` and `tests/` files have not changed.
5. Run `uv sync --python 3.12`, then the discovery command above.

Replacing `src/` removes the old standalone modules and `src/tools/`. Extracting
over the old source alone would leave those obsolete files behind. Your existing
database stays at the same path; do not initialize it again.

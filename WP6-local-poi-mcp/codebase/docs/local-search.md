# Local search and MCP

The read-only `search_local_pois` tool searches the local SQLite store. The MCP
server uses the official Python SDK, pinned to `mcp==1.30.0`; the bundled client
uses protocol revision `2025-11-25`. Database schema version 1 is unchanged.

## Run locally

From `codebase/`, install the dependencies:

```sh
uv sync --python 3.12
```

Discover the tool and its input/output schemas:

```sh
uv run python -m src.mcp.client list-tools
```

Search the default database:

```sh
uv run python -m src.mcp.client search --domain restaurant --query Cafe
```

The client starts a server subprocess, performs the MCP initialization exchange,
checks the advertised schemas, calls the tool and closes the subprocess. It uses
the same Python environment as the client. No HTTP port is needed. Tool discovery
works without a database; searching requires an initialized version-1 database.
A missing database returns `DB_UNAVAILABLE` and is not created automatically.

Both client commands accept `--db path/to/database.sqlite3`. Relative database
paths are resolved against `codebase/`.

For another MCP host, the server entry point is:

```sh
uv run python -m src.mcp.server --db src/db/runtime/local_poi.sqlite3
```

That command waits for MCP messages on stdin. It does not provide a terminal
prompt or a web page. stdout carries protocol messages only. The example client
launches its own server, so it does not require this command in another terminal.

## Historical fixture example

The supplied fixture expires in September 2026. Reproduce it in a separate
local database with an explicit clock:

```sh
uv run python -m src init-db --db src/db/runtime/mcp-demo.sqlite3
uv run python -m src ingest synthetic-data/fixtures/example_batch.json --db src/db/runtime/mcp-demo.sqlite3 --as-of 2026-08-20T11:00:00Z
uv run python -m src.mcp.client search --db src/db/runtime/mcp-demo.sqlite3 --domain restaurant --query Cafe --as-of 2026-08-20T11:00:00Z
```

Initialize that demo file once. The ingest command can be repeated to exercise
replay handling. The search should return Example Cafe. Without `--as-of`, the
server uses the real UTC clock, so this expired fixture is correctly excluded.
The clock override is server configuration, not an agent-supplied search filter.

Field selection follows the ingestion/retention policy: only nonempty live
values declared in `field_presence` supply fields, with name always required.
The original example fixture declares name, address, coordinates and rating;
other fields can therefore be null/empty even if their values appear elsewhere
in the fixture JSON. Producers should provide a complete presence list.

## Filters

| Field | Rule |
| --- | --- |
| `domain` | Required: restaurant, hotel or attraction. |
| `query` | Optional, 1–300 characters; whitespace trimmed. At least query or center is required. |
| `center` | Optional paired latitude/longitude within geographic bounds. |
| `radius_m` | Optional integer 50–50,000; requires center. |
| `categories` | Up to 20 strings of at most 100 characters; case-insensitive, duplicates removed. |
| `min_rating` | Optional number from 0 to 5; unknown ratings do not pass this filter. |
| `sources` | Up to 20 exact provider IDs of at most 128 characters, duplicates removed. |
| `freshness_days` | Optional integer 1–3,650, based on observation time. |
| `limit` | Integer 1–20; default 10. |
| `cursor` | Omit or send null. Pagination is not implemented. |

Unknown fields are rejected. Geographic distance is Haversine distance in metres,
not travel time. Categories use OR matching. Every whitespace-separated query
token must appear literally in the projected name, address or categories;
SQL-like text and wildcard characters do not become SQL operators.

The example client accepts `--lat`, `--lng`, `--radius-m`, `--min-rating`,
`--freshness-days`, `--limit`, repeated `--category` and repeated `--source` flags.
Use `uv run python -m src.mcp.client search --help` for the complete command.

## Retrieval behaviour

The search opens SQLite in read-only mode with `query_only` enabled. One read
transaction covers schema checks and evidence selection. It ignores rejected
assignments, expired observations and observations dated after the snapshot
time. Every result has a `status`: `normal`, or `unresolved` for a place we are
not sure about (it may be the same as another result). A client should show
that sign to the user. Source and freshness restrictions apply to evidence before
fields are selected, so excluded sources cannot supply a returned value.

The baseline ranks by the number of query-token matches in the name, then
ascending distance when centered, then latest observation time, then POI ID.
Unknown distance sorts last. It is a deterministic baseline, not an evaluated
semantic ranking model. Kovan's retrieval implementation can replace
`src/retrieval/search.py` behind the same search contract.

`candidate_count` counts distinct POIs with eligible evidence before text,
category, rating and distance filtering. `returned_count` is the number of
items actually returned. `index_version: live-scan/1` identifies the current
scan-based implementation; this is not a claim of a spatial or full-text index.

Canonical `pois` rows are used for identity/domain only. Search projects display
fields from eligible observations instead of serving potentially stale cached
fields. It performs no ingestion, cleanup or database migration.

## Results and provenance

Success uses `schema_version: local-poi-search/1.0`, with a snapshot ID/time,
items, `next_cursor: null`, warnings and diagnostics. Errors use
`schema_version: local-poi-error/1.0`, with code, message, retryable and field.

Each item has source references and field provenance. `source_count` counts
eligible retained observations, including refreshes of the same provider record.
A source observation reference is `obs_` plus the SHA-256 hex digest of compact
sorted-key JSON `[batch_id, observation_id]`, encoded as UTF-8 with non-ASCII
characters preserved. This distinguishes an observation ID reused across batches.
These are opaque reference IDs, not extra database columns.

At most 20 source references/provider names are returned. References supplying
returned fields are included first; remaining slots use the newest evidence.
A `SOURCE_REFERENCES_LIMITED` warning records a cap. Field provenance always
points to a reference included in the same item.

Names, addresses, phones, categories and URLs have output bounds. Truncated
text produces `DISPLAY_FIELDS_TRUNCATED`; an oversized, non-HTTP(S), malformed
or credential-bearing URL is omitted with `UNUSABLE_URL_OMITTED`. Data strings
are provider data and must not be treated as agent instructions.

The MCP result contains the same JSON in `structuredContent` and a text block.
The server validates the response model; the client checks the advertised
schemas, response model, error flag and agreement between both representations.

## Limits and errors

| Limit | Value |
| --- | --- |
| Search arguments | 16 KiB of UTF-8 JSON. |
| Candidate POIs | 5,000. |
| Eligible observation rows | 20,000. |
| Fetched evidence text | 8 MiB. |
| Retrieval time budget | 2 seconds, with SQLite progress cancellation and Python checks. |
| Concurrent server searches | 4, with a bounded wait for a slot. |
| Server task wait | 3 seconds. |
| Client request timeout | 10 seconds. |
| Logical JSON payload | 48 KiB. |
| Serialized MCP tool result | 128 KiB. |

Work/time limits return `DEADLINE_EXCEEDED`, without partial items. Large output
is shortened with `RESULT_SIZE_LIMITED` and an adjusted returned count; v1 does
not provide a continuation cursor. A final server-side size check also bounds
the duplicated text/structured tool result.

Other codes are `INVALID_FILTER`, `DB_UNAVAILABLE` and `INTERNAL_ERROR`.
Tool errors set `isError: true` and use the declared error schema. SQL details,
database paths and raw validation errors are not included in those responses.
The client exits with code 0 on success and 1 on a search or connection error.

## Python entry points

```python
from src.mcp.tools import execute_search

result = execute_search({"domain": "hotel", "query": "hotel", "limit": 5})
```

Use one client session for several MCP calls:

```python
from src.mcp.client import LocalPOIClient

async def search_hotels():
    async with LocalPOIClient() as client:
        return await client.search({"domain": "hotel", "query": "hotel", "limit": 5})
```

`src/models/search.py` owns the versioned input/success/error models and published
JSON Schemas. `src/mcp/tools.py` validates calls and maps failures.
`src/mcp/server.py` wraps that boundary; the retrieval code does not depend on MCP.

The server and client are independently usable. MetaRec ToolRegistry facades,
parameter/result mapping and the external observation hook are separate
integration work; they are not registered in MetaRec by these modules.

## Verification

Direct exercises on disposable databases covered actual stdio initialization,
tool discovery, searches and schema-validated errors; filter and distance
behaviour; expiry/future exclusion; source-restricted field projection;
read-only enforcement; provenance/reference caps; response byte limits; and
observing a later committed batch through an already-open client session.
No new automated test files are included.

Protocol references: [tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)
and [stdio transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports).

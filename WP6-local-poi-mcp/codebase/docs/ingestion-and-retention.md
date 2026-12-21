# Ingestion and retention decisions — v1

These decisions complete step 2 and define the implemented baseline for steps
3–4. Zong Han owns storage/ingestion/MCP; Kovan can replace the conservative
resolver behind the documented interface.

## Ingestion boundary

- Accept `POIObservationBatchV1` JSON or dictionaries, at most 1,000 observations
  and 2 MiB of UTF-8 input. Domains are restaurant, hotel and attraction.
  Batch/request/observation/provider-record/POI IDs are at most 256 characters;
  provider IDs and tool names are at most 128 characters.
- Validate the entire batch before starting writes. A malformed observation
  rejects the whole batch. Return a typed, sanitized rejection; persist nothing.
- A valid but ambiguous/rejected matching decision is different: retain its
  evidence and decision, with no selected POI. It is not returned by search.
- Empty external batches, including those with provider errors, are committed
  with zero observations and a generic warning. Provider failure is not a failed
  SQLite transaction. No external provider is called by ingestion.
- Reject local MCP observations (`provider_id=local-poi-mcp` or tool names
  beginning `local.`) to prevent feedback loops.
- Nonempty `within_batch_links` are rejected as unsupported until their contract
  is defined. They must never silently influence matching.
- Inputs must already be minimized by the producer. Retain only domain,
  language, center and radius from query context; do not persist location text
  or arbitrary batch extensions. Store provider-error counts/codes, not raw
  messages. Observation extensions are source evidence subject to expiry;
  producers must not include credentials, raw provider payloads or user profiles.

## Replay and transactions

- Hash the fully validated, default-expanded batch using UTF-8 JSON with sorted
  object keys, compact separators, normalized UTC timestamps and SHA-256.
  Object-key order is irrelevant; array order and actual field values matter.
- Same committed batch ID + same hash: return the stored logical receipt, with
  only `idempotent_replay` changed to true. Do not rerun matching or writes.
- Same ID + different hash: return `BATCH_ID_CONFLICT`, with no changes.
- Legacy receipts lacking a hash return `LEGACY_BATCH_UNVERIFIABLE`; never guess
  whether their payload is equivalent. Historical hashes cannot be reconstructed.
- Use `BEGIN IMMEDIATE` to serialize writers across processes, with a five-second
  SQLite lock timeout. Resolve, validate the complete resolution plan and write
  all five tables inside that transaction. Any exception rolls everything back.
- Failed and rejected calls are returned but not committed as receipts. A caller
  may retry after fixing the cause; only successful commits reserve a batch ID.
- Repository methods receive a caller-owned connection and never commit.
- `received` counts all input observations; `inserted_observations` counts new
  immutable batch-observation memberships; `updated_observations` is always zero
  in this append-only schema. Source refreshes in new batches are new evidence.
  Entity/link/ambiguous/rejected counts describe this commit and are replayed
  unchanged on an idempotent replay.

## Resolver handoff

The ingestion entry point is `src.ingestion.ingest_batch`, implemented in
`src/ingestion/service.py`. Resolver implementations belong in `src/resolution/`;
shared `Resolver`, `ResolutionView` and `ResolutionPlan` contracts remain in
`src/models/resolution.py`. Storage retention lives in `src/db/retention.py`.

`Resolver.resolve(batch, view)` returns a `ResolutionPlan` with exactly one
assignment per input observation, plus the new POIs to create. The view exposes
existing source mappings and POI domains, but no write methods. The ingester
owns transactions, validates coverage and POI references, prevents cross-domain
links and silent reassignment of an existing provider identity, and persists the
plan. IDs are bounded opaque strings. No placeholder decision is presented as a
real cross-provider match.

The default `SourceIdentityResolver` links only an exact existing
(provider_id, provider_record_id) within the same domain. A previously unseen
provider identity gets a separate stable local POI. Repeated occurrences of the
same provider identity in one batch share the new POI. Cross-provider matching,
fuzzy scoring, hard merges and split/undo are not implemented. Supplied plans can
link multiple new provider identities to one POI, allowing Kovan's resolver to be
plugged in later. Non-null merge-audit IDs are refused because there is no merge
ledger in the agreed five-table schema.

> **Student A proposal (commit 2):** with schema version 2, a non-null
> merge-audit ID must name an audit record in the same plan, and ingestion saves
> it in the new `poi_merge_audit` table. An "ambiguous" decision may select a
> place with status `unresolved`. A decision may select a stored place of
> another domain (the minimum cross-domain change, waiting for the supervisor's
> confirmation); the exact-ID resolver then reuses that place instead of
> failing. Expiry cleanup deletes match index rows with their observations and
> keeps audit records. See [student-a-proposals.md](student-a-proposals.md).

## Retention

- `expires_at <= now` is expired. Such evidence is immediately excluded from
  retrieval and canonical projection even before physical cleanup runs.
- `expires_at=null` has no automatic time expiry. It does not grant legal
  permission to store a field; the producer must set an appropriate policy.
- Canonical fields are rebuilt from still-live assigned observations in descending
  (observed_at, batch_id, observation_id) order. Each field uses the newest
  nonempty value actually present according to `field_presence`; name is always
  required. Missing/explicit-null values never invent data. Older conflicting
  live evidence remains stored. Equal timestamps use the stable tie-breaker.
- No live evidence: physically remove the POI cache row during cleanup and clear
  its source mapping. An identity with expired evidence does not resurrect old
  canonical content; a later observation may get a new POI ID.
- Cleanup is an explicit CLI operation, not an automatic background task. In one
  transaction it deletes expired decisions before observations, rebuilds affected
  canonical POIs, clears mappings without live support, and removes unused sources.
  Foreign keys remain enabled throughout.
- Retain replay receipts for 90 days after commit, or until the latest evidence
  expiry in their batch, whichever is later. A batch with any nonexpiring evidence
  keeps its receipt while that evidence remains. Cleanup then deletes a receipt
  only after it has no observations. Receipt retention beyond 90 days is not
  guaranteed: after physical deletion, the same batch ID is a new submission.
  Receipts contain IDs/counts and a content digest, not observation text. A replay
  can reference a historical POI whose expired evidence was already removed.
- The 90-day receipt policy is a project default, not a provider licence claim.
  Physical SQLite deletion is logical deletion: old pages/backups may retain
  bytes. Secure-erasure and backup-retention policy remain deployment concerns.

## Local retrieval and MCP

The read-only local-search implementation and stdio MCP server/client are
documented in [local-search.md](local-search.md). They use live evidence without
performing ingestion or cleanup. MetaRec adapters remain separate integration
work. The ingestion API is not exposed as an MCP write tool.

## Migration and operation

Schema version 2 retains the five original tables, adds `poi_merge_audit`
and `poi_match_index`, adds two `pois` columns and permits nullable confidence
in `observation_decisions`. `src/db/schema.sql` is the sole SQL schema file.

`uv run python -m src migrate-db` upgrades a supported version-0 or version-1
database to version 2 in one transaction, preserving existing rows. Historical
table-layout fingerprints and expected indexes in `migrations.py` validate the
old layout without loading another SQL file. The target layout is checked
against `schema.sql`. Unrecognized layouts are refused; the command backs up
an older database before upgrading it.

Migration does not generate missing matching bundles or historical audits.
For synthetic experiments, prefer a new database initialized with
`init-db --db src/db/runtime/local_poi_v2.sqlite3` and reingest batches through
the staged resolver. Keep the previous database until the new one is verified.

All application modules remain under `src/`; command examples and instructions
live at `codebase/`. No new automated test files or pytest instructions are added.

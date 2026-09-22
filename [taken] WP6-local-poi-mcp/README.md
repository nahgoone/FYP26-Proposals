# WP6 · Local POI Memory and MCP Retrieval Server

[简体中文](README-zh.md) | **English**

> Unfamiliar term? Terms shared across the proposals are defined in the [shared glossary](../README.md#glossary).

| | |
|---|---|
| **Team size** | 2 |
| **Difficulty** | medium (●●●○○) |
| **Student strengths developed** | data modelling, entity resolution, transactional storage, MCP tool design, agent integration, retrieval evaluation |
| **Consumes** | WP7 `POIObservationBatchV1`; you build your own fixture producer in D1, so WP6 never waits for WP7 |
| **Headline metrics** | idempotent ingestion, duplicate/merge quality, local-search NDCG@10, MCP contract correctness and p95 latency |

## Background and why choose this project

Online place services are useful but ephemeral: a recommendation agent may pay
for and wait on the same place lookup repeatedly, while useful places discovered
in an earlier run are forgotten. A local, provenance-aware place memory can turn
those observations into a reusable research asset without pretending that
different providers always agree.

This project is attractive to students who want to build a complete data system,
not just one model. The team will learn how to design a normalized database,
make duplicate decisions auditable, expose a standards-based MCP tool to an
agent, and evaluate retrieval quality and systems behaviour. The result is a
portfolio-quality service with clear interfaces, tests and an interactive demo.

MetaRec already returns place candidates from restaurant, hotel and attraction
tools. This project adds a separate local persistence and retrieval component;
it does not rewrite the online provider adapters or itinerary planner.

## Problem statement

Build a local POI store that ingests every permitted place observation emitted
by a recommendation run, de-duplicates observations into stable local entities,
preserves source-level evidence and conflicts, and exposes one required read-only
MCP tool, `search_local_pois`, for agent use.

The store must be useful offline and safe to integrate online. Ingestion is
idempotent, transactions survive restart, ambiguous matches are not silently
merged, provider retention rules are enforced, and the MCP response maps
deterministically into MetaRec's existing `RecommendationItem` shape.

## Research questions

1. Which staged identity policy gives useful cross-run de-duplication while
   keeping damaging POI over-merges acceptably low?
2. How much do locally accumulated observations improve judged top-k retrieval
   and outage coverage compared with a current-run-only baseline?
3. Can a compact MCP contract give an agent sufficient retrieval context while
   bounding latency, result size, provenance exposure and prompt-injection risk?

## Scope and ownership boundary

- **WP7 owns online retrieval:** provider health, tool visibility, live capture,
  single-batch normalization and optional within-run entity links.
- **WP6 owns persistence:** schema migrations, cross-batch identity, upsert,
  merge audit, retention/deletion and local search.
- WP7 links are hints, not truth. WP6 must be able to ingest a raw valid batch
  from your own D1 fixture producer and make its own persistent identity
  decision.
- Core storage is a project-local SQLite database in WAL mode behind a repository
  interface. A PostgreSQL implementation is stretch work; WP6 must not add its
  tables to MetaRec's existing business database merely to simplify the demo.
- Core domains are `restaurant`, `hotel` and `attraction`. Podcast, movie, music,
  book and product records are not POIs and are rejected by the v1 ingester.
- **Storage ingests all three domains; v1 serves two.** The MCP facades exposed
  to the agent cover `hotel` and `attraction`, which flow through the generic
  graph uniformly. Serving `restaurant` back is stretch, because it needs its
  own deterministic projection into the separate standalone restaurant path
  (see the integration section). Restaurant *observations* are still ingested
  and resolved — they are the entity-resolution corpus.

## Complete input and output contracts

All schemas are versioned, use UTC timestamps, reject unknown required enum
values, and preserve unknown additive fields under `extensions`. JSON Schema
2020-12 is the normative representation.

### 1. Ingestion input: `POIObservationBatchV1`

WP6 consumes the following boundary, whether the producer is WP7 or the supplied
fixture adapter:

```json
{
  "schema_version": "poi-observation-batch/1.0",
  "batch_id": "01J...",
  "request_id": "opaque-run-id",
  "captured_at": "2026-08-20T10:30:00Z",
  "query_context": {
    "domain": "restaurant",
    "language": "en",
    "location_text": "Jurong East",
    "center": {"latitude": 1.333, "longitude": 103.742},
    "radius_m": 3000
  },
  "observations": [
    {
      "observation_id": "gmap:place:abc",
      "rank": 1,
      "provider_id": "serpapi-google-maps",
      "tool_name": "gmap.search",
      "provider_record_id": "abc",
      "observed_at": "2026-08-20T10:29:58Z",
      "name": "Example Cafe",
      "address": "1 Example Street, Singapore",
      "coordinates": {"latitude": 1.333, "longitude": 103.742},
      "categories": ["cafe"],
      "phone": null,
      "url": "https://example.invalid/place/abc",
      "rating": 4.4,
      "reviews_count": 120,
      "price_level": null,
      "field_presence": ["name", "address", "coordinates", "rating"],
      "raw_payload_hash": "sha256:...",
      "retention_class": "derived-fields-30d",
      "expires_at": "2026-09-19T10:29:58Z",
      "extensions": {}
    }
  ],
  "within_batch_links": [],
  "provider_errors": [],
  "extensions": {}
}
```

Required batch fields are `schema_version`, `batch_id`, `request_id`,
`captured_at`, `query_context`, `observations` and `provider_errors`. Each
observation requires its local observation ID, one-based rank, provider/tool
identity, observed time, non-empty name, field-presence list, payload hash and
retention class.
Address, coordinates and native provider ID are nullable because real providers
do not expose the same fields. The ingester never invents a missing value.

`query_context` is minimized before storage: no user ID, conversation text,
credential or raw free-text profile is persisted. The storage policy may keep a
coarse location/search signature, but not the original query when its retention
class forbids it.

Across the WP7/WP6 wire, `rating` is null or a number on a normalized 0–5 scale.
When a provider uses another scale, WP7 records the original value/scale and
`normalization_policy_version` in the observation `extensions`; if a conversion
is not justified, the shared `rating` stays null. `price_level` is null or an
integer 0–4 under a pinned mapping, with the original provider value retained in
`extensions`. WP6 never compares ratings or prices whose normalization is
unknown.

### 2. Ingestion output: `POIIngestReceiptV1`

```json
{
  "schema_version": "poi-ingest-receipt/1.0",
  "batch_id": "01J...",
  "status": "committed",
  "idempotent_replay": false,
  "counts": {
    "received": 10,
    "inserted_observations": 7,
    "updated_observations": 3,
    "created_entities": 4,
    "linked_to_existing": 5,
    "ambiguous": 1,
    "rejected": 0
  },
  "assignments": [
    {
      "observation_id": "gmap:place:abc",
      "poi_id": "poi_01J...",
      "decision": "exact_provider_id",
      "confidence": 1.0,
      "merge_audit_id": "merge_01J..."
    }
  ],
  "warnings": [],
  "errors": [],
  "committed_at": "2026-08-20T10:30:01Z"
}
```

`status` is `committed`, `rejected` or `failed`. A repeated `batch_id` with the
same content hash returns the original logical receipt with
`idempotent_replay=true`; reusing the ID with different content is rejected.
`ambiguous` creates a review/audit record and separate entities, not an automatic
merge. A failed transaction exposes typed, sanitized errors and writes no partial
batch.

### 3. Canonical database contract

The minimum logical tables are:

| Table | Required purpose and fields |
|---|---|
| `ingest_batch` | `batch_id`, content hash, schema version, captured/committed time, status and counts |
| `poi_entity` | stable `poi_id`, canonical name, nullable address/coordinates, categories, status, first/last seen and row version |
| `poi_source_observation` | unique `(provider_id, provider_record_id)` when available, otherwise deterministic snapshot key; `poi_id`, all nullable source fields, observed/expiry time, payload hash and retention class |
| `poi_recall_observation` | immutable membership of every accepted result in a recall: unique `(batch_id, observation_id)`, `poi_id`, source-observation key, one-based rank and observed time |
| `poi_alias` | normalized alias, language/script when known, `poi_id`, source and confidence |
| `poi_field_value` | `poi_id`, field name, typed value, source observation, selected flag and validity interval; conflicts are retained |
| `poi_merge_audit` | compared entity/observation IDs, decision, feature scores, policy version, timestamp and optional reviewer action |

Foreign keys, uniqueness constraints and migration tests are mandatory. A hard
merge never destroys source rows. Split/undo must be possible from the audit
record. Expiry purges prohibited source values and derived search indexes; a
minimal non-content tombstone may remain only when needed for idempotency.

### 4. Required MCP tool input: `search_local_pois`

The MCP server targets the pinned official SDK and protocol revision recorded at
project start. The v1 tool is read-only, idempotent and closed-world.

```json
{
  "query": "quiet cafe",
  "domain": "restaurant",
  "center": {"latitude": 1.333, "longitude": 103.742},
  "radius_m": 3000,
  "categories": ["cafe"],
  "min_rating": 4.0,
  "sources": ["serpapi-google-maps", "serpapi-yelp"],
  "freshness_days": 30,
  "limit": 10,
  "cursor": null
}
```

`query` and `center` are individually optional but at least one is required.
`domain` is one of the three POI domains. `radius_m` requires `center` and is
bounded to 50-50,000; `limit` is 1-20. Lists are de-duplicated, and
`additionalProperties=false` prevents an agent from smuggling unreviewed
filters into SQL. `cursor` is **reserved for the pagination stretch**: v1
clients omit it (or send null), and v1 answers with at most `limit` rows.

The checked-in input schema makes default/null behaviour explicit:

| Field | Required | Rule |
|---|:---:|---|
| `query` | no | null or trimmed 1–300 characters; either this or `center` is required |
| `domain` | yes | `restaurant`, `hotel` or `attraction` |
| `center` | no | null or paired latitude/longitude in valid ranges |
| `radius_m` | no | null without `center`; otherwise integer 50–50,000 |
| `categories`, `sources` | no | default `[]`; bounded de-duplicated strings |
| `min_rating` | no | null or number 0–5 on the shared normalized scale |
| `freshness_days` | no | null or integer 1–3,650 |
| `limit` | no | default 10; integer 1–20 |
| `cursor` | no | reserved for the pagination stretch; v1 clients omit it or send null |

### 5. Required MCP structured output

```json
{
  "schema_version": "local-poi-search/1.0",
  "snapshot_id": "poi-snapshot-01J...",
  "snapshot_at": "2026-08-20T10:31:00Z",
  "items": [
    {
      "poi_id": "poi_01J...",
      "name": "Example Cafe",
      "address": "1 Example Street, Singapore",
      "phone": null,
      "coordinates": {"latitude": 1.333, "longitude": 103.742},
      "distance_m": 120,
      "categories": ["cafe"],
      "rating": 4.4,
      "reviews_count": 120,
      "price_level": null,
      "url": "https://example.invalid/place/abc",
      "source_names": ["serpapi-google-maps"],
      "source_refs": [
        {
          "provider_id": "serpapi-google-maps",
          "provider_record_id": "abc",
          "source_observation_id": "gmap:place:abc"
        }
      ],
      "source_count": 1,
      "last_seen_at": "2026-08-20T10:29:58Z",
      "match_reasons": ["text", "category", "distance"],
      "field_provenance": {"rating": ["gmap:place:abc"]}
    }
  ],
  "next_cursor": null,
  "warnings": [],
  "diagnostics": {
    "candidate_count": 42,
    "returned_count": 1,
    "query_ms": 8,
    "index_version": "poi-index/1"
  }
}
```

`items` is always an array. `poi_id`, `name`, `categories`, `source_names`,
`source_refs`, `source_count`, `last_seen_at`, `match_reasons` and
`field_provenance` are required per item. Each `source_refs` member has a
non-empty `provider_id`, nullable `provider_record_id` and opaque bounded
`source_observation_id`; it contains no retained provider text. `source_count`
counts all retained source observations and may exceed the bounded refs returned
under the response-size policy. `address`, `phone`, `coordinates`, `distance_m`,
`rating`, `reviews_count`, `price_level` and `url` are nullable. A non-null
`phone` is a bounded normalized display string with source provenance; it is
never inferred from another POI. `distance_m` is non-null
only for a centred query; `rating` is on the shared 0–5 scale;
`reviews_count` is a non-negative integer; `price_level` is null or integer
0–4 under the pinned normalization policy. Missing/unknown is never encoded as
zero. **v1 always returns `next_cursor: null`** — pagination is stretch. If the
stretch is built, the cursor binds `snapshot_id`, the normalized-filter hash,
the last stable sort tuple and an expiry; using it with different filters or
after expiry returns `CURSOR_EXPIRED`/`INVALID_CURSOR` rather than silently
starting a new snapshot.

The same object is returned as MCP `structuredContent` and must validate against
the declared `outputSchema`; a short text content block may summarize the count
but is not the data source. Tool execution errors use `isError=true` and a safe
code such as `INVALID_FILTER`, `DB_UNAVAILABLE`, `DEADLINE_EXCEEDED` or
`CURSOR_EXPIRED`. SQL details and stored raw text never reach the model.

The declared output schema is a `oneOf` success and `LocalPOIErrorV1`. An error
returns no partial success object:

```json
{
  "schema_version": "local-poi-error/1.0",
  "error": {
    "code": "DB_UNAVAILABLE",
    "message": "Local POI search is temporarily unavailable.",
    "retryable": true,
    "field": null
  }
}
```

The MCP CallToolResult sets `isError=true`, places this object in
`structuredContent`, and may repeat only the safe message in a text content
block. Codes are `INVALID_FILTER`, `INVALID_CURSOR`, `CURSOR_EXPIRED`,
`DB_UNAVAILABLE`, `DEADLINE_EXCEEDED` or `INTERNAL_ERROR` (the two cursor codes
only occur with the pagination stretch); stack traces, SQL, filesystem paths
and stored provider text are forbidden.

### 6. MetaRec integration adapter

One MCP client adapter calls `search_local_pois`. Two thin ToolRegistry facade
specs (`local.hotel.search` and `local.attraction.search`) share
`provider_id=local-poi-mcp` and `service_id=local-poi-mcp`, while fixing their
respective domains. A third facade, `local.restaurant.search`, is **stretch**
(see below). The two core facades' public ToolSpec input is the strict union of
fields already produced by the current generic place-parameter path (the same
union keeps the stretch restaurant facade's input compatible with the
restaurant planner):
`{query, max_results?, location?, anchor_lat?, anchor_lng?, radius_meters?}`.
`query` is required; `max_results` defaults to 10; anchors must occur as a
valid pair; and `radius_meters` is accepted only with that pair. A dedicated
`_parameters_for_tool` branch runs before the generic `.search` fallback. It
maps `max_results -> limit`, fixed facade domain, `anchor_lat/anchor_lng ->
center`, and `radius_meters -> radius_m`. Text `location` may contribute only
to the bounded search query; it is never geocoded or treated as coordinates by
this adapter. Unknown fields are rejected rather than forwarded.

Add an explicit `normalize_tool_items` branch for `local.*`; otherwise the
current generic normalizer would discard the MCP envelope. It maps `poi_id ->
id`, fixed facade domain -> `domain`, `name -> title`, nullable `address ->
subtitle`, coordinates, rating and URL, `categories -> tags`, sorted
`source_names -> source` as one bounded string, and `match_reasons -> why` as
one deterministic bounded string. It returns the existing internal
RecommendationItem fields and keeps MCP diagnostics/provenance only in `raw`
until the current client-safe projection removes them. No array is assigned to
the current string-valued `source` or `why` fields.

That branch integrates `hotel` and `attraction` through the generic graph, which
is why exactly those two facades are core: one adapter, one normalizer branch,
no special-cased path. **Stretch — the restaurant facade.** Restaurant uses a
separate standalone path today, so serving it needs a fully deterministic
`local_restaurant_projection` into the existing `Restaurant` model (typed field
mapping, `price_level` never guessed into SGD, `distance_m` never presented as
walking time, refs bounded server-side, nothing invented). Attempt it only after
both core facades pass acceptance, and freeze the field-by-field mapping with
your supervisor first.

Local descriptions or retained provider text are not inserted into an LLM
prompt, and the result is not mislabelled as Google Maps/Yelp data. The facades
are **standalone-only in v1**, and that gate is yours: an itinerary execution
never resolves or dispatches a `local.*` facade. Enabling them for itinerary is out of scope for this project.

**Facade visibility is a gate you own yourselves.**
The facades are advertised only when (a) the feature flag is on, (b) WP6's own
cached probe — MCP transport handshake, `list_tools` entry and pinned schema
hash under a bounded deadline — last succeeded, and (c) the execution context is
standalone. The gate is re-checked at dispatch, so a server that dies after
planning returns a typed failure, and a public-provider outage does not by
itself hide a healthy local tool. If WP7's provider-health layer is also merged, your probe can register there
as a second check. That integration is optional and is **not** part of your
acceptance.

For ingestion, a feature-flagged asynchronous `poi_observation_sink` is invoked
at the generic/restaurant graph-to-service boundary once a provider batch is in
`POIObservationBatchV1` form — produced by your own D1 fixture producer in all tests, and by WP7's layer if
it is merged. It is not called inside the synchronous ToolRegistry worker and
therefore cannot extend a provider's physical timeout or cause its call to be
retried. The sink records successful, empty and failed batches (the latter have
`provider_errors` and zero observations), uses `batch_id` for idempotency, and
has a bounded queue/deadline. `best_effort` mode returns recommendations with a
typed persistence warning; the evaluation-only `required` mode fails visibly so
transaction behaviour can be tested. No request is silently dropped.

The sink accepts only externally sourced WP7 observations. WP7 emits a separate
external-only batch, and the sink defensively rejects any observation whose
`provider_id` is `local-poi-mcp` or whose `tool_name` starts with `local.` using
`SELF_INGEST_FORBIDDEN`; no entity, source row, recall-membership row or
`last_seen_at` value changes. A local MCP search is a read of existing POIs, not
a new provider observation. If access logging is enabled, it may append a
bounded audit event containing query hash and returned `poi_id`s, but it never
feeds the ingestion contract. Successful, empty and failed **external** recalls
remain recorded as required above.

The adapter is feature-flagged. With it disabled or the local MCP server down,
the current online path is unchanged. Itinerary code is not modified, and itinerary use is out of scope for this
project.

## Deliverables

1. **D1 - Contract pack and data sheet.** JSON Schemas, examples, provider-field
   retention matrix, threat model and a fixture producer compatible with WP7.
2. **D2 - Database and migrations.** Repository interface, SQLite WAL store,
   constraints, indexes, migration/rollback checks, backup/restore and expiry.
3. **D3 - Identity pipeline.** Exact native-ID and deterministic-key matching,
   normalized-name/address/coordinate candidate generation with conservative
   deterministic accept rules, abstention for ambiguous pairs and a reversible
   merge audit. Learned/fuzzy pair scoring and a review queue are stretch.
4. **D4 - Transactional ingester.** Batch validation, idempotent upsert through
   one serialized writer, crash/restart tests and typed receipts.
5. **D5 - Local retrieval engine.** Text/category/spatial/freshness filters,
   bounded ranking and score/reason diagnostics. Cursor pagination is stretch.
6. **D6 - MCP server and conformance tests.** The required tool, declared input
   and output schemas, in-memory client tests, stdio demo, size/time limits and
   sanitized errors.
7. **D7 - Agent adapter and live demonstration.** The two feature-flagged facade
   specs, contract mapping, the self-owned visibility gate, fallback behaviour
   and a demo that first ingests an online batch and then answers with the
   provider unavailable.
8. **D8 - Reproducible evaluation.** One offline command emits per-case outputs,
   aggregate metrics, confidence intervals, latency, storage size and versions.

## Interim Report (required, project midpoint / end of Semester 1)

The Interim Report is a real project deliverable and its preparation is included
in the workload. It must contain:

- a student-authored map of the current POI retrieval, normalization and agent
  tool path, including the exact proposed integration seams;
- a reproduced no-persistence baseline and measured duplicate examples;
- the frozen v1 input/output schemas, database ER design, retention decisions,
  threat model and evaluation plan; and
- a division-of-work and risk register for the second semester.

A preliminary ingester, MCP call or UI demo is welcome but **optional** at this
stage. A strong report may contain no production feature if the system
understanding, contracts, baseline evidence and experiment plan are complete.

## Evaluation protocol

- Build gold clusters from at least 400 observations across at least 150 POIs;
  double-label a stratified subset to measure agreement. Split by canonical POI and
  geographic area; do not split derived pairs at random.
- Compare exact-native-ID, normalized-name+distance, the current within-run
  heuristic, and the proposed staged resolver. Two things to know before you
  wire that third arm up: the "current within-run heuristic" is
  `generic_graph._same_recommendation` + `_merge_recommendation_items`, and among the three POI domains it exists for **hotel and attraction only** — the restaurant path
  (`restaurant_graph.py`) has no de-duplication at all, and `gmap.source_matcher`
  is a `passthrough` stub that is filtered out of the allowlist. So for
  restaurant, run that arm as a *ported* heuristic and label it as such; for
  hotel and attraction it is the genuine incumbent. Report candidate recall,
  pairwise precision/recall/F1 and B³ cluster scores. Over-merges are reported
  separately and cost more than abstentions.
- Construct 40-60 frozen local-search queries over a permitted snapshot. Pool
  top-20 results from all systems for blinded 0/1/2 relevance labels. Report
  NDCG@10, judged-pool Recall@10, zero-result rate, source coverage and freshness
  slices. This is judged-pool recall, not catalogue-wide recall.
- Test duplicate and reordered batches (the writer is serialized, so concurrent
  submissions queue rather than interleave); injected crash before commit;
  migration up/down on a copied fixture; expiry; merge undo; malformed MCP
  calls; prompt-like provider text; and database outage.
- Benchmark at 10k and 100k source observations on a named machine. Network
  access is never needed by the acceptance tests.

## Measurable outcomes

| | Target |
|---|---|
| **Accept** | 100% idempotency across duplicate/reordered batch fixtures; an ID collision with different content is always rejected |
| **Accept** | Recalling the same native provider record in two distinct batches produces one source record/entity and two immutable `poi_recall_observation` rows with their original ranks |
| **Accept** | Zero partial commits in crash/failure tests and byte-equivalent logical search results after restart/backup-restore |
| **Accept** | Entity-disjoint pairwise precision and B³ precision at least 0.95, with blocker/candidate recall at least 0.95; recall/F1 and all ambiguity rates are also reported |
| **Accept** | The locked paired 95% CI lower bound for NDCG@10 improvement is above the pilot-frozen minimum versus current-run-only retrieval, or the project reports a defensible null result while meeting all systems criteria |
| **Accept** | p95 `search_local_pois` latency at 100k observations is at most 100 ms for `limit=10` on the declared laptop; response size and candidate bounds are always enforced |
| **Accept** | MCP input and structured output validate for every fixture; invalid calls return typed errors with zero SQL/secret leakage |
| **Accept** | Facade tests prove `max_results -> limit`, fixed domain, paired `anchor_lat/anchor_lng -> center`, `radius_meters -> radius_m`, and text-only `location`; generic hotel/attraction results pass current strict API validators, with string-valued `source`/`why` and no invented item IDs |
| **Accept** | The self-owned gate hides both facades before the LLM whenever the flag is off or the cached MCP handshake/schema probe fails, restores them only after a fresh successful probe, and is re-checked at dispatch |
| **Accept** | Replaying local MCP output into the sink returns `SELF_INGEST_FORBIDDEN` and leaves entity/source/recall counts and `last_seen_at` unchanged |
| **Accept** | Feature-off MetaRec outputs are unchanged; MCP-down tests fall back without retry loops; with the feature on, no itinerary execution ever resolves or dispatches a `local.*` facade (the context gate is yours; any WP7 check is optional extra protection) |
| **Stretch** | Restaurant-serving facade with its frozen deterministic `local_restaurant_projection`, passing the standalone path's strict validators |
| **Stretch** | Learned/fuzzy pair scoring with an ambiguity review queue/UI |
| **Stretch** | Cursor pagination with snapshot-bound tokens and `CURSOR_EXPIRED`/`INVALID_CURSOR` semantics |
| **Stretch** | PostgreSQL repository adapter with the same conformance suite |

Quality thresholds are checked after a Semester 1 pilot and frozen before the
locked test is opened. A null retrieval lift can still support a good research
report, but it does not excuse contract, privacy or correctness failures.

## Workload plan (2 people, 2 semesters)

| Phase | Weeks | Person A - data/identity/retrieval | Person B - storage/ingestion/MCP |
|---|---|---|---|
| Understand and freeze | S1 w1-4 | Source fields, match guide, gold-universe plan | ER model, transactions, retention; agent/MCP path and schemas |
| First implementation | S1 w5-9 | Normalizers, exact/deterministic rules, baseline runner | Migrations, repositories, batch idempotency |
| Interim | S1 w10-13 | Pilot labels/error slices | Transaction/retention design; migration or crash fixture optional; joint Interim Report |
| Complete system | S2 w1-5 | Deterministic resolver hardening, merge undo, local-search ranking | Backup/restore, scale indexes, MCP server, the two facade ToolSpecs, gate and fallback |
| Locked evaluation | S2 w6-10 | Cluster and retrieval judgments | Correctness/scale and MCP/integration/outage benchmarks |
| Handoff | S2 w11-13 | Joint reproducibility run, report, documentation, demo and viva preparation | |

## Challenges and risks

- **Identity is not string equality.** Chain outlets, co-located businesses,
  relocations and bilingual aliases require a written identity policy.
- **Provider terms can override the desired cache.** The system must skip or
  expire fields that cannot lawfully be retained; a hash is not a copy of the
  data and cannot reconstruct it.
- **Over-merges are hard to undo without provenance.** Every merge needs source
  membership and an audit trail; canonical values alone are insufficient.
- **MCP is an attack boundary.** Bound schemas and output sizes, parameterized
  SQL, read-only tools, local transport defaults and hostile-text fixtures are
  mandatory.
- **Benchmark leakage.** Thresholds are tuned on development POIs; the locked
  entities and queries are opened once.

## Coding agents vs independent thinking

Coding agents can scaffold SQLAlchemy models, migrations, Pydantic schemas,
indexes and MCP handlers. The viva focuses on decisions a generated scaffold
cannot justify: the POI identity definition, retention policy, transaction and
idempotency semantics, experimental sampling, threshold selection and analysis
of over-merges and retrieval failures.

## Boundary

Students may add an isolated local POI package, MCP server/client, fixture
adapter and feature-flagged ToolRegistry facades. They may not edit itinerary
modules, solver/retrieval logic, or make the local database an unreviewed source
of truth for production recommendations. No credential, raw private query or
unapproved provider catalogue is committed. See [the collection rules](../README.md).

## Reading list

| Reference | Read it for |
|---|---|
| [Model Context Protocol specification, current revision](https://modelcontextprotocol.io/specification/latest) | Normative tool discovery/call, JSON Schema, structured result and error contracts; pin the revision used |
| [Official MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) | Typed server/client implementation and in-memory conformance testing; pin a supported release |
| Konda et al., **Magellan: Toward Building Entity Matching Management Systems**, VLDB 2016 ([paper](https://www.vldb.org/pvldb/vol9/p1197-pkonda.pdf)) | End-to-end sampling, labeling, blocking and matching workflow |
| Bagga & Baldwin, **Entity-Based Cross-Document Coreferencing Using the Vector Space Model**, 1998 ([ACL](https://aclanthology.org/P98-1012/)) | B³ cluster evaluation and why pair accuracy is insufficient |
| SQLite, [transaction](https://www.sqlite.org/lang_transaction.html) and [WAL](https://www.sqlite.org/wal.html) documentation | Crash, reader/writer and durability semantics; documentation is not a substitute for fault tests |

# Local POI Database ER Diagram

This document defines the SQLite relational model for the WP6 Local POI Memory. It is derived from the following versioned JSON boundaries:

- `POIObservationBatchV1` ingestion input;
- `POIIngestReceiptV1` ingestion response;
- `search_local_pois` MCP tool input;
- `LocalPOISearchV1` MCP success output; and
- `LocalPOIErrorV1` MCP error output.

The JSON objects are service contracts, not direct database tables. The relational design separates canonical POI identity, provider identity, provider observations, batch-level receipts, and per-observation decisions into five tables.

Implementation update (steps 2–4): schema version 1 preserves all five tables,
adds replay metadata to receipts, and defines expiry/transaction behaviour in
[ingestion-and-retention.md](ingestion-and-retention.md). MCP/search sections below
are design references for the deferred step 5, not implemented features.

> **Student A proposal (commit 2):** schema version 2 adds the tables
> `poi_merge_audit` and `poi_match_index`, adds `status` and
> `possible_duplicate_of` to `pois`, lets `confidence` be null, and lets an
> "ambiguous" decision select an unresolved place. The tables below describe
> version 1; the changes are listed in
> [student-a-proposals.md](student-a-proposals.md).

## 1. Overall ER diagram

```mermaid
erDiagram
    POIS {
        TEXT poi_id PK
        TEXT domain
        TEXT canonical_name
        TEXT canonical_address
        TEXT canonical_phone
        REAL latitude
        REAL longitude
        TEXT categories_json
    }

    POI_SOURCES {
        TEXT provider_id PK
        TEXT provider_record_id PK
        TEXT poi_id FK
    }

    RECEIPTS {
        TEXT batch_id PK
        TEXT input_schema_version
        TEXT receipt_schema_version
        TEXT request_id
        TEXT captured_at
        TEXT query_context_json
        TEXT within_batch_links_json
        TEXT provider_errors_json
        TEXT input_extensions_json
        TEXT status
        TEXT counts_json
        TEXT warnings_json
        TEXT errors_json
        TEXT committed_at
        TEXT input_hash
        TEXT receipt_json
        TEXT replay_until
    }

    POI_OBSERVATIONS {
        TEXT batch_id PK,FK
        TEXT observation_id PK
        TEXT provider_id FK
        TEXT provider_record_id FK
        INTEGER rank
        TEXT tool_name
        TEXT observed_at
        TEXT name
        TEXT address
        REAL latitude
        REAL longitude
        TEXT categories_json
        TEXT phone
        TEXT url
        REAL rating
        INTEGER reviews_count
        INTEGER price_level
        TEXT field_presence_json
        TEXT raw_payload_hash
        TEXT retention_class
        TEXT expires_at
        TEXT extensions_json
    }

    OBSERVATION_DECISIONS {
        TEXT batch_id PK,FK
        TEXT observation_id PK,FK
        TEXT poi_id FK
        TEXT decision
        REAL confidence
        TEXT merge_audit_id
    }

    POIS o|--o{ POI_SOURCES : "currently maps"
    POI_SOURCES ||--o{ POI_OBSERVATIONS : "observed as"
    RECEIPTS ||--o{ POI_OBSERVATIONS : "summarizes"
    POI_OBSERVATIONS ||--o| OBSERVATION_DECISIONS : "resolved by"
    POIS o|--o{ OBSERVATION_DECISIONS : "selected by"
```

### Cardinality notation

| Symbol | Meaning |
| --- | --- |
| `||` | Exactly one |
| `o|` | Zero or one |
| `o{` | Zero or many |

### Relationship summary

| Parent | Child | Cardinality | Meaning |
| --- | --- | --- | --- |
| `POIS` | `POI_SOURCES` | One POI to zero or many sources; each source maps to zero or one POI | A provider record can be unresolved while its deduplication decision is ambiguous or rejected. |
| `POI_SOURCES` | `POI_OBSERVATIONS` | One source to zero or many observations; each observation has exactly one source | The same provider record may be observed again in later batches. |
| `RECEIPTS` | `POI_OBSERVATIONS` | One receipt to zero or many observations; each observation belongs to exactly one receipt | A batch can have no observations when a provider-level error occurs. |
| `POI_OBSERVATIONS` | `OBSERVATION_DECISIONS` | One observation to zero or one decision; each decision belongs to exactly one observation | An observation can temporarily lack a decision while its batch is being processed. |
| `POIS` | `OBSERVATION_DECISIONS` | One POI to zero or many decisions; each decision selects zero or one POI | Ambiguous or rejected decisions have a null `poi_id`. |

There is no direct foreign key between `POIS` and `POI_OBSERVATIONS`. Provider lineage is followed through `POI_SOURCES`, while the historical result of deduplication is recorded separately in `OBSERVATION_DECISIONS`.

## 2. `POIS`

### Purpose

`POIS` is the canonical source of truth for deduplicated points of interest. One row represents one real-world POI, even when multiple providers have returned records for it. It stores only the consolidated fields required by the current local-search contract.

Provider-specific values such as `rating`, `reviews_count`, `price_level`, and `url` remain in `POI_OBSERVATIONS`. They are selected from suitable observations when a search response is constructed.

### Attributes

| Attribute | SQLite type | Key / constraint | Explanation |
| --- | --- | --- | --- |
| `poi_id` | `TEXT` | Primary key; not null | Stable canonical POI identifier returned through the ingestion receipt and MCP search output. No separate integer surrogate key is required for this draft. |
| `domain` | `TEXT` | Not null | MetaRec domain used for filtering, such as `restaurant`. It originates from the ingestion query context. |
| `canonical_name` | `TEXT` | Not null | Consolidated display name selected for the POI. |
| `canonical_address` | `TEXT` | Nullable | Consolidated address selected for the POI. |
| `canonical_phone` | `TEXT` | Nullable | Consolidated phone number selected for the POI. |
| `latitude` | `REAL` | Nullable; check from `-90` to `90` when present | Canonical latitude used for radius filtering and distance calculation. |
| `longitude` | `REAL` | Nullable; check from `-180` to `180` when present | Canonical longitude used for radius filtering and distance calculation. |
| `categories_json` | `TEXT` | Not null; valid JSON array; default `[]` | Canonical category strings selected from the linked observations, for example `["cafe"]`. |

### Example row

| Attribute | Example value |
| --- | --- |
| `poi_id` | `poi_01JEXAMPLECAFE001` |
| `domain` | `restaurant` |
| `canonical_name` | `Example Cafe` |
| `canonical_address` | `1 Example Street, Singapore` |
| `canonical_phone` | `NULL` |
| `latitude` | `1.333` |
| `longitude` | `103.742` |
| `categories_json` | `["cafe"]` |

## 3. `POI_SOURCES`

### Purpose

`POI_SOURCES` represents the stable identity of a record within an external provider and its current mapping to a canonical POI. The composite provider key lets WP6 recognise the same provider record when it appears in later ingestion batches.

`poi_id` is nullable because WP6 can receive and preserve a provider record before confidently assigning it to a canonical POI. Once resolved, later observations with the same `(provider_id, provider_record_id)` can use this mapping for exact-provider-ID matching.

### Attributes

| Attribute | SQLite type | Key / constraint | Explanation |
| --- | --- | --- | --- |
| `provider_id` | `TEXT` | Composite primary key; not null | Identifies the provider or provider adapter, such as `serpapi-google-maps`. |
| `provider_record_id` | `TEXT` | Composite primary key; not null | Identifier assigned to the record by that provider, such as a Google Place ID. |
| `poi_id` | `TEXT` | Nullable foreign key → `POIS.poi_id` | Current canonical POI associated with the provider record. It remains null if no canonical assignment has been accepted. |

Composite primary key:

```text
PRIMARY KEY (provider_id, provider_record_id)
```

### Example data

| `provider_id` | `provider_record_id` | `poi_id` |
| --- | --- | --- |
| `serpapi-google-maps` | `abc` | `poi_01JEXAMPLECAFE001` |
| `serpapi-google-maps` | `unresolved-123` | `NULL` |

The first record has been resolved to a canonical POI. The second provider record is known to WP6 but has not been confidently assigned.

## 4. `POI_OBSERVATIONS`

### Purpose

`POI_OBSERVATIONS` stores what a provider reported during a particular ingestion batch. These fields are evidence from the provider at a specific time; they are not automatically the canonical values in `POIS`.

The same provider record can therefore have multiple observations across different batches. This supports freshness checks, provider provenance, retention, and reconstruction of local-search fields such as ratings and source references.

### Attributes

| Attribute | SQLite type | Key / constraint | Explanation |
| --- | --- | --- | --- |
| `batch_id` | `TEXT` | Composite primary key; foreign key → `RECEIPTS.batch_id`; not null | Identifies the ingestion batch that contained the observation. |
| `observation_id` | `TEXT` | Composite primary key; not null | Identifies the observation within its batch. The same value may appear again in a later batch. |
| `provider_id` | `TEXT` | Composite foreign key with `provider_record_id`; not null | Provider that produced the observation. |
| `provider_record_id` | `TEXT` | Composite foreign key with `provider_id`; not null | Provider's stable identifier for the observed record. |
| `rank` | `INTEGER` | Nullable; positive when present | Position of the observation in the provider result list. |
| `tool_name` | `TEXT` | Not null | MetaRec tool that produced the observation, such as `gmap.search`. |
| `observed_at` | `TEXT` | Not null; UTC ISO 8601 timestamp | Time at which the provider result was observed. |
| `name` | `TEXT` | Not null | Name reported by the provider in this observation. |
| `address` | `TEXT` | Nullable | Address reported by the provider in this observation. |
| `latitude` | `REAL` | Nullable; check from `-90` to `90` when present | Latitude from `coordinates.latitude`. |
| `longitude` | `REAL` | Nullable; check from `-180` to `180` when present | Longitude from `coordinates.longitude`. |
| `categories_json` | `TEXT` | Not null; valid JSON array; default `[]` | Provider categories from the observation. |
| `phone` | `TEXT` | Nullable | Phone number reported in the observation. |
| `url` | `TEXT` | Nullable | Provider or listing URL reported in the observation. |
| `rating` | `REAL` | Nullable | Rating reported in the observation. |
| `reviews_count` | `INTEGER` | Nullable; non-negative when present | Review count reported in the observation. |
| `price_level` | `INTEGER` | Nullable | Normalized price level reported in the observation. The exact accepted range should follow the final JSON Schema. |
| `field_presence_json` | `TEXT` | Not null; valid JSON array; default `[]` | Names of fields explicitly present in the provider result, such as `["name","address","coordinates","rating"]`. |
| `raw_payload_hash` | `TEXT` | Not null | Hash supplied for the source payload, used to recognise unchanged provider data. |
| `retention_class` | `TEXT` | Not null | Retention rule assigned to the observation, such as `derived-fields-30d`. |
| `expires_at` | `TEXT` | Nullable; UTC ISO 8601 timestamp | Time at which the retained observation becomes eligible for expiry under its retention class. |
| `extensions_json` | `TEXT` | Not null; valid JSON object; default `{}` | Versioned extension data supplied with the observation. |

Composite primary key:

```text
PRIMARY KEY (batch_id, observation_id)
```

Composite source foreign key:

```text
FOREIGN KEY (provider_id, provider_record_id)
    REFERENCES POI_SOURCES (provider_id, provider_record_id)
```

### Example row

| Attribute | Example value |
| --- | --- |
| `batch_id` | `01JEXAMPLEBATCH001` |
| `observation_id` | `gmap:place:abc` |
| `provider_id` | `serpapi-google-maps` |
| `provider_record_id` | `abc` |
| `rank` | `1` |
| `tool_name` | `gmap.search` |
| `observed_at` | `2026-08-20T10:29:58Z` |
| `name` | `Example Cafe` |
| `address` | `1 Example Street, Singapore` |
| `latitude` | `1.333` |
| `longitude` | `103.742` |
| `categories_json` | `["cafe"]` |
| `phone` | `NULL` |
| `url` | `https://example.invalid/place/abc` |
| `rating` | `4.4` |
| `reviews_count` | `120` |
| `price_level` | `NULL` |
| `field_presence_json` | `["name","address","coordinates","rating"]` |
| `raw_payload_hash` | `sha256:example` |
| `retention_class` | `derived-fields-30d` |
| `expires_at` | `2026-09-19T10:29:58Z` |
| `extensions_json` | `{}` |

## 5. `RECEIPTS`

### Purpose

`RECEIPTS` stores one batch-level record for each successfully committed ingestion batch. Failed/rejected calls return a receipt without persisting one. It preserves the batch envelope needed to understand the observations and the outcome fields needed to reconstruct `POIIngestReceiptV1`.

`batch_id` is also the idempotency identity. When WP6 receives an already committed `batch_id` with the same normalized content hash, it returns the stored outcome rather than inserting the same observations again. Different content under that ID is rejected. The response field `idempotent_replay` is calculated for the current call and is not stored as a permanent fact because the first call returns `false` while a replay of the same batch returns `true`.

### Attributes

| Attribute | SQLite type | Key / constraint | Explanation |
| --- | --- | --- | --- |
| `batch_id` | `TEXT` | Primary key; not null | Stable batch identifier used for idempotent ingestion and returned in the receipt. |
| `input_schema_version` | `TEXT` | Not null | Version of the accepted ingestion input, for example `poi-observation-batch/1.0`. |
| `receipt_schema_version` | `TEXT` | Not null | Version of the generated receipt, for example `poi-ingest-receipt/1.0`. |
| `request_id` | `TEXT` | Not null | Opaque upstream request or run identifier supplied by the caller. It is trace information, not the idempotency key. |
| `captured_at` | `TEXT` | Not null; UTC ISO 8601 timestamp | Batch capture time supplied in the ingestion input. |
| `query_context_json` | `TEXT` | Not null; valid JSON object | Stores minimized query context: domain, language, center and radius; location text is excluded. |
| `within_batch_links_json` | `TEXT` | Not null; valid JSON array; default `[]` | Reserved at `[]`; nonempty links are rejected until their semantics are defined. |
| `provider_errors_json` | `TEXT` | Not null; valid JSON array; default `[]` | Stores sanitized provider-error codes/counts, not raw messages. These are distinct from WP6 ingestion failures. |
| `input_extensions_json` | `TEXT` | Not null; valid JSON object; default `{}` | Reserved at `{}`; arbitrary batch extensions are not persisted by v1. |
| `status` | `TEXT` | Not null | Ingestion outcome returned to the caller, such as `committed`. |
| `counts_json` | `TEXT` | Not null; valid JSON object | Stores the receipt count object: received, inserted or updated observations, created entities, existing links, ambiguous records and rejected records. |
| `warnings_json` | `TEXT` | Not null; valid JSON array; default `[]` | Stores receipt warnings returned by WP6. |
| `errors_json` | `TEXT` | Not null; valid JSON array; default `[]` | Stores ingestion errors returned by WP6. This is separate from MCP search errors. |
| `committed_at` | `TEXT` | Nullable for legacy compatibility; required for committed rows | Time when the batch transaction committed. |
| `input_hash` | `TEXT` | Nullable for migrated rows | SHA-256 digest of the validated normalized batch; detects changed-content replay. |
| `receipt_json` | `TEXT` | Nullable; valid JSON object | Logical receipt without the per-call `idempotent_replay` flag, preserved even after evidence expiry. |
| `replay_until` | `TEXT` | Nullable UTC timestamp | Earliest eligible cleanup date; null while nonexpiring batch evidence remains. |

### Example row

| Attribute | Example value |
| --- | --- |
| `batch_id` | `01JEXAMPLEBATCH001` |
| `input_schema_version` | `poi-observation-batch/1.0` |
| `receipt_schema_version` | `poi-ingest-receipt/1.0` |
| `request_id` | `restaurant-request-001` |
| `captured_at` | `2026-08-20T10:30:00Z` |
| `query_context_json` | `{"domain":"restaurant","language":"en","center":{"latitude":1.333,"longitude":103.742},"radius_m":3000}` |
| `within_batch_links_json` | `[]` |
| `provider_errors_json` | `[]` |
| `input_extensions_json` | `{}` |
| `status` | `committed` |
| `counts_json` | `{"received":1,"inserted_observations":1,"updated_observations":0,"created_entities":0,"linked_to_existing":1,"ambiguous":0,"rejected":0}` |
| `warnings_json` | `[]` |
| `errors_json` | `[]` |
| `committed_at` | `2026-08-20T10:30:01Z` |

## 6. `OBSERVATION_DECISIONS`

### Purpose

`OBSERVATION_DECISIONS` stores the deduplication outcome for an observation in a particular batch. These rows form the `assignments` array returned in `POIIngestReceiptV1` and preserve the original outcome for idempotent replay.

This table is separate from `POI_SOURCES` because the two records describe different facts:

- `POI_SOURCES` stores the provider record's current mapping to a canonical POI.
- `OBSERVATION_DECISIONS` stores the historical decision made for one observation in one batch.

### Attributes

| Attribute | SQLite type | Key / constraint | Explanation |
| --- | --- | --- | --- |
| `batch_id` | `TEXT` | Composite primary key and part of composite foreign key → `POI_OBSERVATIONS`; not null | Identifies the batch containing the decided observation. |
| `observation_id` | `TEXT` | Composite primary key and part of composite foreign key → `POI_OBSERVATIONS`; not null | Identifies the observation whose deduplication outcome is stored. |
| `poi_id` | `TEXT` | Nullable foreign key → `POIS.poi_id` | Canonical POI selected by the decision. It is null for outcomes that do not resolve to a POI, such as ambiguous or rejected observations. |
| `decision` | `TEXT` | Not null | Decision label returned in the ingestion receipt, such as `exact_provider_id`. The final allowed values should be fixed in the JSON Schema and matching guide. |
| `confidence` | `REAL` | Not null; check from `0.0` to `1.0` | Confidence associated with the assignment decision. |
| `merge_audit_id` | `TEXT` | Nullable | Identifier returned by the deduplication component when it creates a merge-audit reference. No separate merge-audit table is introduced until that object is formally defined. |

Composite primary and observation foreign key:

```text
PRIMARY KEY (batch_id, observation_id)

FOREIGN KEY (batch_id, observation_id)
    REFERENCES POI_OBSERVATIONS (batch_id, observation_id)
```

### Example row

| Attribute | Example value |
| --- | --- |
| `batch_id` | `01JEXAMPLEBATCH001` |
| `observation_id` | `gmap:place:abc` |
| `poi_id` | `poi_01JEXAMPLECAFE001` |
| `decision` | `exact_provider_id` |
| `confidence` | `1.0` |
| `merge_audit_id` | `merge_01JEXAMPLE001` |

## 7. Important design rules

### 7.1 Canonical data and observed data are intentionally separate

Some fields appear in both `POIS` and `POI_OBSERVATIONS`, but they represent different facts:

| Canonical field | Observation field | Difference |
| --- | --- | --- |
| `POIS.canonical_name` | `POI_OBSERVATIONS.name` | Selected consolidated name versus the exact name reported by one provider at one time. |
| `POIS.canonical_address` | `POI_OBSERVATIONS.address` | Selected consolidated address versus the provider-reported address. |
| `POIS.canonical_phone` | `POI_OBSERVATIONS.phone` | Selected consolidated phone versus the provider-reported phone. |
| `POIS.latitude`, `longitude` | `POI_OBSERVATIONS.latitude`, `longitude` | Canonical coordinates versus coordinates reported in one observation. |
| `POIS.categories_json` | `POI_OBSERVATIONS.categories_json` | Canonical categories versus provider categories. |

This is not accidental duplication: `POIS` stores current canonical state, while `POI_OBSERVATIONS` stores source evidence.

### 7.2 Text identifiers are used directly

The versioned contracts expose stable text identifiers such as `poi_id`, `batch_id`, `observation_id`, `provider_id`, and `provider_record_id`. This draft uses them directly as primary and foreign keys instead of introducing unused integer surrogate keys.

### 7.3 JSON columns preserve approved nested values

SQLite stores the nested arrays and objects as `TEXT` containing valid JSON. Implementations should validate these columns with SQLite JSON functions where available, for example `CHECK(json_valid(categories_json))`.

### 7.4 Foreign-key enforcement must be enabled

SQLite applications must enable foreign-key enforcement for every database connection:

```sql
PRAGMA foreign_keys = ON;
```

### 7.5 Batch idempotency

`RECEIPTS.batch_id` plus `input_hash` define replay equivalence. Ingestion of a new batch writes the receipt, sources, observations, decisions, and canonical POI changes in one transaction. A replay of an already committed `batch_id` reads the stored outcome and returns `idempotent_replay: true` without inserting duplicate observations.

## 8. Future MCP search projection (step 5 deferred)

Not every field in `LocalPOISearchV1` needs a stored database column. Future retrieval must use live eligible observations and rebuild its projection rather than blindly serving a stale `POIS` cache. The following is an initial design mapping, not an implemented search API.

| Search-output field | Source |
| --- | --- |
| `poi_id`, `name`, `address`, `phone`, `coordinates`, `categories` | `POIS` |
| `rating`, `reviews_count`, `price_level`, `url` | Selected fresh `POI_OBSERVATIONS` row or rows |
| `source_names` | Distinct `POI_SOURCES.provider_id` values linked to the POI |
| `source_refs` | `POI_SOURCES` joined with the selected `POI_OBSERVATIONS` rows |
| `source_count` | Count of distinct linked source records |
| `last_seen_at` | Maximum eligible `POI_OBSERVATIONS.observed_at` for the POI |
| `distance_m` | Calculated from the search centre and canonical POI coordinates |
| `match_reasons` | Generated by the search logic based on text, category and distance matches |
| `field_provenance` | Generated from the observation IDs used to supply returned fields |
| `snapshot_id`, `snapshot_at` | Generated when the search result snapshot is produced |
| `next_cursor` | Generated by pagination logic |
| `warnings`, `diagnostics` | Generated by the MCP search service |

The `search_local_pois` input is a read-only query contract. Its fields are used to filter and rank records and therefore do not require a separate table in this five-table persistence model.

## Appendix A: `POIObservationBatchV1`

```json
{
  "schema_version": "poi-observation-batch/1.0",
  "batch_id": "01JEXAMPLEBATCH001",
  "request_id": "restaurant-request-001",
  "captured_at": "2026-08-20T10:30:00Z",
  "query_context": {
    "domain": "restaurant",
    "language": "en",
    "location_text": "Jurong East",
    "center": {
      "latitude": 1.333,
      "longitude": 103.742
    },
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
      "coordinates": {
        "latitude": 1.333,
        "longitude": 103.742
      },
      "categories": ["cafe"],
      "phone": null,
      "url": "https://example.invalid/place/abc",
      "rating": 4.4,
      "reviews_count": 120,
      "price_level": null,
      "field_presence": ["name", "address", "coordinates", "rating"],
      "raw_payload_hash": "sha256:example",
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

## Appendix B: `POIIngestReceiptV1`

```json
{
  "schema_version": "poi-ingest-receipt/1.0",
  "batch_id": "01JEXAMPLEBATCH001",
  "status": "committed",
  "idempotent_replay": false,
  "counts": {
    "received": 1,
    "inserted_observations": 1,
    "updated_observations": 0,
    "created_entities": 0,
    "linked_to_existing": 1,
    "ambiguous": 0,
    "rejected": 0
  },
  "assignments": [
    {
      "observation_id": "gmap:place:abc",
      "poi_id": "poi_01JEXAMPLECAFE001",
      "decision": "exact_provider_id",
      "confidence": 1.0,
      "merge_audit_id": "merge_01JEXAMPLE001"
    }
  ],
  "warnings": [],
  "errors": [],
  "committed_at": "2026-08-20T10:30:01Z"
}
```

## Appendix C: `search_local_pois` input

```json
{
  "query": "quiet cafe",
  "domain": "restaurant",
  "center": {
    "latitude": 1.333,
    "longitude": 103.742
  },
  "radius_m": 3000,
  "categories": ["cafe"],
  "min_rating": 4.0,
  "sources": ["serpapi-google-maps", "serpapi-yelp"],
  "freshness_days": 30,
  "limit": 10,
  "cursor": null
}
```

## Appendix D: `LocalPOISearchV1` success output

```json
{
  "schema_version": "local-poi-search/1.0",
  "snapshot_id": "poi-snapshot-01JEXAMPLE001",
  "snapshot_at": "2026-08-20T10:31:00Z",
  "items": [
    {
      "poi_id": "poi_01JEXAMPLECAFE001",
      "name": "Example Cafe",
      "address": "1 Example Street, Singapore",
      "phone": null,
      "coordinates": {
        "latitude": 1.333,
        "longitude": 103.742
      },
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
      "field_provenance": {
        "rating": ["gmap:place:abc"]
      }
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

## Appendix E: `LocalPOIErrorV1`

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

The MCP output schema is a `oneOf` between the success object in Appendix D and the error object in Appendix E. An error response does not include a partial success object.

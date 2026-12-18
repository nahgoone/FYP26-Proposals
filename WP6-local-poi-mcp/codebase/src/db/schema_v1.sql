-- Student A proposal (commit 2): an unchanged copy of the version 1 schema.
-- It is never applied to a database. migrations.py reads it only to check that
-- a version 1 database has the expected layout before upgrading it to version 2.
-- Original header:
-- Initial schema for a NEW database, not a migration of an existing database.
-- Requires SQLite >= 3.38 (STRICT tables and built-in JSON functions).
-- Every future connection must also enable foreign_keys before transactions.
-- JSON element contents and timestamp formats are validated by contracts.py.
-- No cascading deletes: retention must explicitly handle dependent records.

PRAGMA foreign_keys = ON;

BEGIN;

CREATE TABLE pois (
    poi_id TEXT NOT NULL PRIMARY KEY CHECK (length(trim(poi_id)) > 0),
    domain TEXT NOT NULL CHECK (length(trim(domain)) > 0),
    canonical_name TEXT NOT NULL CHECK (length(trim(canonical_name)) > 0),
    canonical_address TEXT,
    canonical_phone TEXT,
    latitude REAL CHECK (latitude BETWEEN -90 AND 90),
    longitude REAL CHECK (longitude BETWEEN -180 AND 180),
    categories_json TEXT NOT NULL DEFAULT '[]'
        CHECK (CASE WHEN json_valid(categories_json)
                    THEN json_type(categories_json) = 'array' ELSE 0 END),
    CHECK ((latitude IS NULL) = (longitude IS NULL))
) STRICT;

CREATE TABLE poi_sources (
    provider_id TEXT NOT NULL CHECK (length(trim(provider_id)) > 0),
    provider_record_id TEXT NOT NULL CHECK (length(trim(provider_record_id)) > 0),
    poi_id TEXT,
    PRIMARY KEY (provider_id, provider_record_id),
    FOREIGN KEY (poi_id) REFERENCES pois (poi_id)
) STRICT;

CREATE TABLE receipts (
    batch_id TEXT NOT NULL PRIMARY KEY CHECK (length(trim(batch_id)) > 0),
    input_schema_version TEXT NOT NULL
        CHECK (input_schema_version = 'poi-observation-batch/1.0'),
    receipt_schema_version TEXT NOT NULL
        CHECK (receipt_schema_version = 'poi-ingest-receipt/1.0'),
    request_id TEXT NOT NULL CHECK (length(trim(request_id)) > 0),
    captured_at TEXT NOT NULL,
    query_context_json TEXT NOT NULL
        CHECK (CASE WHEN json_valid(query_context_json)
                    THEN json_type(query_context_json) = 'object' ELSE 0 END),
    within_batch_links_json TEXT NOT NULL DEFAULT '[]'
        CHECK (CASE WHEN json_valid(within_batch_links_json)
                    THEN json_type(within_batch_links_json) = 'array' ELSE 0 END),
    provider_errors_json TEXT NOT NULL DEFAULT '[]'
        CHECK (CASE WHEN json_valid(provider_errors_json)
                    THEN json_type(provider_errors_json) = 'array' ELSE 0 END),
    input_extensions_json TEXT NOT NULL DEFAULT '{}'
        CHECK (CASE WHEN json_valid(input_extensions_json)
                    THEN json_type(input_extensions_json) = 'object' ELSE 0 END),
    status TEXT NOT NULL CHECK (length(trim(status)) > 0),
    counts_json TEXT NOT NULL
        CHECK (CASE WHEN json_valid(counts_json)
                    THEN json_type(counts_json) = 'object' ELSE 0 END),
    warnings_json TEXT NOT NULL DEFAULT '[]'
        CHECK (CASE WHEN json_valid(warnings_json)
                    THEN json_type(warnings_json) = 'array' ELSE 0 END),
    errors_json TEXT NOT NULL DEFAULT '[]'
        CHECK (CASE WHEN json_valid(errors_json)
                    THEN json_type(errors_json) = 'array' ELSE 0 END),
    committed_at TEXT,
    input_hash TEXT CHECK (input_hash IS NULL OR (length(input_hash) = 71 AND input_hash GLOB 'sha256:*')),
    receipt_json TEXT CHECK (receipt_json IS NULL OR
        CASE WHEN json_valid(receipt_json) THEN json_type(receipt_json) = 'object' ELSE 0 END),
    replay_until TEXT,
    CHECK (status <> 'committed' OR committed_at IS NOT NULL)
) STRICT;

CREATE TABLE poi_observations (
    batch_id TEXT NOT NULL,
    observation_id TEXT NOT NULL CHECK (length(trim(observation_id)) > 0),
    provider_id TEXT NOT NULL,
    provider_record_id TEXT NOT NULL,
    rank INTEGER CHECK (rank > 0),
    tool_name TEXT NOT NULL CHECK (length(trim(tool_name)) > 0),
    observed_at TEXT NOT NULL,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    address TEXT,
    latitude REAL CHECK (latitude BETWEEN -90 AND 90),
    longitude REAL CHECK (longitude BETWEEN -180 AND 180),
    categories_json TEXT NOT NULL DEFAULT '[]'
        CHECK (CASE WHEN json_valid(categories_json)
                    THEN json_type(categories_json) = 'array' ELSE 0 END),
    phone TEXT,
    url TEXT,
    rating REAL,
    reviews_count INTEGER CHECK (reviews_count >= 0),
    price_level INTEGER,
    field_presence_json TEXT NOT NULL DEFAULT '[]'
        CHECK (CASE WHEN json_valid(field_presence_json)
                    THEN json_type(field_presence_json) = 'array' ELSE 0 END),
    raw_payload_hash TEXT NOT NULL CHECK (length(trim(raw_payload_hash)) > 0),
    retention_class TEXT NOT NULL CHECK (length(trim(retention_class)) > 0),
    expires_at TEXT,
    extensions_json TEXT NOT NULL DEFAULT '{}'
        CHECK (CASE WHEN json_valid(extensions_json)
                    THEN json_type(extensions_json) = 'object' ELSE 0 END),
    PRIMARY KEY (batch_id, observation_id),
    FOREIGN KEY (batch_id) REFERENCES receipts (batch_id),
    FOREIGN KEY (provider_id, provider_record_id)
        REFERENCES poi_sources (provider_id, provider_record_id),
    CHECK ((latitude IS NULL) = (longitude IS NULL))
) STRICT;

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

-- Index referencing columns that are not already prefixes of primary keys.
CREATE INDEX idx_poi_sources_poi ON poi_sources (poi_id);
CREATE INDEX idx_observations_source
    ON poi_observations (provider_id, provider_record_id);
CREATE INDEX idx_decisions_poi ON observation_decisions (poi_id);

CREATE INDEX idx_observations_expiry ON poi_observations (expires_at);
CREATE INDEX idx_observations_assigned ON observation_decisions (poi_id, batch_id, observation_id);
CREATE INDEX idx_receipts_replay_until ON receipts (replay_until);

PRAGMA user_version = 1;
COMMIT;

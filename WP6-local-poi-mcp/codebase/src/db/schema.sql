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
    -- Student A proposal (commit 2): a place made for an unsure ("ambiguous")
    -- record has status 'unresolved', and may name the place it might be a
    -- duplicate of. No foreign key, so cleanup can delete either place.
    -- See docs/student-a-proposals.md, change 2.
    status TEXT NOT NULL DEFAULT 'normal' CHECK (status IN ('normal', 'unresolved')),
    possible_duplicate_of TEXT CHECK (possible_duplicate_of IS NULL OR length(trim(possible_duplicate_of)) > 0),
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

-- Student A proposal (commit 2): one audit record per matching decision
-- (Match Guide Part A 11.4). It keeps IDs, the rule, the reason and the
-- evidence words, but no names, addresses, ratings or distances, because it is
-- kept permanently while those values expire. No foreign keys, so expiry
-- cleanup never has to delete it. The reviewer columns are left empty until a
-- later review and undo step. See docs/student-a-proposals.md, change 4.
CREATE TABLE poi_merge_audit (
    audit_id TEXT NOT NULL PRIMARY KEY CHECK (length(trim(audit_id)) > 0),
    batch_id TEXT NOT NULL CHECK (length(trim(batch_id)) > 0),
    observation_id TEXT NOT NULL CHECK (length(trim(observation_id)) > 0),
    poi_id TEXT,
    decision TEXT NOT NULL CHECK (length(trim(decision)) > 0),
    outcome TEXT NOT NULL CHECK (length(trim(outcome)) > 0),
    rule_id TEXT NOT NULL CHECK (length(trim(rule_id)) > 0),
    reason_code TEXT NOT NULL CHECK (length(trim(reason_code)) > 0),
    candidate_poi_ids_json TEXT NOT NULL DEFAULT '[]'
        CHECK (CASE WHEN json_valid(candidate_poi_ids_json)
                    THEN json_type(candidate_poi_ids_json) = 'array' ELSE 0 END),
    policy_version TEXT NOT NULL CHECK (length(trim(policy_version)) > 0),
    decision_json TEXT NOT NULL
        CHECK (CASE WHEN json_valid(decision_json)
                    THEN json_type(decision_json) = 'object' ELSE 0 END),
    created_at TEXT NOT NULL,
    reviewer_action TEXT,
    reviewed_at TEXT,
    undone_by_audit_id TEXT
) STRICT;

-- Student A proposal (commit 2): confidence may be NULL (no score is made;
-- the decision and its audit record are the explanation). An 'ambiguous'
-- decision may point to an 'unresolved' place; ingestion checks the status.
-- merge_audit_id links to the audit record. Column order is unchanged.
-- See docs/student-a-proposals.md, changes 1, 2 and 4.
-- Original column and check:
--   confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
--   CHECK (decision NOT IN ('ambiguous', 'rejected') OR poi_id IS NULL)
CREATE TABLE observation_decisions (
    batch_id TEXT NOT NULL,
    observation_id TEXT NOT NULL,
    poi_id TEXT,
    decision TEXT NOT NULL CHECK (length(trim(decision)) > 0),
    confidence REAL CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
    merge_audit_id TEXT CHECK (
        merge_audit_id IS NULL OR length(trim(merge_audit_id)) > 0
    ),
    PRIMARY KEY (batch_id, observation_id),
    FOREIGN KEY (batch_id, observation_id)
        REFERENCES poi_observations (batch_id, observation_id),
    FOREIGN KEY (poi_id) REFERENCES pois (poi_id),
    FOREIGN KEY (merge_audit_id) REFERENCES poi_merge_audit (audit_id),
    CHECK (decision <> 'rejected' OR poi_id IS NULL)
) STRICT;

-- Student A proposal (commit 2): the match index. One row per stored
-- observation: the cleaned keys the matching searches by, and the cleaned
-- copy of the listing ("bundle_json"), written by ingestion from the plan.
-- It holds names and addresses, so it is deleted with its observation by
-- expiry cleanup. See docs/student-a-proposals.md, change 5.
CREATE TABLE poi_match_index (
    batch_id TEXT NOT NULL,
    observation_id TEXT NOT NULL,
    provider_id TEXT NOT NULL,
    provider_record_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    exact_name_key TEXT,
    token_name_key TEXT,
    house_number TEXT,
    street TEXT,
    country TEXT,
    postcode TEXT,
    phone_key TEXT,
    website_key TEXT,
    latitude REAL CHECK (latitude BETWEEN -90 AND 90),
    longitude REAL CHECK (longitude BETWEEN -180 AND 180),
    fallback_key TEXT,
    bundle_json TEXT NOT NULL
        CHECK (CASE WHEN json_valid(bundle_json)
                    THEN json_type(bundle_json) = 'object' ELSE 0 END),
    PRIMARY KEY (batch_id, observation_id),
    FOREIGN KEY (batch_id, observation_id)
        REFERENCES poi_observations (batch_id, observation_id),
    FOREIGN KEY (provider_id, provider_record_id)
        REFERENCES poi_sources (provider_id, provider_record_id),
    CHECK ((latitude IS NULL) = (longitude IS NULL))
) STRICT;

-- Index referencing columns that are not already prefixes of primary keys.
CREATE INDEX idx_poi_sources_poi ON poi_sources (poi_id);
CREATE INDEX idx_observations_source
    ON poi_observations (provider_id, provider_record_id);
CREATE INDEX idx_decisions_poi ON observation_decisions (poi_id);

CREATE INDEX idx_observations_expiry ON poi_observations (expires_at);
CREATE INDEX idx_observations_assigned ON observation_decisions (poi_id, batch_id, observation_id);
CREATE INDEX idx_receipts_replay_until ON receipts (replay_until);

-- Student A proposal (commit 2): indexes for the match index lookups and the
-- audit table. See docs/student-a-proposals.md, changes 4 and 5.
CREATE INDEX idx_match_source ON poi_match_index (provider_id, provider_record_id, version);
CREATE INDEX idx_match_exact_name ON poi_match_index (exact_name_key);
CREATE INDEX idx_match_token_name ON poi_match_index (token_name_key);
CREATE INDEX idx_match_address ON poi_match_index (street, house_number);
CREATE INDEX idx_match_postcode ON poi_match_index (postcode);
CREATE INDEX idx_match_phone ON poi_match_index (phone_key);
CREATE INDEX idx_match_website ON poi_match_index (website_key);
CREATE INDEX idx_match_point ON poi_match_index (latitude, longitude);
CREATE INDEX idx_match_fallback ON poi_match_index (fallback_key);
CREATE INDEX idx_audit_observation ON poi_merge_audit (batch_id, observation_id);

-- Student A proposal (commit 2): schema version 2 (was 1).
PRAGMA user_version = 2;
COMMIT;

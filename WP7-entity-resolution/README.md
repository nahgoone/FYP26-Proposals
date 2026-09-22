# WP7 · Availability-Aware Multi-Provider POI Retrieval and Entity Resolution

[简体中文](README-zh.md) | **English**

> Unfamiliar term? Terms shared across the proposals are defined in the [shared glossary](../README.md#glossary).

| | |
|---|---|
| **Team size** | 2 |
| **Difficulty** | medium → challenging (●●●●○) |
| **Core scope** | Health-aware tool scoping on both retrieval paths; Google Maps–Yelp restaurant entity resolution; reproducible live capture/offline scoring |
| **Headline metrics** | invalid calls avoided during outages, provider recovery, pooled Recall@K/NDCG, blocker/pairwise/B³ quality and top-10 duplicate rate |

## Background

A recommendation agent is only as useful as the tools it can actually call.
Credentials expire, quotas are exhausted, providers return malformed data and a
service that was healthy one minute ago may be unavailable the next. Advertising
a dead tool to an LLM wastes tokens and time and encourages an impossible plan.
At the same time, successful calls to different place providers often describe
the same real venue with different names, identifiers and fields. Without entity
resolution, duplicates occupy recommendation slots and provenance becomes
unclear.

This project joins those two practical problems at the retrieval boundary.
Students will learn API health modelling, cached probes, safe tool scoping,
failure recovery, schema normalization, record linkage, cluster evaluation,
provenance and reproducible online/offline experimentation. It is attractive to
students who want to understand both agent infrastructure and the data-quality
work that makes a recommender trustworthy.

MetaRec already has a tool registry, a restaurant planner and a generic-domain
retrieval graph. The project adds a versioned availability snapshot and a
stateless, measurable POI-resolution output rather than replacing the whole
recommendation pipeline.

Be careful about what "existing baseline" means here, because it is not the
same in every domain. `generic_graph.py` really does have within-run merge
heuristics — `_same_recommendation` feeding `_merge_recommendation_items` and
`_rank_items`. Read it closely, because it is stricter than it looks: a
normalised title match is required in *every* branch, an equal URL then confirms
a match, and only for `hotel`/`attraction` does it fall back to a 300 m
coordinate radius or an address match. But that graph serves hotel, attraction, movie, music, book and
product. **Restaurant does not go through it.** The restaurant path runs through
`restaurant_graph.py`, which contains no de-duplication at all, and the one tool
that looks like it should do the job, `gmap.source_matcher`, is a stub: its
adapter returns `{"matches": [], "status": "passthrough"}` and
`restaurant_graph._allowed_tools` explicitly removes it from the allowlist.

So for your assessed Google Maps × Yelp restaurant corpus the honest current
baseline is **no merge at all**. That is good news, because it gives you a clean
no-merge baseline (B0), but it means
you must not report your improvement against an imagined existing matcher, and
you should read `generic_graph._same_recommendation` as a *design reference from
a neighbouring domain*, not as the thing you are beating.

## Problem statement

Build an **availability-aware multi-provider retrieval layer** that takes one
immutable health snapshot per logical retrieval request, removes unavailable
tools before an LLM or deterministic gather loop can select them, executes the
remaining tools under a bounded request contract, and emits a typed observation
batch.

For the core entity-resolution study, normalize frozen Google Maps and Yelp
restaurant records, block candidate pairs, score matches, form conservative
conflict-aware clusters and emit batch-local canonical records with field-level
provenance. Evaluate live retrieval through an explicit capture command and a
network-free score command. Because no provider exposes the complete relevant
catalogue, the report must call its relevance denominator a **pooled judged
set**, never absolute catalogue recall.

## Learning outcomes

By the viva, both students should be able to:

- distinguish configuration readiness, an active probe and passive request
  evidence;
- explain snapshot freshness, hysteresis and recovery without probing on every
  user request;
- prove that tool scoping occurs before LLM planning and is still checked at
  dispatch time;
- define missing fields without fabricating values and preserve field
  provenance across a merge;
- separate blocking error, pair-classification error and clustering error;
- explain why pairwise F1 alone can hide a damaging over-merge;
- implement pooled Recall@K/NDCG and state exactly what their denominator means;
  and
- reproduce a live experiment later from permitted snapshots without putting
  network calls in unit-test CI.

## Core scope and boundaries

Availability and scoping cover both shared retrieval routes:

1. **Restaurant planner path.** `agent/agent_plan.py` currently states the same
   three tools — Google Maps, Yelp and XHS — twice: once as prose in
   `SYSTEM_PROMPT`'s `[可用工具]` block, and once as the `TOOLS` constant passed
   to the SDK as a real `tools=` argument. Both must be generated from the scoped
   catalog **before** the call, and from the *same* catalog. Filtering a plan
   only after the LLM has selected a dead tool is insufficient, though the
   existing post-plan allowlist (`restaurant_graph._allowed_tools`) stays as
   defense in depth.
2. **Generic active-resolve path.** This path does **not** use SDK function
   calling, so do not go looking for a `tools=` argument to filter. The tool list
   reaches the model as JSON inside the prompt built by
   `llm_service.propose_gather_action`, from a `_GATHER_TUNABLE_PARAMS` table,
   and the reply is validated with a plain `action.get("tool") not in tools`
   membership check. Apply the same `HealthSnapshotV1` overlay to
   `ToolRegistry.resolve(...)` before the seed pass or the gather reasoner sees
   any name, and write your invariant test against the rendered prompt as well as
   the registry. Tests enumerate the registry so future tools cannot silently
   bypass health scoping.

The availability mechanism is domain-extensible and inventories every physical
provider represented by registered tools. The assessed live retrieval and
entity-resolution corpus remains deliberately narrower: Google Maps and Yelp
restaurant venue records. XHS records are social notes, not authoritative POIs;
XHS availability is scoped, but a note is not turned into a canonical venue.

This project owns only **single-request, in-memory/batch-local** matching. It
does not create a database, does not assign a durable cross-request canonical
POI ID, and does not expose an MCP server. The downstream local-POI MCP project (WP6) owns persistence, migrations, cross-recall upsert/identity and search. Its only
ingestion contract from this project is `POIObservationBatchV1`.

WP5 receives the already scoped tool catalog and may only preserve or shrink it;
see the [LLM service management contract](../%5Btaken%5D%20WP5-llm-service-management/README.md).
When a WP8 trace context is active, WP7 emits only its frozen sanitized
`tool_scope`/`tool_health` metadata through WP8's `TraceEventSinkV1`; WP8 maps it
to existing node/tool lifecycle events and cannot change the policy.

## Availability model

Add a stable `provider_id` to the tool policy registry. Multiple tools that
share an upstream account, quota or outage share one provider ID. Health is an
overlay on the immutable tool specification; a request must not mutate a global
`ToolSpec.status` and thereby race with another request. `ToolSpec` is a
`@dataclass(frozen=True)` and `DEFAULT_TOOL_REGISTRY` is built exactly once at
import time, so today's status is frozen at process start — the overlay is how
you get a value that can change while the server runs.

Two things about the current registry will shape your `provider_id` map, and you
should settle both in the Interim Report:

- **Google Maps and Yelp are one upstream account.** Both adapters call SerpAPI
  with the same `SERPAPI_KEY` (`agent/agent_mcp/agent_google_map.py` and
  `agent/agent_mcp/agent_yelp.py`, differing only in `engine=`). By this
  project's own rule — same account, same quota, same outage — they share one
  provider. Model the SerpAPI *account* as the provider and the *engine* as a
  service beneath it, so a key/quota failure correctly takes both down while a
  single-engine schema failure does not. Xiaohongshu is genuinely independent
  (TikHub, `TIKHUB_API_KEY`), so it is your one real cross-vendor contrast.
  Say this plainly in your outage evaluation: "surviving-provider results" is
  only meaningful for failure modes that are *not* account-level, and you should
  report account-level and engine-level outages as separate rows rather than
  averaging them into one recovery number.
- **The three restaurant tools never declare credential state.**
  `gmap.search`, `xhs.search` and `yelp.search` are registered without
  `status=_credential_status(...)`, so `ToolSpec.matches(active_only=True)` keeps
  returning them even with no API key configured. The other 15 tools do declare
  it (for example `tmdb.*` with `TMDB_API_ACCESS_TOKEN`). Closing that gap is a
  real, measurable first win for this project, and it is also why "configuration
  evidence" is listed below as its own evidence class rather than assumed.

Health combines:

- **configuration evidence:** credential present/absent and required endpoint
  configuration;
- **cached active probes:** a provider-specific cheap readiness call only when
  one exists and its terms/budget permit it; and
- **passive evidence:** typed success, timeout, 429, 5xx, schema failure and
  recovery observations from real dispatches.

States are `healthy`, `degraded`, `down`, `recovering`, `misconfigured` and
`unknown`. `down` and `misconfigured` tools are never advertised. `degraded`
may be advertised under an explicit request policy and is marked. `recovering`
receives only bounded half-open probes and is not advertised until the frozen
success rule is met. A stale snapshot becomes `unknown`; whether `unknown` is
excluded or allowed is an explicit frozen policy and is reported, never silently
treated as healthy.

Probe results have TTLs, consecutive-success/failure thresholds and jittered
refresh to avoid a thundering herd. Normal request construction reads the cache
and performs no network probe. Manual/scheduled refresh and live capture have
separate call and cost budgets. A dispatch rechecks the snapshot/policy so a
tool that becomes unavailable after planning returns a typed failure instead of
an unbounded call.

## Input contract — `RetrievalRequestV1`

Unknown top-level fields are rejected. Domain-specific preferences are checked
against the referenced preference schema before any provider call.

| Field | Required | Type and semantics |
|---|:---:|---|
| `schema_version` | yes | Constant `retrieval-request.v1` |
| `request_id` | yes | Unique logical retrieval ID |
| `execution_context` | yes | `standalone` or `itinerary`; policy is shared but protected itinerary code is not edited |
| `mode` | yes | `live` or `fixture`; fixture mode cannot access the network |
| `domain` | yes | Executable domain; entity-resolution acceptance data uses `restaurant` |
| `query` | yes | Non-empty user retrieval query after existing routing |
| `locale` | yes | BCP-47-style language/locale string used for normalization and provider parameters |
| `location` | no | `{text?, latitude?, longitude?, radius_meters?}`; coordinates must appear as a pair and radius is bounded |
| `preference_schema_id` | yes | Version of the existing domain preference contract |
| `preferences` | yes | Object valid under `preference_schema_id`; no unknown provider parameter is passed through |
| `required_tags` | yes | Normalized tool tags already selected by routing |
| `top_k` | yes | Positive requested result cut-off, capped by the evaluation configuration |
| `provider_allowlist` | no | Stable provider IDs; absence means every provider allowed by domain/tags and policy |
| `health_policy` | yes | `{snapshot_id?, max_age_seconds, allow_degraded, allow_unknown}`; a supplied snapshot ID must resolve exactly |
| `budget` | yes | `{deadline_ms, max_physical_calls, max_response_bytes?}`; all values are positive and apply to the whole retrieval |
| `privacy` | yes | `{data_class, allow_snapshot_capture}`; raw provider data is retained only when approved |
| `trace_context` | no | Correlation identifiers only |

An invalid request produces no health probe and no provider call. `empty` is a
valid provider outcome; it is not represented as a transport failure.

## Output contract A — `HealthSnapshotV1`

| Field | Type and semantics |
|---|---|
| `schema_version` | Constant `health-snapshot.v1` |
| `snapshot_id` | Immutable ID/hash of this snapshot |
| `registry_version` | Tool/provider policy version from which it was built |
| `observed_at_utc`, `valid_until_utc` | Snapshot time window; durations use monotonic clocks internally |
| `policy_version` | Version controlling TTL, thresholds, hysteresis and unknown/degraded behavior |
| `providers` | Ordered `ProviderHealthV1[]` for every physical provider in scope |

Each `ProviderHealthV1` contains `provider_id`, `account_id`, all affected
`tool_names`, `state`, `evidence_source` (`configuration`, `active_probe`,
`passive`, or `combined`), `checked_at_utc`, `expires_at_utc`, optional probe
latency, consecutive success/failure counts, optional `retry_after_utc`, one
safe `reason_code`, and `details_redacted=true`. It never contains a credential,
raw response body or user query.

`provider_id` and `account_id` are deliberately two fields, and the SerpAPI case
above is why. `provider_id` names the **data source** as a downstream consumer
sees it (`serpapi-google-maps`, `serpapi-yelp`, `tikhub-xiaohongshu`) — that is
the value that flows into `POIObservationBatchV1`, because the store needs to
know which engine produced a record. `account_id` names the **credential and
quota boundary** (one `serpapi` account covering both engines, one `tikhub`
account). Configuration evidence and auth/quota failures attach to `account_id`
and fan out to every `provider_id` beneath it; schema and per-engine errors
attach to `provider_id` alone. Get this split right early — if you collapse them
into one field you will either hide a shared outage or invent a fake independent
recovery.

## Output contract B — `ScopedToolCatalogV1`

| Field | Type and semantics |
|---|---|
| `schema_version` | Constant `scoped-tool-catalog.v1` |
| `catalog_id` | Immutable hash/ID of the scoped result |
| `request_id` | `RetrievalRequestV1.request_id` |
| `registry_version`, `health_snapshot_id`, `policy_version` | Exact inputs used to make the decision |
| `domain`, `required_tags` | Scope criteria |
| `created_at_utc`, `valid_until_utc` | Catalog lifetime, never later than its health snapshot |
| `tools` | Ordered list of `{name, provider_id, description, input_schema, health_state}` eligible for selection |
| `excluded` | Ordered list of `{name, provider_id, health_state, reason_code}` |

`tools` must be a subset of registry resolution by domain/tags and the request
allowlist. No `down` or `misconfigured` tool may appear. The same catalog drives
the restaurant/generic planning maximum and the base dispatch allowlist. WP5
receives the complete catalog, not only its ID, and may create a provider-specific
`LLMToolProjectionV1` containing a strict subset with reversible tool-name
translations. That exact projection drives the outbound prompt/SDK definitions
and a second dispatch membership check; the parent catalog remains the health
authority. Thus neither WP5 nor a model can expand WP7's eligible set.

Core policy treats WP6's `provider_id=local-poi-mcp` facades (two in WP6's v1:
`local.hotel.search` and `local.attraction.search`; a restaurant facade is WP6
stretch) like any other dependency for health, but also applies an
execution-context gate. They may be eligible for `standalone` requests after a
successful MCP handshake/schema probe; all of them are excluded from an
`itinerary` catalog with reason `context_not_approved`, even while healthy.
Note the ordering between the projects: WP6 ships its own flag + probe +
standalone-only gate and is accepted without you, so this catalog rule is
defense in depth layered on top of WP6's gate — not something WP6 waits for.
This protects the existing itinerary path without teaching WP5 or the LLM to
infer the restriction.

## Output contract C — `POIObservationBatchV1`

This is the only handoff to the local-POI MCP project. It is strict and
versioned; missing provider fields remain null.

| Field | Type and semantics |
|---|---|
| `schema_version` | Constant `poi-observation-batch/1.0`, exactly shared with WP6 |
| `batch_id` | Unique ID for this one retrieval execution |
| `request_id` | Source logical request |
| `captured_at` | ISO-8601 UTC batch creation time |
| `query_context` | `{domain, language, location_text?, center?, radius_m?}`; `center` is nullable `{latitude, longitude}` and coordinates occur as a pair |
| `observations` | Normalized provider records before matching |
| `within_batch_links` | Pairwise links between observations from this batch only |
| `provider_errors` | Typed per-provider diagnostics; an error never disappears because another provider succeeded |
| `extensions` | Namespaced additive data; WP7 places policy/source-run and batch-local clustering detail here |

The shared minimal wire example is:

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
  "observations": [{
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
  }],
  "within_batch_links": [],
  "provider_errors": [],
  "extensions": {}
}
```

The normative top-level wire shape is exactly the WP6 ingestion shape; additional
top-level fields are forbidden. `extensions.retrieval_policy` contains `status`
(`success`, `partial`, `empty`, or `failed`), `execution_context`, `registry_version`,
`health_snapshot_id`, `scoped_catalog_id`, warnings and `source_runs`. Each
source run contains `run_id`, `tool_name`, `provider_id`, `started_at`,
`latency_ms`, `outcome` (`success`, `empty`, `timeout`, `rate_limited`,
`provider_error`, `schema_error`, or `skipped`), item count, attempt count,
optional safe error code and a response hash/snapshot reference.

Each observation contains:

- `observation_id`, unique within the batch; `provider_id`, `tool_name`, nullable
  `provider_record_id`, and `observed_at`;
- `rank`, a one-based rank within that source run, and non-empty original
  `name`;
- nullable string `address` and nullable `coordinates`
  (`{latitude, longitude}`);
- `categories` as a string list, nullable string `phone`/`url`, nullable numeric
  `rating` normalized to 0–5, nullable non-negative integer `reviews_count`, and
  nullable integer `price_level` 0–4; absent/unknown values never become zero;
- `field_presence`, explicitly recording which provider fields were present,
  and `raw_payload_hash` for the retained or non-retained source payload;
- `retention_class` and nullable `expires_at`, enforcing the provider/data-sheet
  retention decision; and
- `extensions`, where WP7 may place `poi_type`, normalized name/aliases, detailed
  address parts, hours, safe description/snippet, source-run ID,
  normalized-field provenance and `untrusted_text_fields`.

If a provider's rating is not already 0–5, `extensions.rating_normalization`
must record original value/scale and `normalization_policy_version`; without a
justified mapping the shared `rating` is null. Likewise, a mapped 0–4
`price_level` records the original provider value and policy version in
extensions. WP6 imports these exact semantics and never compares an unknown
normalization.

Each `within_batch_links` entry contains `left_observation_id`,
`right_observation_id`, decision (`match`, `no_match`, or `review`), confidence,
contributing feature scores and explicit conflicts. Each `provider_errors`
entry contains `provider_id`, `tool_name`, code, retryability, `occurred_at` and
safe detail.

WP7's optional cluster views live under
`extensions.entity_resolution = {match_groups, canonical_records}`. A match
group has a batch-local group ID and member observation IDs. A canonical record
has a batch-local entity ID, member IDs and value-plus-source fields; conflicts
are preserved rather than silently averaged. Neither identifier is a durable
POI identity, and no observation contains a persistent `poi_id`. The MCP project
assigns its own persistent ID and may revise identity as later batches arrive.

The WP6 handoff is external-source capture only. Results returned by
`provider_id=local-poi-mcp` or a `local.*` tool are reads from the same database
and never become observations in this batch. If one recommendation request uses
both external and local tools, WP7 emits a separate batch containing only the
external source runs; the local access may appear in bounded WP8 trace metadata
but is not re-ingested. WP6 also rejects a malformed self-ingest batch with
`SELF_INGEST_FORBIDDEN`.

## Error semantics

| Class | Codes and meaning |
|---|---|
| `request` | `invalid_request`, `unsupported_domain`, `invalid_preference_schema` — no provider call |
| `health` | `snapshot_not_found`, `snapshot_stale`, `provider_misconfigured`, `provider_down`, `provider_recovering`, `no_eligible_tools` |
| `scope` | `tool_not_in_registry`, `tool_not_allowed`, `tool_became_unavailable` |
| `transport` | `timeout`, `connect_error`, `rate_limited`, `provider_5xx`, `deadline_exhausted` |
| `contract` | `provider_schema_error`, `normalization_error`, `snapshot_not_permitted` |
| `entity` | `blocking_miss`, `match_conflict`, `cluster_conflict`, `missing_identity_fields` |

The status stored in `extensions.retrieval_policy.status` is interpreted as follows.
`success` means every attempted source completed and at least one observation
was emitted. `partial` means at least one usable observation and at least one
source error. `empty` means all attempted sources completed validly with zero
observations. `failed` means no usable observation was produced because of
request, health, scope or execution failure. This distinction is mandatory in
reports and at the MCP handoff.

## Entity-resolution method

1. Freeze versioned Google Maps and Yelp snapshots for approximately ten
   Singapore neighbourhoods. Retain source IDs, collection time, missingness and
   snapshot hashes. If a provider ID is absent or ambiguous, assign only a
   batch/snapshot-local record ID; never choose an arbitrary list element.
2. Define gold entities independently of the proposed blocker. Label at least
   500 Google–Yelp pairs from complete within-neighbourhood products or a
   documented independent high-recall superset. Split by gold entity and hold
   out at least two neighbourhoods.
3. Normalize Unicode names, transliteration-aware tokens, phone, neighbourhood,
   address and coordinates only when genuinely present. Yelp coordinates or
   addresses are never synthesized.
4. Measure multi-pass blocker recall against every held-out gold cross-provider
   link, then score pairs with explicit missingness features. Tune thresholds on
   development data only.
5. Form conservative conflict-aware clusters and emit inspectable provenance.
   Compare no merge (the genuine restaurant baseline, see above), a port of
   `generic_graph._same_recommendation` applied to restaurant records as a
   documented reference heuristic, and the proposed method.

XHS note-to-venue linking and a learned Ditto pair scorer remain independent
stretch tasks.

## Live capture and offline evaluation interface

Students must provide exactly one documented live capture command and one
network-free scoring command, for example:

```text
python -m metarec_poi_eval capture --queries data/query-set-v1.json \
  --out artifacts/capture-v1 --budget config/live-budget-v1.json

python -m metarec_poi_eval score --snapshot artifacts/capture-v1 \
  --qrels data/pooled-qrels-v1.json \
  --availability-labels data/availability-labels-v1.json \
  --out reports/report-v1.json
```

The first command is opt-in, credential-gated, rate/cost capped and records
provider terms/configuration dates. The second never accesses the network. Its
library interface is:

```text
evaluate_retrieval(snapshot, qrels, availability_labels=None) -> RetrievalReportV1
```

`snapshot` contains the frozen requests, health snapshots, scoped catalogs,
source runs and observation batches. `qrels` assigns blinded 0/1/2 relevance
grades to the pooled query–entity candidates from all compared systems, plus
gold entity links for deduplication.

`AvailabilityLabelsV1` is a separate oracle input, not inferred from the same
scoping decision. Each row contains the exact `catalog_id`, `tool_name`,
`expected_usable` (`true`, `false`, or `unknown`), `oracle_source`
(`fault_fixture` or `independent_probe`), `observed_at`, `expires_at` and a safe
reason code. Replay tests use a deterministic fault injector as truth. An
opt-in live evaluation may execute a separately budgeted, time-adjacent
independent probe even for a hidden tool; production does not. Missing/stale
labels are `unknown` and excluded from TP/FP/FN/TN, with labeled coverage
reported. Without this argument, the evaluator omits the confusion matrix and
reports only observable visible-tool/invalid-call metrics.

`RetrievalReportV1` contains per-query records, aggregates, bootstrap confidence
intervals, configuration/data hashes and four clearly separated sections:

1. **Operational retrieval:** request/provider success, valid-empty, valid-item
   rate, unique candidates at K, missing fields, physical calls, response bytes,
   p50/p95 latency and typed errors.
2. **Pooled judged retrieval:** pooled Recall@K and NDCG@K overall and by
   provider/query slice. This is recall against the judged pool, **not absolute
   recall of Google Maps, Yelp or the real world**.
3. **Scoping:** on independently labelled decisions, a confusion matrix where usable-visible is TP,
   unusable-visible is FP, usable-hidden is FN and unusable-hidden is TN;
   additionally report oracle/labeled coverage and invalid planned/dispatch calls avoided.
4. **Outage/recovery:** deadline completion, surviving-provider results,
   state-transition time, probes/calls used and false recovery. Report
   **account-level** and **engine-level** outages as separate rows. An expired
   `SERPAPI_KEY` removes Google Maps and Yelp together and leaves only
   Xiaohongshu, so a single averaged "surviving-provider" number would quietly
   overstate how much redundancy the system has. Say how many independent
   credential boundaries actually exist (today: two).

Entity metrics are blocker recall, pairwise precision/recall/F1, B³
precision/recall/F1, over/under-merge rate and top-10 duplicate rate. Confidence
intervals resample whole queries or gold entities/neighbourhoods as appropriate;
pairs from one entity are not independent samples.

## Deliverables

1. **D0 — Interim Report (required).** Include a system map of both retrieval
   routes, reproduced registry/planner/dedup baselines, provider inventory,
   proposed input/output contracts, privacy/terms and outage risks, and the
   frozen capture/score evaluation plan. System understanding is explicitly
   part of the workload. A preliminary probe, normalizer or UI is optional.
2. **D1 — Provider/health registry.** Map every registered tool to a physical
   provider, configuration readiness, probe policy, shared quota and state
   machine. Implement cached snapshots with fake clock and deterministic tests.
3. **D2 — Pre-planning tool scoping.** Integrate one `ScopedToolCatalogV1` into
   the full restaurant `TOOLS` path and the generic active-resolve path, with a
   final dispatch guard and WP5 handoff.
4. **D3 — Availability and recovery harness.** Inject credential loss, timeout,
   429, 5xx, malformed responses, stale snapshots, flapping and recovery
   without network or real sleeps.
5. **D4 — Contracts and observation adapter.** Implement all four versioned
   schemas and additive registry fields. WP7 and WP6 must import the same
   `POIObservationBatchV1` JSON Schema artifact: its canonical hash and
   `poi-observation-batch/1.0` version match, and the same checked-in JSON fixture
   must validate at the WP7 producer boundary and WP6 consumer boundary.
6. **D5 — Restaurant resolution package.** Deliver normalization, blocking,
   pair scoring, conflict-aware clustering and provenance for frozen Google
   Maps/Yelp batches.
7. **D6 — Capture/score evaluator.** Deliver the two commands, pooled qrels,
   baselines, confidence intervals and an undergraduate-readable HTML/JSON
   report with the four sections above.
8. **D7 — Operational controls.** TTL/config controls, manual refresh,
   credential/call-budget gates, stale-state visibility, rollback and a live
   demo of provider outage and recovery.

## Measurable outcomes

| | Target |
|---|---|
| **Accept** | Contract tests enumerate every registry tool and every restaurant planner `TOOLS` entry; each receives a provider ID, health policy and explicit scoped/excluded outcome |
| **Accept** | `down` and `misconfigured` tools are absent before both LLM planning and generic gathering in 100% of deterministic cases; no seeded outage produces an avoidable invalid tool dispatch |
| **Accept** | Normal request bursts perform at most one active probe per provider per TTL; stale snapshots are marked, and a recovered provider is exposed only after the frozen half-open success rule |
| **Accept** | Every outage fixture terminates within its request deadline and returns `partial`, `empty`, or `failed` with the correct typed reason; surviving-provider results are retained when valid |
| **Accept** | With local MCP healthy and its feature enabled, standalone catalogs may expose its facades (two in WP6 v1), while every itinerary catalog excludes them all with `context_not_approved`; LLM and dispatch spies observe the same catalog/projection |
| **Accept** | Blocker recall ≥0.95 on all held-out gold Google–Yelp links |
| **Accept** | Pairwise F1 and precision ≥0.85, and B³ F1 and precision ≥0.85, on the entity-disjoint locked test |
| **Accept** | Top-10 duplicate rate falls by at least 40% versus the strongest applicable baseline while the B³ floors hold; over-merge rate is reported |
| **Accept** | The capture/offline report includes operational, pooled Recall@10/NDCG@10 and outage metrics. It includes scoping confusion only for independent `AvailabilityLabelsV1`, reports labelled coverage, and otherwise marks it unavailable. The proposed union/resolution result remains within the pilot-frozen pooled-NDCG non-inferiority margin of the better single provider |
| **Accept** | Scope construction p95 ≤10 ms for a 100-tool replicated registry, and matching-plus-clustering p95 ≤100 ms for 100 pre-normalized candidate pairs on the declared machine |
| **Accept** | WP7 and WP6 use the same canonical `POIObservationBatchV1` JSON Schema/hash; one shared JSON fixture passes both producer and consumer contract tests, malformed variants fail both, and no persistent/cross-request `poi_id` is emitted |
| **Accept** | A mixed external/local retrieval fixture emits an external-only WP6 batch; no `provider_id=local-poi-mcp` or `local.*` observation crosses the handoff, and a defensive replay leaves WP6 state unchanged |
| **Accept** | `pytest -m backend_unit` is deterministic and network-free; live capture is never a PR requirement |
| **Stretch** | XHS note-to-venue linking with a required `no_link` outcome and separate recall@k/link-precision report |
| **Stretch** | Ditto replaces only the pair scorer and improves held-out F1 within a frozen latency/memory budget |

Numerical live-provider success and latency floors are frozen after the capped
pilot because current API conditions are not controlled by students. The
schema, scoping, budget and offline entity-resolution targets are fixed before
the locked test.

## Workload plan (2 people)

| Phase | Weeks | Member A — availability/scoping | Member B — data/resolution/evaluation |
|---|---|---|---|
| System understanding | S1 w1–4 | Trace restaurant `TOOLS`, generic resolve and dispatch; map providers and current status behavior | Reproduce current normalization/dedup; audit Google/Yelp fields and snapshot constraints |
| Interim Report | S1 w5–6 | Joint architecture, baseline, contracts, health risks and scoping tests; preliminary code optional | Joint corpus/evaluation plan, qrel units and provider-data plan; preliminary code optional |
| Health core | S1 w7–10 | Provider IDs, state machine, cached probes/passive observations and fake clock | Snapshot loader, normalized observation schema and initial gold guide |
| Integration | S1 w11–13 | Restaurant pre-planning + generic active-resolve integration; outage/recovery demo | Initial neighbourhood labels, blocker and baseline adapters |
| Resolution | S2 w1–5 | Dispatch race guard, policy hardening and WP5/WP8 event seams | 500+ pairs, pair scorer, clustering, provenance and B³ evaluator |
| Evaluate | S2 w6–10 | Live capped capture, availability oracle/scoping, probe/latency and outage study | Pooled qrels, Recall/NDCG, duplicate study, CIs and MCP contract tests |
| Handover | S2 w11–13 | Operations/rollback guide and demo | Reproducibility package, data sheet, report and error taxonomy |

Both members review tool ownership, health-policy thresholds, match definitions
and the final report. S1 weeks 1–6 explicitly budget system understanding and
baseline reproduction, so preparing the Interim Report is already inside
your planned hours.

## Challenges and safeguards

- **A static credential check is not liveness.** Combine configuration, active
  and passive evidence and preserve their source in the snapshot.
- **Probing can cause the outage it measures.** Cache probes, cap them and use
  provider-specific cheap operations only when terms permit.
- **Tool prompts can disagree with SDK tools.** Generate both from one catalog
  and retain a post-plan/dispatch allowlist.
- **Health can change after planning.** Dispatch rechecks policy and returns a
  typed `tool_became_unavailable` outcome within the original deadline.
- **Missing asymmetric fields invite fabrication.** Null and presence flags are
  first-class; Yelp coordinates are never invented.
- **Transitive matching can over-merge.** Conservative clustering and B³ expose
  errors that pairwise or purity metrics hide.
- **Pooled recall has a limited denominator.** The UI/report must label it
  “pooled Recall@K” everywhere.
- **Persistence ownership must stay clear.** Batch IDs are not durable entity
  IDs; only the MCP project owns cross-request state and migrations.

## Coding agents vs independent thinking

Coding agents can scaffold state machines, schemas, normalization functions,
blocking, metric implementations and report pages. They cannot decide whether
a probe is legal or representative, define venue identity after seeing model
outputs, fabricate qrels, or justify an outage/merge policy. The viva focuses
on those choices and concrete failure cases.

## Boundary

Permitted changes are an additive provider/health registry, cached health
service, pre-planning scoped-tool projection, dispatch guard, stateless POI
resolution package and offline evaluator. The project must not persist POIs,
assign cross-request canonical IDs, implement MCP, alter ranking objectives or
edit protected itinerary planner/solver code. Shared request/tool seams may
apply the same policy during itinerary execution and must pass contract-
equivalence tests. See the [collection-wide rules](../README.md).

## Reading list

| Paper / reference | Where | Read it for |
|---|---|---|
| Konda et al., **Magellan: Toward Building Entity Matching Management Systems**, VLDB 2016 | `papers/magellan.pdf` · [VLDB](https://www.vldb.org/pvldb/vol9/p1197-pkonda.pdf) | End-to-end sampling, labeling, blocking and matching workflow |
| Bagga & Baldwin, **Entity-Based Cross-Document Coreferencing Using the Vector Space Model**, 1998 | `papers/bcubed.pdf` · [ACL Anthology](https://aclanthology.org/P98-1012/) | B³ entity-cluster evaluation |
| Amigó et al., **A Comparison of Extrinsic Clustering Evaluation Metrics Based on Formal Constraints**, 2009 | [DOI](https://doi.org/10.1007/s10791-008-9066-8) | Why purity/pairwise scores alone are insufficient |
| Li et al., **Deep Entity Matching with Pre-Trained Language Models (Ditto)**, VLDB 2020 | `papers/ditto.pdf` · [arXiv:2004.00584](https://arxiv.org/abs/2004.00584) | Stretch learned pair matcher, not the availability method |
| Microsoft Azure Architecture Center, **Health Endpoint Monitoring pattern** | [official pattern](https://learn.microsoft.com/en-us/azure/architecture/patterns/health-endpoint-monitoring) | Probe design, external dependencies and monitoring boundaries |
| Microsoft Azure Architecture Center, **Circuit Breaker pattern** | [official pattern](https://learn.microsoft.com/en-us/azure/architecture/patterns/circuit-breaker) | Open/recovery/half-open reasoning and avoiding repeated doomed calls |
| SerpAPI, **Google Maps Local Results API** and **Yelp Search API** | [Maps](https://serpapi.com/maps-local-results) · [Yelp](https://serpapi.com/yelp-search-api) | Actual provider contracts used by the core capture; verify terms again before collection |

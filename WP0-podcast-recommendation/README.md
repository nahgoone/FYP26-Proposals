# WP0 · Podcast Recommendation as a New MetaRec Domain

[简体中文](README-zh.md) | **English**

> Unfamiliar term? Terms shared across the proposals are defined in the [shared glossary](../README.md#glossary).

| | |
|---|---|
| **Team size** | 1 |
| **Difficulty** | medium (●●●○○) |
| **Student strengths developed** | recommender-system design, API integration, entity identity, reproducible evaluation, full-stack delivery |
| **Core outcome** | a feature-flagged podcast domain that reaches the existing generic result/API/UI path |
| **Headline metrics** | NDCG@10, constraint satisfaction, duplicate rate, provider coverage, p95 latency and regression safety |

## Background and why choose this project

Podcast discovery is a compact version of many real recommendation problems:
catalogues overlap imperfectly, show titles and feeds change, popularity signals
are provider-specific, and a useful result must satisfy language, topic and
content-safety preferences. A system that merely calls one search endpoint does
not solve these problems.

This is a good project for a student who wants ownership of a visible feature
from data source to user interface. The student will practise candidate
generation, entity matching, explainable ranking, failure handling and fair
offline evaluation, while learning how to extend a typed agent system without
breaking its existing domains. The finished feature is easy to demonstrate and
the evaluation still supports a strong report if a sophisticated ranker does
not outperform a well-tuned simple baseline.

MetaRec currently supports seven executable domains. Podcast is an additional,
non-POI domain and must use the generic recommendation path; it must never enter
restaurant/hotel/attraction itinerary planning.

## Problem statement

Add show-level podcast recommendation as an eighth MetaRec domain, using two
approved catalogue/search provider contracts and frozen snapshots (Podcast
Index and Apple Search in the initial design). Normalize their results into one provenance-preserving
candidate model, conservatively remove duplicates, apply user/query constraints,
rank the remaining shows, and return the existing MetaRec recommendation item
contract.

The core project covers podcast shows or feeds, not individual episodes,
transcripts, audio download, playback, subscription import, or a new chat UI.
A provider may be replaced only in week 1 with supervisor approval if its terms
or access have changed. Core requires one end-to-end live adapter plus two
provider fixture/replay adapters for fusion research. Enabling the second live
provider is required only when credentials and current terms are supplied at
project start; otherwise it is stretch. Frozen fixtures remain mandatory, so
provider access cannot block assessment.

## Research questions

1. Does two-provider candidate fusion improve judged top-10 relevance and
   coverage over either provider alone without an unacceptable duplicate rate?
2. Which identity hierarchy safely links the same show across providers while
   avoiding merges of similarly named shows?
3. Can a small, explainable constraint-aware ranker beat popularity/provider
   order while remaining reproducible and robust to a provider outage?

## Scope and system boundary

- Extend routing/domain locks, preference specification, profile slice, tool
  registry, generic candidate normalization/ranking, strict API types and the
  existing generic UI card only where necessary.
- Implement two bounded, typed provider adapters against licensed/minimized
  fixtures and enable at least one for the live feature. Credentials stay in
  environment variables; timeouts, rate limits, `Retry-After` and typed partial
  failures are handled without exposing secrets. A fixture-only second adapter
  is never falsely advertised as live.
- Reuse the generic graph. Do not create a podcast-specific orchestration graph,
  alter itinerary modules, or redesign the global router.
- Provider descriptions, URLs and artwork are untrusted data. They are escaped
  for display and never placed in a system/developer prompt.
- The new domain is behind a feature flag. Flag-off behaviour for all existing
  domains is unchanged at the versioned public response boundary.

## Complete input and output contracts

All examples are normative v1 shapes. JSON Schemas set
`additionalProperties: false` at every level. The explicitly named
`extensions` objects are versioned discriminated schemas, not free-form maps.
Times are UTC and unknown values are `null`, never invented defaults.

### 1. Public/domain input: `PodcastRecommendationRequestV1`

```json
{
  "schema_version": "podcast-request/1.0",
  "request_id": "opaque-id",
  "query": "Singapore technology podcasts for beginners",
  "preferences": {
    "topics": ["technology"],
    "creator": null,
    "languages": ["en"],
    "explicit_content": "exclude",
    "region": "SG"
  },
  "use_online_agent": true,
  "top_k": 10,
  "seed": 42,
  "context": {
    "conversation_id": "optional",
    "task_id": "optional"
  }
}
```

`query` is a non-empty bounded string; `top_k` is 1-20.
`explicit_content` is `allow`, `exclude` or `strict_unknown_excluded`.
`languages` contains BCP-47 language tags and `region` is an ISO country code.
The authenticated user ID is injected by the server and is never accepted from
this payload. Current-request fields override stored profile preferences.

The existing MetaRec `/api/process` input remains the external entry point.
This object is the typed domain request produced after routing and preference
fusion, making the project testable without a running chat model.

### 2. Provider adapter input/output

The planner never constructs this object directly. Each immutable registered
`ToolSpec` fixes one `provider_id` (initially `podcastindex.podcast.search` →
`podcastindex` and `apple.podcast.search` → `apple`). Its planner-visible input
schema contains only `query`, `max_results`, `region`, `languages` and
`explicit_content`: it contains neither `provider_id` nor credentials,
endpoint, timeout, health fields or internal `limit`. After the selected tool
passes catalog membership and dispatch checks, the server/tool adapter builds
`PodcastProviderSearchV1`, maps `max_results -> limit`, and injects the selected
`ToolSpec.provider_id` plus the remaining request deadline.
A planner/model argument containing `provider_id` is an unknown field and is
rejected; it can never redirect one tool to another provider.

This mapping has an explicit generic-graph bridge. Add `top_k` to
`GenericRuntimeState` and `run_generic_domain_graph` as a bounded optional
argument whose default is 10, so every existing caller is unchanged. Before the
generic `.search` fallback, a dedicated branch for the two dotted podcast tool
names emits `{query, max_results: top_k, region, languages,
explicit_content}` from the validated current query and fused podcast
preferences. The ToolSpec validates that object; only its server adapter then
creates the internal request shown below. Current-request preferences retain
their existing precedence, values are clamped to the 1–20 v1 bounds, and no
planner field can select a provider or increase the remaining deadline.

Each provider adapter therefore consumes this same **internal**
`PodcastProviderSearchV1`:

```json
{
  "schema_version": "podcast-provider-search/1.0",
  "provider_id": "podcastindex",
  "query": "Singapore technology podcasts for beginners",
  "region": "SG",
  "languages": ["en"],
  "explicit_content": "exclude",
  "limit": 20,
  "deadline_ms": 5000
}
```

Each execution returns a typed envelope, including for failure:

```json
{
  "schema_version": "podcast-provider-result/1.0",
  "provider_id": "podcastindex",
  "status": "success",
  "retrieved_at": "2026-08-20T10:00:00Z",
  "items": [],
  "latency_ms": 240,
  "error": null,
  "rate_limit": {"retry_after_ms": null},
  "fixture_or_live": "fixture"
}
```

`status` is `success`, `partial`, `timeout`, `rate_limited`, `unavailable` or
`invalid_response`. A partial/failure response does not erase candidates already
obtained from the other provider. Every top-level field shown is required.
`error` is null on success or
`{code, message, retryable, http_status}` with a safe bounded message and
nullable integer status; `rate_limit.retry_after_ms` is nullable/non-negative.
`items` is always an array validated by the following pinned record schema.
The envelope `provider_id`, every record `provider_id`, and the immutable
`ToolSpec.provider_id` must be equal. A mismatch makes that execution
`invalid_response`; its items cannot enter normalization.

#### `PodcastProviderRecordV1`

Every field in this record is present. “Nullable” means the JSON value may be
`null`; it does not mean the key may be omitted.

```json
{
  "schema_version": "podcast-provider-record/1.0",
  "provider_id": "podcastindex",
  "native_id": "123",
  "podcastindex_id": "123",
  "apple_collection_id": null,
  "title": "Example Show",
  "creator": "Example Studio",
  "description": "Provider supplied text",
  "language": "en",
  "categories": ["technology"],
  "explicit": false,
  "image_url": "https://example.invalid/image.jpg",
  "destination_url": "https://example.invalid/show",
  "feed_url": "https://example.invalid/feed.xml",
  "podcast_guid": null,
  "episode_count": 120,
  "latest_release_at": "2026-08-18T00:00:00Z",
  "provider_popularity": null,
  "extensions": {
    "schema_version": "podcast-provider-extensions/1.0",
    "podcastindex": {
      "itunes_id": "456",
      "medium": "podcast",
      "locked": false,
      "dead": false,
      "last_http_status": 200,
      "original_feed_url": null
    },
    "apple": null
  }
}
```

| Field | Required | Nullable | Type and rule |
|---|:---:|:---:|---|
| `schema_version` | yes | no | constant `podcast-provider-record/1.0` |
| `provider_id` | yes | no | `podcastindex` or `apple`; must match ToolSpec and result envelope |
| `native_id` | yes | no | bounded canonical string form of the provider's native ID |
| `podcastindex_id` | yes | yes | non-null and exactly equal to `native_id` for Podcast Index; null for Apple |
| `apple_collection_id` | yes | yes | non-null and exactly equal to `native_id` for Apple; null for Podcast Index |
| `title` | yes | no | non-empty bounded display title |
| `creator`, `description` | yes | yes | bounded provider-supplied strings |
| `language` | yes | yes | one validated BCP-47-style tag |
| `categories` | yes | no | deduplicated bounded string array; empty when unavailable |
| `explicit` | yes | yes | boolean; null means unknown and is not equivalent to false |
| `image_url`, `destination_url`, `feed_url` | yes | yes | absolute allowed-scheme URLs after parsing and size checks |
| `podcast_guid` | yes | yes | bounded documented GUID; not inferred from another field |
| `episode_count` | yes | yes | non-negative integer |
| `latest_release_at` | yes | yes | RFC 3339 UTC timestamp |
| `provider_popularity` | yes | yes | `{value, scale_id, higher_is_better}` with finite numeric value and documented provider-local scale; never compared across providers without frozen calibration |
| `extensions` | yes | no | exactly one typed `PodcastProviderExtensionsV1` below |

Schema bounds are fixed, not implementation suggestions: IDs are 1–128
characters, title 1–500, creator up to 500, description up to 4,000, GUID up to
512, and every URL up to 2,048. Categories contain at most 32 values of 1–100
characters. Image/destination URLs require `https`; feed URLs allow `http` or
`https`, never userinfo. A non-null `provider_popularity` has exactly the three
shown keys, `scale_id` is a 1–64 character adapter-registry ID allowed by that
record schema, and all numeric values must be finite.

`PodcastProviderExtensionsV1` has required `schema_version`, `podcastindex` and
`apple` keys. For a Podcast Index record, `podcastindex` is non-null and
`apple=null`; for Apple the reverse holds. `PodcastIndexExtensionsV1` requires
all six keys and each value is nullable; non-null values validate as:
`itunes_id` canonical string, `medium="podcast"`, `locked`/`dead` booleans,
`last_http_status` integer 100–599, and `original_feed_url` validated URL.
`ApplePodcastExtensionsV1` requires all five keys: `artist_id` canonical string,
`primary_genre_name` bounded string, `track_count` non-negative integer and
`country` ISO code are nullable, while `genre_ids` is a required non-null
bounded string array (empty when unknown). All nullable extension keys are
still present, all extension schemas set `additionalProperties:false`, and a
provider field not on these allowlists is discarded rather than retained.

For v1, identifier extensions are 1–128 characters; `medium` is exactly
`podcast` or null; genre names are at most 200 characters; `genre_ids` contains
at most 32 values of 1–64 characters; and `country` is an ISO 3166-1 alpha-2
code. These limits and enum values can change only with a schema-version bump.

Credentials, request/response headers, cookies, request signatures, arbitrary
provider JSON and full raw HTTP request/response bodies are forbidden in the
record, its extensions, fixtures, logs and candidate pipeline.

#### WP7 health, probes and pre-LLM scoping

Podcast tools are ordinary entries in WP7's provider/tool policy registry; this
project consumes [WP7's health/scoping contracts](../WP7-entity-resolution/README.md)
and does not create a second health system.
Each ToolSpec declares its immutable `provider_id`, configuration requirements,
probe policy and domain/tags. WP7 combines configuration readiness, cached
budgeted active probes where provider terms permit them, and passive typed
dispatch observations into a `HealthSnapshotV1`. Normal request construction
only reads the cached snapshot—it never launches a fresh probe per user query.

Before the generic seed pass, gather reasoner or any LLM sees tool names, the
server resolves a WP7 `ScopedToolCatalogV1` for `domain=podcast`. The text shown
to the LLM and the SDK tool definitions are projected from the same catalog.
`down` and `misconfigured` tools are absent; `recovering` tools remain hidden
until WP7's half-open success rule passes; `degraded` and stale/`unknown` follow
the frozen explicit request policy. A fixture-only or credential-missing
adapter is also excluded and is never advertised as live. WP5 may preserve or
shrink this set but cannot add a tool back.

Dispatch performs a second catalog-membership and current-health check. A
provider that becomes unavailable after planning returns a typed `unavailable`
execution within the original deadline, and other provider candidates survive.
If no podcast tool is eligible, the LLM receives no podcast tool definition and
the system returns a typed `no_eligible_tools` degraded result without an
invalid provider call. Execution/debug metadata records `catalog_id`,
`health_snapshot_id`, tool name, fixed provider ID and safe outcome; probe
bodies, credentials and account/quota details are never included.

### 3. Internal normalized candidate: `PodcastCandidateV1`

```json
{
  "schema_version": "podcast-candidate/1.0",
  "candidate_id": "podcast:feed-sha256:...",
  "title": "Example Show",
  "creator": "Example Studio",
  "description": "Provider supplied text",
  "language": "en",
  "categories": ["technology"],
  "explicit": false,
  "image_url": "https://example.invalid/image.jpg",
  "destination_url": "https://example.invalid/show",
  "feed_url": "https://example.invalid/feed.xml",
  "episode_count": 120,
  "latest_release_at": "2026-08-18T00:00:00Z",
  "identity_keys": {
    "podcast_guid": null,
    "normalized_feed_url": "https://example.invalid/feed.xml",
    "podcastindex_id": "123",
    "apple_collection_id": "456"
  },
  "provider_refs": [
    {"provider_id": "podcastindex", "native_id": "123", "retrieved_at": "2026-08-20T10:00:00Z"}
  ],
  "field_sources": {"title": ["podcastindex"], "language": ["podcastindex"]},
  "extensions": {
    "schema_version": "podcast-candidate-extensions/1.0",
    "provider_records": [],
    "merge_warnings": []
  }
}
```

`candidate_id` is stable across provider/response order. Identity is resolved in
the frozen order: documented cross-provider ID, exact GUID, normalized feed URL,
then title+creator only as a candidate pair. A fuzzy pair is merged only after a
threshold is tuned on development labels and frozen; uncertainty produces two
items plus an internal warning. Conflicting source values and provenance remain
in the typed `extensions.provider_records`/`field_sources`; the public display
value follows a documented deterministic precedence rule.
`PodcastCandidateExtensionsV1` has exactly the three fields shown: its constant
`schema_version`, a bounded array of already validated
`PodcastProviderRecordV1` values, and a bounded `merge_warnings` array. Each
warning is `{code, provider_refs, fields}` from versioned enums/ID arrays. It has
no free-form provider map and sets `additionalProperties:false`.

### 4. Ranking input/output

After normalization and de-duplication, the generic graph calls
`PodcastRankerV1`:

```json
{
  "schema_version": "podcast-ranker-request/1.0",
  "request_id": "opaque-id",
  "query": "Singapore technology podcasts for beginners",
  "preferences": {
    "topics": ["technology"],
    "creator": null,
    "languages": ["en"],
    "explicit_content": "exclude",
    "region": "SG"
  },
  "candidates": [],
  "top_k": 10,
  "seed": 42
}
```

```json
{
  "schema_version": "podcast-ranker-result/1.0",
  "ranked": [
    {
      "candidate_id": "podcast:feed-sha256:...",
      "rank": 1,
      "score": 0.82,
      "score_components": {
        "query_match": 0.9,
        "topic_match": 1.0,
        "language_match": 1.0,
        "freshness": 0.5,
        "provider_evidence": 0.7
      },
      "reason_codes": ["topic_match", "language_match"]
    }
  ],
  "excluded": [
    {"candidate_id": "podcast:...", "reason_code": "explicit_or_unknown_in_strict_mode"}
  ],
  "ranker_name": "podcast_weighted_v1",
  "ranker_version": "1.0",
  "warnings": [],
  "latency_ms": 3
}
```

Hard request constraints run before scoring and must never be overridden by
popularity or profile history. The ranker can only reorder or exclude supplied
candidates; it cannot invent a show. A simple weighted, explainable ranker is
core. A learned hybrid model is stretch work only after a valid interaction
dataset and leakage-safe split exist.

### 5. System output and public projection

The internal domain result is:

```json
{
  "schema_version": "generic-domain-result/1.0",
  "domain": "podcast",
  "items": [
    {
      "id": "podcast:feed-sha256:...",
      "domain": "podcast",
      "title": "Example Show",
      "subtitle": "Example Studio",
      "description": "Provider supplied text",
      "image_url": "https://example.invalid/image.jpg",
      "url": "https://example.invalid/show",
      "rating": null,
      "reviews_count": null,
      "source": "podcastindex+apple",
      "tags": ["technology", "en"],
      "why": "Matches requested topic and language.",
      "gps_coordinates": null,
      "raw": {
        "schema_version": "podcast-internal-raw/1.0",
        "candidate_id": "podcast:feed-sha256:...",
        "candidate_extensions": {
          "schema_version": "podcast-candidate-extensions/1.0",
          "provider_records": [],
          "merge_warnings": []
        }
      }
    }
  ],
  "executions": [],
  "metadata": {"candidate_count": 30, "provider_count": 2, "ranker_version": "1.0"},
  "errors": []
}
```

The generic internal `raw` field is a **temporary restricted compatibility
container**, not permission to keep a provider payload. For podcast it must
validate as `PodcastInternalRawV1` with exactly the three fields shown:
`schema_version`, matching `candidate_id`, and typed
`PodcastCandidateExtensionsV1`. Thus it can contain only validated/minimised
`PodcastProviderRecordV1` projections and typed merge warnings. Unknown keys,
arbitrary nested JSON, full HTTP objects, headers, credentials and request or
response bodies are rejected and discarded at the adapter boundary—not copied
into `raw` under another name.

This container, provider executions, score details, feed URLs and internal
warnings are retained server-side only under the existing debug/retention
policy. The client-safe serializer removes the entire `raw` field before
validating `RecommendationResult` / `RecommendationItemAPI`; frontend types and
network responses therefore never receive it. A deterministic `why` is
generated as one bounded string from reason codes; no LLM invents a synopsis or
recommendation reason.

## Integration sequence

1. Freeze a source commit and add `podcast` to the executable-domain enum,
   bilingual routing aliases and domain-lock selector, but not itinerary enums.
   The bilingual aliases you need to extend are `DOMAIN_KEYWORDS` in
   `langgraph_metarec/nodes/domain.py`, which today holds exactly seven domains
   (`restaurant`, `hotel`, `attraction`, `music`, `movie`, `book`, `product`),
   each with an English and a Chinese keyword list. Note the matching rule
   before you add yours: English entries match as whole words/phrases, Chinese
   entries match as substrings — a careless keyword like `播` will fire on
   unrelated queries.
2. Add the podcast preference fields (`topics`, `creator`, `languages`,
   `explicit_content`, `region`) in `preference_specs.py` and verify
   request > profile precedence. `supported_domains()` and `build_domain_form()`
   there are what the UI's per-domain preference form is generated from, so a
   new domain that is routable but absent from this table produces a form-less
   confirmation step. Field types are limited to the existing `FIELD_TYPES`
   set (`select`, `multiselect`, `text`, `range`, `date`, `time`, `number`);
   do not introduce a new widget kind for v1.
3. Register each live-ready dotted ToolSpec with its immutable provider ID, WP7
   health/probe policy and strict planner-visible `{query,max_results,...}`
   schema. Add the dedicated generic parameter bridge and server-side
   `max_results -> limit` mapping. Register both fixture adapters separately; a
   provider without approved access remains disabled and absent from the live
   registry.
4. Resolve one WP7 `HealthSnapshotV1`/`ScopedToolCatalogV1` before constructing
   any generic-reasoner/LLM tool text or SDK definitions. Inject provider ID and
   deadline server-side only after catalog membership succeeds.
5. Normalize, link and rank candidates behind `METAREC_PODCAST_DOMAIN` after
   the existing generic candidate-gather stage.
6. Map into the current service and generic card; regenerate/check backend and
   frontend types rather than widening the public response with raw data.
7. Run feature-off regression fixtures for all seven original domains and
   route/itinerary invariants before enabling the new domain.

## Deliverables

1. Versioned JSON Schemas, data sheet, identity policy and extension checklist.
2. Two typed, fixture-conformant provider adapters with limits/error taxonomy,
   plus at least one credential-gated live ToolSpec with immutable provider ID,
   WP7 health/probe registration, scoped-catalog fixtures and a smoke-test command.
3. Candidate normalizer, conservative cross-provider resolver and merge audit
   fixture set.
4. Explainable constraint-aware ranker with baselines and deterministic reasons.
5. Full routing, preference, profile, service contract and generic UI integration
   behind a feature flag.
6. One-command offline evaluation, provider-outage demo, regression suite and
   reproducibility package.

## Interim Report (required, project midpoint / end of Semester 1)

The Interim Report is a graded project deliverable and its preparation is part
of the workload. It must contain:

- a student-authored trace from domain routing through preferences, WP7 cached
  health/probe evidence and `ScopedToolCatalogV1`, pre-LLM tool hiding, generic
  normalization/ranking, service projection and the UI, explicitly showing why
  podcast must not enter itinerary code;
- reproduced existing-domain and one-provider podcast baselines using frozen
  fixtures;
- frozen v1 request, provider-search/result/record/extensions, candidate,
  internal-raw, ranker and public-result schemas;
- provider access/terms check, identity and safety policies, evaluation split,
  leakage audit, risk register and Semester 2 work plan.

A fixture adapter, initial normalizer, ranker baseline or UI mock is useful but
**optional** at Interim. System understanding, contract decisions and baseline
evidence are the required implementation-equivalent work.

## Evaluation and acceptance

Each row below summarises one acceptance gate; the bullets after the table
are the detailed, normative version of the same requirements — read both.

| | Target |
|---|---|
| **Accept** | 50–80 frozen stratified queries with pooled, blinded 0/1/2 labels; NDCG@10 and judged-pool Recall@10 reported against provider-only and popularity/order baselines, with thresholds pilot-frozen before the locked test is opened |
| **Accept** | Zero known violations of hard explicit/language constraints; unknown explicit state excluded in strict mode |
| **Accept** | Provider order never changes stable item IDs; duplicate/over-merge rate reported with the identity policy that produced it |
| **Accept** | One-provider outage returns typed partial results; replay fixtures cover two-provider fusion and outage without network access |
| **Accept** | All original-domain and itinerary fixtures pass with the feature flag off; flag-off output is byte-equivalent to the frozen generic baseline |
| **Accept** | Provider-record contract tests reject every missing key, wrong type/nullability, extra extension key and provider mismatch before normalization |
| **Accept** | For every WP7 health state, the textual tool list, SDK definitions and dispatch allowlist agree; hidden tools produce zero provider calls and a typed `no_eligible_tools` outcome |
| **Accept** | No secret, feed content or raw provider object reaches the public response, generated frontend types or an LLM prompt |
| **Accept** | A defensible null relevance result passes if every contract, safety, identity, reproducibility and integration row above is met |

- Create 50-80 frozen podcast queries stratified by topic, language, creator,
  explicit policy and head/tail popularity. Pool top-20 from provider-only,
  popularity/order and proposed systems; assign blinded 0/1/2 relevance labels.
- Report NDCG@10, judged-pool Recall@10, zero-result rate, provider coverage,
  duplicate/over-merge rate, constraint violations, catalogue/source coverage,
  p50/p95 latency and response size. Do not call non-empty rate “recall.”
- Tune identity/ranking thresholds only on development cases. Open the locked
  test once; include provider-only and deterministic popularity/order baselines.
- Replay fixtures are the assessment path and cover two-provider fusion/outage.
  Opt-in bounded live runs for the available provider(s) report
  provider, timestamp, query, response hash and failures, but are not used to
  claim reproducible gains.
- Required invariants: hard explicit/language constraints have zero known
  violations; unknown explicit state is excluded in strict mode; provider order
  does not change stable IDs; one-provider outage returns typed partial results;
  all original-domain and itinerary fixtures pass with the flag off; no secret,
  feed content or raw provider object reaches the public response or LLM prompt.
- Provider-record contract tests cover both discriminated provider variants and
  reject every missing required key, wrong nullability/type, extra extension
  key, mismatched `native_id`/provider-specific ID, and ToolSpec/envelope/record
  provider mismatch before normalization.
- A malicious planner payload containing `provider_id`, endpoint, credential or
  deadline is rejected. For every WP7 health state, tests compare the textual
  tool list, SDK definitions and dispatch allowlist: `down`, `misconfigured` and
  not-yet-recovered tools appear in none of them. When all are hidden, there are
  zero provider calls and a typed `no_eligible_tools` outcome. Normal request
  bursts also obey WP7's cached-probe TTL/budget rather than probing per query.
- Parameter-bridge tests prove request `top_k -> max_results -> limit`, exact
  fixed-provider injection and current-request preference precedence. The same
  fixtures show all existing callers still default to 10 and feature-off output
  is byte-equivalent to the frozen generic baseline.
- Public-serialization snapshots seed arbitrary provider JSON, HTTP body/header,
  secret-like keys and typed internal extensions. Invalid internal values fail
  validation; valid `PodcastInternalRawV1` stays server-side and the complete
  `raw` field is absent from client-safe JSON and generated frontend types.
- Target improvements are pilot-frozen before the locked test. A defensible null
  relevance result is acceptable if contract, safety, identity, reproducibility
  and integration criteria are met.

## Workload plan (1 person, 2 semesters)

| Phase | Work |
|---|---|
| S1 weeks 1-4 | Understand the complete generic-domain path; provider/terms spike; freeze schemas, fixtures, item identity and evaluation protocol |
| S1 weeks 5-9 | Implement adapters, normalizer and one-provider/order baselines; build initial labels |
| S1 weeks 10-13 | Interim Report, contract review and optional first integrated slice |
| S2 weeks 1-5 | Cross-provider resolution, constraint ranker and end-to-end feature-flagged integration |
| S2 weeks 6-10 | Locked retrieval, outage, latency, safety and seven-domain regression evaluation |
| S2 weeks 11-13 | Error analysis, reproducible handoff, report, demo and viva preparation |

## Risks and controls

- **Provider change or access loss:** check in week 1; keep licensed/minimized
  fixtures and allow one supervisor-approved replacement without changing v1.
- **False cross-provider merges:** native IDs and feed URL dominate; fuzzy matches
  can abstain and over-merges are a separately reported critical error.
- **No comparable popularity signal:** never numerically mix undocumented scores;
  use query/constraint/evidence features and provider-specific normalization.
- **Scope overload:** episode recommendation, audio, subscriptions, learned
  routing and a new renderer are stretch or excluded.
- **Evaluation leakage:** query labels, thresholds and test cases are versioned;
  no LLM judge is the sole primary relevance assessor.

## Coding agents vs independent thinking

Coding agents may scaffold adapters, schemas, fixtures and UI types. Assessment
focuses on choices the student must defend: provider and identity semantics,
unknown/explicit policy, ranking signals, split and judging design, failure
analysis and proof that the extension does not change itinerary behaviour.

## Reading list

| Reference | Read it for |
|---|---|
| Covington et al., [Deep Neural Networks for YouTube Recommendations (2016)](https://research.google/pubs/deep-neural-networks-for-youtube-recommendations/) | Why candidate generation and ranking are separate stages |
| Rendle et al., [Bayesian Personalized Ranking (2009)](https://www.cs.mcgill.ca/~uai2009/papers/UAI2009_0139_48141db02b9f0b02bc7158819ebfa2c7.pdf) | Pairwise learning from implicit actions; background/stretches, not a claim that MetaRec already has item events |
| Steck, [Embarrassingly Shallow Autoencoders for Sparse Data (2019)](https://arxiv.org/abs/1905.03375) | A strong simple recommendation baseline when valid interactions become available |
| Dacrema et al., [Are We Really Making Much Progress? (2019)](https://arxiv.org/abs/1907.06902) | Reproducible splits and properly tuned simple baselines |
| Podcast Index, [API documentation](https://podcastindex-org.github.io/docs-api/) | Provider authentication, request and field contract; pin the checked revision |
| Apple, [iTunes Search API documentation](https://developer.apple.com/library/archive/documentation/AudioVideo/Conceptual/iTuneSearchAPI/index.html) | Search/storefront parameters and documented usage constraints; re-check before implementation |

## Boundary

The student may edit podcast-specific routing vocabulary, preferences/profile,
ToolSpecs/adapters, generic-domain branches, strict API types and generic UI
support behind a feature flag. The student may not modify itinerary planning,
replace the global router, fetch podcast feeds server-side, store listening
history without a separately approved contract, or change other domain outputs.
See [the collection rules](../README.md).

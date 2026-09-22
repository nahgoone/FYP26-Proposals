# WP2 · Hybrid Cold-Start Movie Recommendation for MetaRec

[简体中文](README-zh.md) | **English**

> Unfamiliar term? Terms shared across the proposals are defined in the [shared glossary](../README.md#glossary).

| | |
|---|---|
| **Team size** | 1 student |
| **Difficulty** | medium (●●●○○) |
| **Domain** | movie and TV candidates returned by the current movie path |
| **Headline evidence** | chronological NDCG/Recall, cold-user/item slices, hard-constraint correctness |

## Background and why choose this project

Movie recommendation is a useful meeting point between classical recommender
systems and modern conversational interfaces. Collaborative signals can reveal
patterns that a query does not state, while genre, cast, director and synopsis
features still work for a new user or a new title. A production system needs
both—and must respect an explicit request such as “no horror” even when history
suggests otherwise.

This one-person FYP teaches implicit-feedback modelling, cold-start design,
dataset/entity mapping, offline experimental discipline and safe deployment.
Students finish with a real hybrid ranker and an honest comparison against
simple strong baselines, rather than a notebook that cannot enter the product.

## Research question and scope

Can a collaborative/content hybrid rerank the existing MetaRec movie candidate
pool better than its generic ranker while preserving explicit current-query
constraints and useful cold-start behaviour?

The ranker consumes candidates already returned by the current TMDB-backed
path. It does not replace retrieval, edit the router or itinerary planner,
train on private MetaRec histories, or treat a MovieLens user vector as a real
MetaRec user. LightGCN is a measured stretch; a reproducible EASE/ItemKNN plus
content hybrid is sufficient for the core project.

## Existing implementation strategy and baselines

Keep the current provider, normalisation, deduplication and generic rank path
as **B0**. Do not delete it.

| ID | System |
|---|---|
| **B0 — generic** | Current rating/review/popularity/title-based order on the frozen candidates. |
| **B1 — classical** | MostPopular and the stronger of ItemKNN/EASE selected on development users. |
| **M2 — hybrid** | Collaborative score where identity/history permits, plus query/profile match on genre, cast, director and media type, calibrated popularity and explicit cold-start fallback. |

All systems see the same candidates and hard filters. Report collaborative,
content and popularity ablations; sparse users, TV items absent from MovieLens,
and unmapped IDs must return a valid content/popularity fallback.

## Complete runtime input contracts

Unknown top-level fields are rejected. Timestamps use RFC 3339 UTC. The server
derives `user_id` from authentication and never accepts it in these objects.

### `RankerRequestV1`

| Field | Type and rule |
|---|---|
| `schema_version` | constant `ranker-request.v1` |
| `request_id` | recommendation-request correlation ID |
| `task_id` | current MetaRec task ID |
| `domain` | constant `movie` |
| `query` | exact current request |
| `fused_preferences` | typed movie preferences, including current genre/media/rating constraints |
| `candidates` | bounded, normalised and deduplicated `RecommendationItemInternal[]` |
| `interactions` | chronological `ItemInteractionV1[]`; may be empty |
| `top_k` | bounded requested result count |
| `seed` | integer for every stochastic component |

Every `RecommendationItemInternal` has exactly: `id`, `domain`, `title`,
`subtitle`, `description`, `image_url`, `url`, `rating`, `reviews_count`,
`source`, `tags`, `why`, `gps_coordinates`, and `raw`. Missing optional values
are null. Validated `raw` may supply TMDB ID, media type, genres, cast, director,
vote count and provider popularity; the ranker must not invent them.

`RecommendationItemInternal` is this proposal's name for a shape that already exists — do not go looking for that class. It is `RecommendationItem` in `service.py`, the internal item the graph passes around; the public, stricter one is `RecommendationItemAPI` in `main.py`, which is the same field list **minus `raw`**. The two names matter because `raw` is exactly where your provider-specific features live and exactly what must never reach the client.

### `ItemInteractionV1`

| Field | Type and rule |
|---|---|
| `event_id` | unique idempotency ID |
| `domain` | constant `movie` |
| `item_id` | canonical item ID shown in an earlier result |
| `action` | `save`, `hide`, `positive`, `negative`, or `consumed` |
| `result_id` | result in which the item appeared |
| `occurred_at` | server-recorded timestamp |

**This seam already exists — you consume it, you do not build it.** MetaRec
ships an item-level interaction store and UI in your pinned commit.
Registered users see
**Save / Not interested / Watched** chips under every generic result card;
guests do not. Do not add a second control or a second table, and do not
relabel the result-level `/api/feedback` as item feedback — it still has no
item id.

Where it lives and what you call:

| Piece | Location |
|---|---|
| Table and migration | `item_interactions`, `alembic/versions/20260821_0007_item_interactions.py` |
| Your read seam | `business_repositories.item_interaction_repository.list_for_user(user_id, domain="movie")` — chronological, active rows only by default; `include_revoked=True` for the full audit trail |
| Wire projection | `business_models.to_interaction_v1(record)` gives exactly the `ItemInteractionV1` shape above plus `schema_version="item-interaction.v1"`; it carries no `user_id` and no payload, so it is safe to dump into your evaluator fixtures |
| HTTP (UI and smoke tests) | `POST/GET /api/item-interactions`, `DELETE /api/item-interactions/{event_id}`, `GET /api/item-interactions/options?domain=movie` |
| UI control | `MetaRec-ui/src/ui/ItemInteractionControls.tsx`, mounted from `GenericItemsSection` in `Chat.tsx` |
| Contract tests | `tests/test_item_interactions_api.py` (unit) and `tests/test_item_interactions_pg.py` (Postgres) — read them; they are the executable spec |

Semantics you must model correctly, because they are enforced in the
database, not just documented:

- `event_id` is the idempotency key. Replaying one returns the stored row.
- `save` and `hide` are **toggles**: at most one *active* row each per
  (user, domain, item), and they are mutually exclusive — saving un-hides,
  hiding un-saves. Undo sets `revoked_at`; nothing is hard-deleted. A partial
  unique index guarantees this even under concurrent taps.
- `positive`, `negative` and `consumed` are **append-only events**. Two taps
  on "Watched" are two rows with two timestamps. That is deliberate: your
  ranker needs the repeat, so never collapse them when you load history.
- `positive`/`negative` are accepted by the API but have **no chip yet**. Do
  not assume you will see them in real data; design for the three that exist.
- Each row keeps a bounded `payload.item` snapshot (`title`, `subtitle`,
  `source`, `url`) and the `result_id`/`task_id` it was shown in, so you can
  rebuild an offline dataset without re-calling providers. The provider `raw`
  blob is never stored there.

Empty history is still a required cold-start input, and the identity caveat
stands: `item_id` is whatever `generic_graph._item()` assigned, which for
movie is only as stable as the provider id it was derived from. Your
identity section decides how two ids for the same thing are reconciled — the
store does not do that for you.

## Complete runtime output contract — `RankerResultV1`

| Field | Type and rule |
|---|---|
| `schema_version` | constant `ranker-result.v1` |
| `request_id` | exact input request ID |
| `ranked` | ordered `{item_id, rank, score, score_components, reason_codes}[]` |
| `excluded` | `{item_id, reason_code}[]`; accounts for every unranked candidate |
| `model_name`, `model_version`, `feature_version` | pinned identifiers |
| `warnings` | mapping, cold-start and fallback codes only |
| `latency_ms` | ranker-only monotonic duration |

No output ID may be absent from input and no ID may repeat. Required components
are `eligibility`, `collaborative`, `content`, `query_match`, `popularity` and
`cold_start`; document scale and weights. Allowed reasons include
`HISTORY_AFFINITY`, `GENRE_MATCH`, `CAST_OR_DIRECTOR_MATCH`, `COLD_START_CONTENT`,
`POPULAR_FALLBACK`, `EXCLUDED_GENRE` and `BELOW_MIN_RATING`. A deterministic
template maps positive codes to the existing `why` field.

## Entity mapping and strict API integration

Map MovieLens `movieId` to TMDB through the release's `links.csv`. Version the
mapping and report missing/one-to-many cases. TMDB TV candidates without a
valid MovieLens link remain eligible for content/popularity scoring and carry
`COLLABORATIVE_UNAVAILABLE`; do not fuzzy-join by title/year without a reviewed
confidence threshold and error sample. Offline MovieLens user factors are used
only to train/evaluate the public benchmark. An online MetaRec user profile is
folded in solely from that authenticated user's own `ItemInteractionV1` events.

Insert the ranker after normalisation/deduplication and before existing top-10
and public-result projection. It may reorder or exclude candidates only. Join
IDs back to original internal objects, then validate the unchanged strict
`RecommendationItemAPI`. Scores stay in server experiment metadata/Debug
Arena; only deterministic `why` uses a current public field.

Concretely, that seam is one line in
`langgraph_metarec/graphs/generic_graph.py`:

```python
state["items"] = _rank_items(items)[:10]
```

`_rank_items` de-duplicates via `_same_recommendation` /
`_merge_recommendation_items` and then sorts by `_item_score`, which is the
tuple `(rating, reviews_count, raw["popularity"], title)`. That sort **is** B0 —
reproduce it exactly before you try to beat it. Your ranker replaces the sort,
not the de-duplication, and the `[:10]` cut stays after you.

For injection, prefer the mechanism the graph already has:
`GenericGraphAdapters` is the dataclass through which `tool_registry` and the
gather `reasoner` are already passed in, so adding an optional `ranker` field
there keeps the flag-off path byte-identical and keeps your tests free of
monkeypatching. `run_generic_domain_graph` is the entry point that builds it.

Feature flag `METAREC_MOVIE_RANKER` has exactly `legacy|domain_v1`, defaults to
`legacy`, and rejects invalid startup configuration. Legacy bypasses ranking
and interaction access and must reproduce frozen B0 responses. Error, timeout,
empty result, duplicate or unknown ID falls back to original order. Explicit
current `exclude_genres`, media type and `min_rating` are hard filters applied
before scoring; profile/history is always soft.

## Deliverables and workload

1. **D0 — Interim Report.** Mandatory system understanding: trace router →
   movie tool parameters → TMDB/provider → normalisation/dedup → generic rank →
   strict API/UI; reproduce B0; audit feedback, candidate features and IDs;
   freeze contracts, split, mapping and leakage tests. A baseline, mapping
   script or adapter fixture is optional preliminary implementation.
2. **D1 — Data and mapping.** Freeze one official MovieLens release/subset and
   TMDB links, data sheet, mapping coverage/error sample and temporal folds.
3. **D2 — Strong baselines.** MostPopular plus ItemKNN/EASE with development-
   only tuning and reproducible training artifacts.
4. **D3 — Hybrid M2.** Content/collaborative fusion, cold-start fallback,
   calibrated scores/reasons and component ablations.
5. **D4 — Integration.** Runtime contracts, a read adapter over the shipped item-interaction seam, feature flag,
   strict API projection, privacy separation and network-free contract tests.
6. **D5 — Evaluation.** One-command ranking report, per-case artifacts,
   confidence intervals, error slices, latency and opt-in live smoke.

Suggested schedule: S1 weeks 1–4 understanding/data, 5–8 B0/B1, 9–13 M2;
S2 weeks 1–5 integration, 6–10 locked evaluation, 11–13 report/demo.

## Evaluation interface

Each `DomainEvalCaseV1` JSONL row contains `case_id`, anonymous `user_key`,
`cutoff_time`, `query`, `fused_preferences`, frozen `candidates`, chronological
`history`, future `ground_truth_item_ids`, `strict_constraints` and
`slice_labels`. History must precede the cutoff; targets must follow it. Mark
whether the candidate pool contains a target.

```text
python -m eval.domain_ranker --domain movie --fixture eval/movie_v1.jsonl \
  --systems generic classical domain_v1 --out artifacts/movie-eval
```

Use chronological leave-last-out (or leave-last-two-out) per user. Report
provider candidate recall separately; compute conditional Recall@10, NDCG@10
and MRR@10 only when the target is in the shared pool. Also report catalogue
coverage, popularity bias, mapping coverage, hard-constraint violations and
p50/p95 latency. Slice by cold/warm user, cold/warm item, head/tail popularity,
movie/TV, history length and mapping availability. Bootstrap whole users.

### Acceptance evidence

- Feature-off output is identical to frozen B0 and passes current strict API
  fixtures; every output ID belongs to its input.
- Hard genre/media/rating violations are zero in deterministic tests; cold and
  unmapped cases return valid results without network access.
- Conditional M2 NDCG@10 exceeds the stronger B0/B1 under a pre-frozen
  user-bootstrap minimum effect; 5% relative lift is directional.
- M2 is non-inferior on the cold-user slice under a supervisor-frozen margin,
  and reports provider-recall ceiling instead of crediting the ranker for
  retrieval misses.
- Ranker-only p95 ≤20 ms for 100 candidates on declared hardware.

## Data and reading list

Use a frozen official [MovieLens dataset](https://grouplens.org/datasets/movielens/)
release and its `links.csv`; record the licence and checksum. Public benchmark
ratings never enter a MetaRec user's online profile.

Shared recommender core (four papers):

1. Covington et al., **Deep Neural Networks for YouTube Recommendations**
   (RecSys 2016), [Google Research](https://research.google/pubs/deep-neural-networks-for-youtube-recommendations/) — retrieval/ranking separation.
2. Rendle et al., **BPR** (UAI 2009), [arXiv](https://arxiv.org/abs/1205.2618)
   — implicit pairwise ranking.
3. Steck, **Embarrassingly Shallow Autoencoders for Sparse Data** (WWW 2019),
   [arXiv](https://arxiv.org/abs/1905.03375) — strong sparse baseline.
4. Dacrema et al., **Are We Really Making Much Progress?** (RecSys 2019),
   [arXiv](https://arxiv.org/abs/1907.06902) — reproducible comparison.

Movie-specific (two papers):

5. Harper & Konstan, **The MovieLens Datasets: History and Context** (TIIS
   2015), [DOI](https://doi.org/10.1145/2827872) — provenance, evolution and
   correct interpretation of MovieLens.
6. He et al., **LightGCN: Simplifying and Powering Graph Convolution Network
   for Recommendation** (SIGIR 2020), [arXiv](https://arxiv.org/abs/2002.02126)
   — optional collaborative stretch with a clear classical comparator.

## Coding agents versus independent thinking

Coding agents can generate loaders, recommenders and tests. The viva focuses on
mapping errors, cold-start assumptions, temporal leakage, candidate-recall
ceilings, constraint precedence and whether the hybrid adds evidence beyond a
well-tuned shallow baseline.

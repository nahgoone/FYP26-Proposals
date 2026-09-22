# WP3 · Hybrid and Diversity-Aware Book Recommendation for MetaRec

[简体中文](README-zh.md) | **English**

> Unfamiliar term? Terms shared across the proposals are defined in the [shared glossary](../README.md#glossary).

| | |
|---|---|
| **Team size** | 1 student |
| **Difficulty** | medium (●●●○○) |
| **Domain** | book |
| **Headline evidence** | ranking accuracy, intra-list diversity, catalogue coverage and cold-book performance |

## Background and why choose this project

Books expose a weakness of one-number recommender evaluation. A list of ten
near-identical thrillers may score well yet be unhelpful; a diverse list may be
interesting but irrelevant. Books also have sparse feedback and messy edition,
ISBN and work identities. This project asks a student to balance relevance and
diversity while making those trade-offs visible.

The work develops practical skills in content and collaborative recommendation,
multi-objective ranking, entity identity, offline evaluation and production API
integration. The required model is deliberately lightweight, so one student
can spend time on experimental quality and a polished system rather than GPU
scale.

## Research question and scope

Can a content/collaborative hybrid with controlled topic diversification rerank
MetaRec's existing book candidates better than its generic path, especially for
new or sparsely interacted books, without sacrificing relevance?

The project ranks candidates returned by the current Hardcover/Open Library
path. It does not build a crawler, modify provider retrieval, domain routing or
itinerary planning, generate book facts, or solve universal cross-provider
entity resolution. Text embeddings are optional; a transparent metadata/BM25
and shallow collaborative hybrid is the required core.

## Existing implementation strategy and baselines

Keep the current provider, normalisation, deduplication and generic ranking as
the feature-off baseline.

| ID | System |
|---|---|
| **B0 — generic** | Current MetaRec generic candidate order/score, unchanged. |
| **B1 — classical** | BM25 metadata relevance plus the stronger of MostPopular and ItemKNN/EASE selected on development data. |
| **M2 — hybrid-diverse** | Query/profile content match + collaborative affinity when available + calibrated popularity, followed by a declared MMR/xQuAD-style topic-diversification step. |

Compare the relevance model before and after diversification and sweep the
trade-off coefficient on development data. Cold or unmapped books use content
and popularity; an absent collaborative feature is never encoded as a negative.

## Complete runtime input contracts

Unknown top-level fields are rejected. Timestamps are RFC 3339 UTC. Authenticated
server context supplies `user_id`; client JSON never does.

### `RankerRequestV1`

| Field | Type and rule |
|---|---|
| `schema_version` | constant `ranker-request.v1` |
| `request_id` | recommendation-request correlation ID |
| `task_id` | current MetaRec task ID |
| `domain` | constant `book` |
| `query` | exact current user request |
| `fused_preferences` | typed book preferences such as genres/subjects, authors, publisher, language and current constraints |
| `candidates` | bounded, normalised and deduplicated `RecommendationItemInternal[]` |
| `interactions` | chronological `ItemInteractionV1[]`; may be empty |
| `top_k` | bounded requested count |
| `seed` | integer for stochastic components and tie-breaking |

Every `RecommendationItemInternal` has exactly: `id`, `domain`, `title`,
`subtitle`, `description`, `image_url`, `url`, `rating`, `reviews_count`,
`source`, `tags`, `why`, `gps_coordinates`, and `raw`. Missing optional values
are null. Validated `raw` may contain provider book/work/edition keys, ISBN,
authors, subjects, language, publisher, publication year and description.

`RecommendationItemInternal` is this proposal's name for a shape that already exists — do not go looking for that class. It is `RecommendationItem` in `service.py`, the internal item the graph passes around; the public, stricter one is `RecommendationItemAPI` in `main.py`, which is the same field list **minus `raw`**. The two names matter because `raw` is exactly where your provider-specific features live and exactly what must never reach the client.

### `ItemInteractionV1`

| Field | Type and rule |
|---|---|
| `event_id` | unique idempotency ID |
| `domain` | constant `book` |
| `item_id` | canonical ID shown in an earlier result |
| `action` | `save`, `hide`, `positive`, `negative`, or `consumed` |
| `result_id` | result that showed the item |
| `occurred_at` | server-recorded timestamp |

**This seam already exists — you consume it, you do not build it.** MetaRec
ships an item-level interaction store and UI in your pinned commit.
Registered users see
**Save / Not interested / Read** chips under every generic result card;
guests do not. Do not add a second control or a second table, and do not
relabel the result-level `/api/feedback` as item feedback — it still has no
item id.

Where it lives and what you call:

| Piece | Location |
|---|---|
| Table and migration | `item_interactions`, `alembic/versions/20260821_0007_item_interactions.py` |
| Your read seam | `business_repositories.item_interaction_repository.list_for_user(user_id, domain="book")` — chronological, active rows only by default; `include_revoked=True` for the full audit trail |
| Wire projection | `business_models.to_interaction_v1(record)` gives exactly the `ItemInteractionV1` shape above plus `schema_version="item-interaction.v1"`; it carries no `user_id` and no payload, so it is safe to dump into your evaluator fixtures |
| HTTP (UI and smoke tests) | `POST/GET /api/item-interactions`, `DELETE /api/item-interactions/{event_id}`, `GET /api/item-interactions/options?domain=book` |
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
  on "Read" are two rows with two timestamps. That is deliberate: your
  ranker needs the repeat, so never collapse them when you load history.
- `positive`/`negative` are accepted by the API but have **no chip yet**. Do
  not assume you will see them in real data; design for the three that exist.
- Each row keeps a bounded `payload.item` snapshot (`title`, `subtitle`,
  `source`, `url`) and the `result_id`/`task_id` it was shown in, so you can
  rebuild an offline dataset without re-calling providers. The provider `raw`
  blob is never stored there.

Empty history is still a required cold-start input, and the identity caveat
stands: `item_id` is whatever `generic_graph._item()` assigned, which for
book is only as stable as the provider id it was derived from. Your
identity section decides how two ids for the same thing are reconciled — the
store does not do that for you.

## Complete runtime output contract — `RankerResultV1`

| Field | Type and rule |
|---|---|
| `schema_version` | constant `ranker-result.v1` |
| `request_id` | exact input request ID |
| `ranked` | ordered `{item_id, rank, score, score_components, reason_codes}[]` |
| `excluded` | `{item_id, reason_code}[]`; accounts for all unranked candidates |
| `model_name`, `model_version`, `feature_version` | pinned identifiers |
| `warnings` | identity, missing-feature, cold-start and fallback codes |
| `latency_ms` | ranker-only monotonic duration |

Output IDs are unique and drawn only from input. Required components are
`eligibility`, `query_content`, `preference_match`, `collaborative`,
`popularity`, and `diversity_penalty`. Reasons come from an allow-list such as
`SUBJECT_MATCH`, `AUTHOR_MATCH`, `HISTORY_AFFINITY`, `COLD_BOOK_CONTENT`,
`DIVERSIFIED_TOPIC`, `POPULAR_FALLBACK`, `EXCLUDED_AUTHOR` and
`UNKNOWN_REQUIRED_FIELD`. A deterministic template, not an LLM, converts
positive reasons into the existing `why` field.

## Book identity and strict API integration

Represent provider IDs without pretending that an edition and a work are the
same entity. Prefer a normalised ISBN-13 for exact edition matching, then an
Open Library work/edition key or stable Hardcover ID. Cross-provider merge is
allowed only on an exact trusted identifier. Uncertain records stay separate
and produce an identity warning. Report field provenance and mapping coverage.

Insert the ranker after provider normalisation/deduplication and before existing
top-10/public projection. It may reorder/exclude input candidates only and must
join results back to the untouched internal objects. Validate the existing
strict `RecommendationItemAPI`; scores stay in server metadata/Debug Arena and
only deterministic `why` reaches the public response.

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

Feature flag `METAREC_BOOK_RANKER` accepts exactly `legacy|domain_v1`, defaults
to `legacy`, and rejects invalid startup values. Legacy bypasses the adapter
and interaction read and reproduces frozen B0 fixtures. Error, timeout, empty
output, duplicate or unknown ID falls back to original order. Current explicit
author/language/year exclusions or requirements are hard filters. If a required
field is missing in strict mode, exclude with `UNKNOWN_REQUIRED_FIELD`; do not
guess. Profile/history and diversity are soft and cannot restore an excluded
candidate.

## Deliverables and workload

1. **D0 — Interim Report.** Mandatory: trace router → book tool parameters →
   providers → normalisation/deduplication → generic rank → strict API/UI;
   reproduce B0; audit feedback and work/edition/ISBN identity; freeze contracts,
   data split, diversity definition and leakage tests. A BM25 baseline, identity
   adapter or ranker hook is optional preliminary implementation.
2. **D1 — Data/identity package.** Freeze a licensed UCSD Book Graph genre
   subset, provider-style fixtures, data sheet, mappings and error sample.
3. **D2 — Baselines.** Reproduce B0 and implement/tune BM25, MostPopular and
   ItemKNN/EASE using development data only.
4. **D3 — M2 ranker.** Hybrid relevance, cold-book fallback, controlled
   diversification, calibrated reasons and ablations.
5. **D4 — Integration.** Contracts, a read adapter over the shipped item-interaction seam, feature flag,
   strict projection, failure fallback and network-free tests.
6. **D5 — Evaluation.** One-command report, relevance/diversity Pareto curve,
   per-case output, user-bootstrap intervals, slices and latency.

Suggested schedule: S1 weeks 1–4 system/data/identity, 5–8 B0/B1, 9–13 hybrid;
S2 weeks 1–5 diversification/integration, 6–10 evaluation, 11–13 report/demo.

## Evaluation interface

Each `DomainEvalCaseV1` JSONL row contains `case_id`, anonymous `user_key`,
`cutoff_time`, `query`, `fused_preferences`, frozen `candidates`, chronological
`history`, future `ground_truth_item_ids`, `strict_constraints` and
`slice_labels`. Events before cutoff are input; later interactions are targets.
The row records whether a target is in the shared candidate pool.

```text
python -m eval.domain_ranker --domain book --fixture eval/book_v1.jsonl \
  --systems generic classical domain_v1 --out artifacts/book-eval
```

Freeze either a chronological or user-disjoint protocol before the locked test;
chronological is preferred when timestamps are reliable. Report provider/corpus
candidate recall separately, then conditional Recall@10, NDCG@10 and MRR@10.
Also report intra-list topic diversity, catalogue/author coverage, novelty,
mapping coverage, constraint violations and p50/p95 latency. Plot accuracy
against diversity for every predeclared coefficient. Slice by cold book,
history length, popular/tail book, genre, mapping failure and missing metadata.
Bootstrap users, not rows.

### Acceptance evidence

- Feature-off output matches B0 and the unchanged strict API; every output ID
  belongs to its input and all deterministic tests are network-free.
- Hard-constraint violations are zero and unknown required metadata follows the
  declared strict policy.
- M2 relevance before diversification beats the stronger B0/B1 under a
  supervisor-frozen user-bootstrap minimum effect; 5% NDCG@10 lift is the
  directional target.
- Select the final diversity coefficient on development data. On locked test it
  must improve intra-list diversity under a frozen relevance non-inferiority
  margin; report the entire Pareto curve even if the hypothesis fails.
- Ranker-only p95 ≤25 ms for 100 candidates on declared hardware; cold books
  always receive a valid content/popularity score.

## Data and reading list

Use a frozen, documented genre subset of the [UCSD Book
Graph](https://sites.google.com/eng.ucsd.edu/ucsdbookgraph/home), subject to its
published access/licence conditions. Do not publish MetaRec user interactions.

Shared recommender core (four papers):

1. Covington et al., **Deep Neural Networks for YouTube Recommendations**
   (RecSys 2016), [Google Research](https://research.google/pubs/deep-neural-networks-for-youtube-recommendations/) — candidate/ranker boundary.
2. Rendle et al., **BPR** (UAI 2009), [arXiv](https://arxiv.org/abs/1205.2618)
   — ranking implicit feedback.
3. Steck, **Embarrassingly Shallow Autoencoders for Sparse Data** (WWW 2019),
   [arXiv](https://arxiv.org/abs/1905.03375) — strong sparse baseline.
4. Dacrema et al., **Are We Really Making Much Progress?** (RecSys 2019),
   [arXiv](https://arxiv.org/abs/1907.06902) — baseline and reproducibility discipline.

Book-specific (two papers):

5. Ziegler et al., **Improving Recommendation Lists Through Topic
   Diversification** (WWW 2005), [DOI](https://doi.org/10.1145/1060745.1060754)
   — controllable relevance/diversity trade-off.
6. Wan & McAuley, **Item Recommendation on Monotonic Behavior Chains** (RecSys
   2018), [author PDF](https://cseweb.ucsd.edu/~jmcauley/pdfs/recsys18b.pdf) —
   book interaction structure and the UCSD data context.

## Coding agents versus independent thinking

Coding agents can implement BM25, metrics and adapters. The viva tests edition
versus work identity, leakage, the meaning of diversity, trade-off selection,
missing-metadata policy and whether a small relevance gain justifies a less
useful list.

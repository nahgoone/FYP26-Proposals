# D1 · Short- and Long-Term Music Recommendation for MetaRec

[简体中文](README-zh.md) | **English**

| | |
|---|---|
| **Team size** | 1 student |
| **Difficulty** | medium (●●●○○) |
| **Domain** | music |
| **Headline evidence** | temporal next-item ranking, short/long-term ablation, novelty and coverage |

## Background and why choose this project

Music taste has two timescales. A listener may consistently prefer jazz while
temporarily exploring a new artist or wanting energetic tracks for today. A
generic popularity sort cannot represent both signals. This project lets one
student build an end-to-end recommender experiment in a real agent system while
keeping the machine-learning scope achievable.

The student will learn implicit-feedback modelling, sequential evaluation,
identity resolution, feature engineering, ranking metrics and safe API rollout.
The result is portfolio-friendly: it includes a reproducible offline study and
a visible product integration, without requiring a large language model or a
large GPU to create the core result.

## Research question and scope

Can an interpretable hybrid of recent listening intent and long-term taste
rerank MetaRec's retrieved music candidates better than its current generic
ranker and strong classical baselines?

The required system ranks only candidates already returned by the current
music providers. It does not train a generative music model, scrape a new
catalogue, change domain routing, alter itinerary planning, or claim that a
public dataset user is a real MetaRec user. A compact SASRec experiment is
stretch work; a deterministic short/long-term hybrid is the required method.

## Existing implementation strategy and baselines

The existing music provider, normalisation, deduplication and generic ranking
path is retained as a frozen baseline, not deleted.

| ID | System |
|---|---|
| **B0 — generic** | Current MetaRec candidate path and generic score/order, unchanged. |
| **B1 — classical** | MostPopular plus ItemKNN or a first-order item/artist transition model; select on development data. |
| **M2 — domain hybrid** | Recency-weighted short-term transition/artist intent + long-term artist/genre affinity + query match + calibrated popularity. |

All systems receive the same frozen candidates. Report the components alone
and in combination. Sparse or unmapped histories must fall back to a declared
B1/B0 route, never fail the request.

## Complete runtime input contracts

Unknown top-level fields are rejected. Timestamps are RFC 3339 UTC. `user_id`
is derived from authenticated server context and is never accepted here.

### `RankerRequestV1`

| Field | Type and rule |
|---|---|
| `schema_version` | constant `ranker-request.v1` |
| `request_id` | recommendation-request correlation ID |
| `task_id` | current MetaRec task ID |
| `domain` | constant `music` |
| `query` | current user query; never silently rewritten |
| `fused_preferences` | typed music preferences after existing profile/current-turn fusion |
| `candidates` | bounded, already normalised and deduplicated `RecommendationItemInternal[]` |
| `interactions` | chronological `ItemInteractionV1[]`; may be empty |
| `top_k` | requested result count, bounded by candidate count |
| `seed` | integer used by every stochastic component |

Every `RecommendationItemInternal` has exactly these shared fields:
`id`, `domain`, `title`, `subtitle`, `description`, `image_url`, `url`,
`rating`, `reviews_count`, `source`, `tags`, `why`, `gps_coordinates`, and
`raw`. Missing optional values are null, not invented. Music-specific provider
fields such as MusicBrainz recording/artist IDs may be read only from validated
`raw` data.

### `ItemInteractionV1`

| Field | Type and rule |
|---|---|
| `event_id` | unique idempotency ID |
| `domain` | constant `music` |
| `item_id` | canonical item ID visible in an earlier result |
| `action` | `save`, `hide`, `positive`, `negative`, or `consumed` |
| `result_id` | result in which the item was shown |
| `occurred_at` | server-recorded timestamp |

The project adds an additive item-level **Save / Not interested / Played**
control and repository, or consumes an equivalent supervisor-provided seam.
Existing result-level `/api/feedback` is not relabelled as item feedback.
Duplicate `event_id` values are idempotent. Empty history is a required
cold-start input.

## Complete runtime output contract — `RankerResultV1`

| Field | Type and rule |
|---|---|
| `schema_version` | constant `ranker-result.v1` |
| `request_id` | exact input request ID |
| `ranked` | ordered `{item_id, rank, score, score_components, reason_codes}[]` |
| `excluded` | `{item_id, reason_code}[]`; every missing input candidate is accounted for |
| `model_name`, `model_version`, `feature_version` | pinned reproducibility identifiers |
| `warnings` | mapping, sparse-history and fallback codes; no free-form secrets |
| `latency_ms` | ranker-only monotonic duration |

`ranked` may only reference input candidates and contains no duplicate ID.
Required score components are `short_term`, `long_term`, `query_match` and
`popularity`; weights and normalisation are versioned. Reason codes come from a
small allow-list such as `RECENT_ARTIST`, `LONG_TERM_GENRE`, `QUERY_MATCH`,
`POPULAR_FALLBACK`, and `UNSEEN_ARTIST`. The system generates `why`
deterministically from these codes; the model must not invent an explanation.

## Identity and strict API integration

Use a MusicBrainz recording ID when available, then a stable provider ID, then
a conservative normalised `(artist, title)` fallback. Ambiguous records remain
separate. Log mapping coverage and `IDENTITY_UNMAPPED`; do not join by title
alone.

Insert the adapter **after provider normalisation and deduplication, before the
existing top-10/public-result projection**. It may reorder or exclude input
candidates but may not create an item or change provider facts. Ranked IDs are
joined back to the original internal objects and validated against the current
strict `RecommendationItemAPI`. Scores/components remain server-side experiment
metadata or appear in Debug Arena only; no new public field is added. Only the
existing `why` field may receive the deterministic explanation.

Feature flag `METAREC_MUSIC_RANKER` has exactly `legacy` and `domain_v1`.
Missing means `legacy`; invalid configuration fails at startup. `legacy`
bypasses the adapter and interaction read, and must match frozen B0 response
fixtures. Runtime error, timeout, empty output or unknown ranked ID falls back
to the original candidate order with a warning. The current query's explicit
constraints are hard filters and always outrank profile/history signals.

## Deliverables and workload

1. **D0 — Interim Report.** Mandatory: trace router → music tool parameters →
   provider → normalisation/deduplication → generic ranker → strict API/UI;
   reproduce B0; audit feedback and item identity; freeze schemas, dataset,
   temporal split and leakage tests. An ItemKNN baseline, adapter fixture or
   preliminary hook is optional.
2. **D1 — Dataset and identity adapter.** Produce a licensed, versioned small
   ListenBrainz sample, mapping report, data sheet and deterministic splits.
3. **D2 — Baselines.** Reproduce B0 on snapshots and implement B1 with tuned
   hyperparameters and popularity/item-coverage reports.
4. **D3 — Hybrid ranker.** Implement M2, fallback, score/reason provenance and
   ablations for short-term versus long-term signals.
5. **D4 — Runtime integration.** Contracts, item interaction seam, feature
   flag, strict response projection and network-free contract tests.
6. **D5 — Evaluation.** One-command offline report, per-case artifact,
   uncertainty, slices, latency and opt-in live smoke test.

Suggested schedule: Semester 1 weeks 1–4 system/dataset understanding, weeks
5–8 B0/B1, weeks 9–13 M2 prototype; Semester 2 weeks 1–5 integration, weeks
6–10 locked evaluation, weeks 11–13 report and demo.

## Undergraduate-readable evaluation interface

Each `DomainEvalCaseV1` JSONL row contains `case_id`, anonymous `user_key`,
`cutoff_time`, `query`, `fused_preferences`, frozen `candidates`, chronological
`history`, one or more future `ground_truth_item_ids`, `strict_constraints` and
`slice_labels`. The evaluator asserts every history event precedes the cutoff
and every target follows it.

```text
python -m eval.domain_ranker --domain music --fixture eval/music_v1.jsonl \
  --systems generic classical domain_v1 --out artifacts/music-eval
```

Use a strict temporal next-item protocol and fit only on pre-cutoff events.
Report Recall@10, NDCG@10 and MRR@10, catalogue coverage, artist coverage,
novelty/popularity bias, mapping coverage and p50/p95 latency. Slice by history
length, head/tail target, new versus known artist, query type and cold start.
Bootstrap by user, not by row. Live provider calls are smoke tests only; the
locked comparison uses identical snapshots.

### Acceptance evidence

- B0 feature-off responses and current strict API fixtures are unchanged.
- No ranked/excluded ID falls outside the input; no current hard constraint is
  violated; all deterministic tests run without network access.
- M2 beats the stronger of B0 and selected B1 on NDCG@10 under a
  supervisor-frozen user-bootstrap minimum effect; a 5% relative lift is the
  directional target, not a post-hoc pass rule.
- The short/long-term ablation explains the gain on at least the declared
  history and new-artist slices; coverage and novelty cannot be hidden behind
  one accuracy number.
- Ranker-only p95 latency is at most 20 ms for 100 candidates on declared
  hardware; cold/sparse histories always return a valid fallback result.

## Data and reading list

Use a frozen, documented subset of the official [ListenBrainz data
dumps](https://listenbrainz.org/data/) (CC0 at the time of selection); retain
the licence snapshot and never publish MetaRec user events. LFM-1b may inform
design but is not required data because its original public download is no
longer generally available.

Shared recommender core (four papers):

1. Covington et al., **Deep Neural Networks for YouTube Recommendations**
   (RecSys 2016), [Google Research](https://research.google/pubs/deep-neural-networks-for-youtube-recommendations/) — candidate generation versus ranking.
2. Rendle et al., **BPR: Bayesian Personalized Ranking from Implicit Feedback**
   (UAI 2009), [arXiv](https://arxiv.org/abs/1205.2618) — pairwise implicit-feedback objective.
3. Steck, **Embarrassingly Shallow Autoencoders for Sparse Data** (WWW 2019),
   [arXiv](https://arxiv.org/abs/1905.03375) — strong achievable sparse baseline.
4. Dacrema et al., **Are We Really Making Much Progress?** (RecSys 2019),
   [arXiv](https://arxiv.org/abs/1907.06902) — reproducible baseline discipline.

Music-specific (two papers):

5. Kang & McAuley, **Self-Attentive Sequential Recommendation** (ICDM 2018),
   [arXiv](https://arxiv.org/abs/1808.09781) — optional sequence-model stretch and temporal protocol.
6. Schedl, **The LFM-1b Dataset for Music Retrieval and Recommendation**
   (ICMR 2016), [author PDF](https://www.cp.jku.at/people/schedl/Research/Publications/pdf/schedl_icmr_2016.pdf) — music event representation and evaluation caveats, not required data.

## Coding agents versus independent thinking

Coding agents can scaffold loaders, metrics and adapters. The viva examines
temporal leakage, short/long-term formulation, identity errors, fallback
behaviour and whether the evidence—not a fashionable model name—supports the
conclusion.

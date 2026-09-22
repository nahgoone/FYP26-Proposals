# WP9 · Temporal, Conflict-Aware Preference Memory

[简体中文](README-zh.md) | **English**

> Unfamiliar term? Terms shared across the proposals are defined in the [shared glossary](../README.md#glossary).

| | |
|---|---|
| **Team size** | 3 students |
| **Difficulty** | challenging (●●●●○) |
| **Validated domains** | standalone restaurant and movie recommendation |
| **Headline evidence** | mutation/lifecycle correctness, retrieval NDCG@5, stale-memory and constraint-violation rates |

## Background and why choose this project

A useful recommender should remember that a user avoids peanuts, recently
changed budget, or no longer enjoys horror. A careless memory system does the
opposite: it stores guesses as facts, lets stale preferences override the
current request, and makes forgotten information reappear. This project turns
those product risks into a precise engineering and evaluation problem.

Students will build a small but complete memory subsystem: typed extraction,
human confirmation, temporal storage, conflict resolution, retrieval, UI and
chronological evaluation. The work develops skills in database and API design,
information retrieval, privacy-aware product design, LLM evaluation and safe
integration. The result is useful beyond recommendation systems: the same
ideas apply to assistants, customer-support agents and any long-running agent
that personalises its behaviour.

MetaRec already stores a cross-session profile and uses it during some
recommendation flows. That implementation is the required legacy baseline, not something students must rediscover. System tracing and baseline reproduction
are explicitly counted as project work.

## Research question and project boundary

Can a confirmed, temporal and query-aware memory layer improve relevant
preference retrieval without increasing stale-memory activation or overriding
the user's current constraints?

The required experiment covers authenticated, English, standalone restaurant
and movie requests. Schemas must be domain-extensible, but itinerary planning,
other domains, silent memory writes, model fine-tuning and a general-purpose
vector database are out of scope. The existing profile API and legacy memory
path remain available throughout the project.

## What the papers do—and do not—provide

- **LaMP is the most directly transferable method.** Query-aware profile
  retrieval and controlled personalisation baselines motivate the retriever.
  LaMP is not a mutable conversational fact store and does not specify
  correction or deletion.
- **MemGPT is partial architectural inspiration.** Bounded working context,
  tiered memory and pagination are useful ideas. Autonomous model writes are
  not adopted: every durable write here requires explicit user approval.
- **LoCoMo is benchmark inspiration, not the proposed algorithm.** Its
  chronological, temporal, multi-hop and adversarial cases guide replay and
  provenance labels. It does not solve MetaRec's conflict policy.
- **LongMemEval complements LoCoMo.** It motivates separate measurement of
  extraction/update, indexing/retrieval, reading and abstention.

Simply installing MemGPT or reporting LoCoMo question-answering accuracy does
not satisfy this proposal.

## Required system baseline

First trace the path from conversation storage to structured preferences,
`metadata.profile_memory`, `taste_persona`, recommendation-context fusion and
the two target graphs. Almost all of the legacy behaviour you have to reproduce
lives in one file, `profile_model.py`, so start there:

| Legacy step | Function |
|---|---|
| Turn confirmed preferences into memory entries | `profile_memory_entries_from_preferences(...)` — note its default `source="confirmed_recommendation"` |
| Merge new entries into stored ones under a cap | `merge_profile_memory_entries(...)`, `PROFILE_MEMORY_MAX_ENTRIES` |
| Compress entries into the persona sentence | `summarize_profile_memory(...)`, `TASTE_PERSONA_MAX_WORDS` |
| Read the persona back out | `taste_persona_of(...)` |
| Commit both at the profile boundary | `apply_profile_memory_from_preferences(...)`, called from `main.py` |
| Render the block the recommender actually sees | `build_recommender_profile_block(profile, domain)` |

The injection point into the prompt is in `llm_service.get_system_prompt`, where
`taste_persona` is interpolated into a `profile_context` string alongside
demographics, constraints and domain preferences. Read that string before you
design `rendered_memory_block` — B1 is *prose in a prompt*, which is exactly why
your v2 arm has to offer a typed `preference_patch` as well, and why a fair
comparison cannot simply diff two text blobs.

Reproduce three systems on identical frozen requests:

| ID | System |
|---|---|
| **B0 — cold** | No durable memory is read or injected. Current-request constraints still apply. |
| **B1 — legacy** | The unmodified current `profile_memory`, generated `taste_persona` and current domain-preference injection. |
| **M2 — v2** | The proposed confirmed fact store and query-aware retriever. Legacy auto-memory/persona injection is disabled in this arm. |

All arms use the same recommendation model, prompt, provider candidate
snapshots, seed where supported and post-processing. A read-only adapter may
expose legacy entries as deterministic `legacy_fact_id` values; it must not
rewrite legacy data or pretend unmappable persona prose is a fact.

## Memory lifecycle policy

Durable v2 memory changes only after an authenticated user confirms a bounded
proposal produced by: (1) an explicit remember, correct/update or forget
command; (2) a visible **Save memory suggestions** action after a standalone
result; or (3) a create/edit/delete action in the memory UI.

The extractor returns `ADD`, `UPDATE`, `DELETE` or `NOOP`. Update/delete target
a stable fact ID. Unknown, implicit, contradictory or insufficiently evidenced
requests abstain through `NOOP`; an ordinary query or generated summary never
writes memory. Confirmation is idempotent and uses optimistic version checking.

Predicates come from a versioned allow-list. Each declares single/multi-value
cardinality and its JSON value schema. Explicit correction supersedes
conflicting active facts; explicit deletion wins over older observations;
validity windows determine activity at `as_of`. Superseded facts remain
auditable but cannot be retrieved.

Each fact stores stable `fact_id`, authenticated owner, domain, predicate,
typed value, normalised text, polarity, validity interval, status, confidence,
source type, source conversation/message IDs, bounded evidence, conflict/
supersession relation, timestamps and schema/policy versions. Every mutation
appends a minimal audit event.

Deletion removes value/evidence from active rows, indexes, caches and derived
context. An opaque tombstone may keep only IDs and deletion metadata needed to
prevent replay resurrection. Deleting the sole source conversation also purges
copied evidence and indexes; only a separately reconfirmed fact may retain its
value with `user_reconfirmed` provenance.

## Complete input and output contracts

Unknown fields are rejected. Timestamps are RFC 3339 UTC, IDs are opaque,
`schema_version` is required, and `user_id` comes from the authenticated server
session—never from request JSON.

### A. Proposal input — `MemoryProposalRequestV1`

| Field | Type and rule |
|---|---|
| `schema_version` | constant `memory-proposal-request.v1` |
| `request_id` | unique idempotency/correlation ID |
| `conversation_id` | owned standalone conversation |
| `message_ids` | non-empty ordered, owned, bounded source-message IDs |
| `domain` | `restaurant` or `movie` |
| `source_text` | bounded text represented by `message_ids`; verified server-side |
| `trigger` | `explicit_command`, `save_suggestions`, or `profile_ui` |
| `as_of` | extraction reference time |

### B. Proposal output — `MemoryMutationProposalV1`

| Field | Type and rule |
|---|---|
| `schema_version` | constant `memory-mutation-proposal.v1` |
| `proposal_id` | stable proposal ID |
| `operation` | `ADD`, `UPDATE`, `DELETE`, or `NOOP` |
| `target_fact_id` | required for update/delete; absent otherwise |
| `domain`, `predicate` | validated domain and allow-listed predicate |
| `value_json` | typed value; absent for delete/no-op |
| `normalized_text` | canonical display/retrieval form; absent for delete/no-op |
| `polarity` | `prefer`, `avoid`, or `require`; absent for delete/no-op |
| `valid_from`, `valid_to` | proposed validity interval; end may be null |
| `evidence_excerpt` | bounded verbatim evidence from approved source messages |
| `source_message_ids` | subset of input IDs |
| `confidence` | calibrated `[0,1]`; never substitutes for confirmation |
| `abstain_reason` | required for `NOOP`, otherwise null |

### C. Confirmation input — `ConfirmedMemoryMutationV1`

| Field | Type and rule |
|---|---|
| `schema_version` | constant `confirmed-memory-mutation.v1` |
| `proposal_id` | one unexpired owner-authorised proposal |
| `edited_fields` | optional allow-listed corrections to value, polarity or validity |
| `idempotency_key` | unique logical confirmation key |
| `expected_profile_version` | optimistic-lock version shown to the user |

### D. Mutation output — `MemoryMutationResultV1`

| Field | Type and rule |
|---|---|
| `schema_version` | constant `memory-mutation-result.v1` |
| `proposal_id` | echoed proposal ID |
| `status` | `created`, `updated`, `deleted`, `noop`, or `conflict` |
| `fact` | resulting fact for create/update; null otherwise |
| `superseded_fact_ids` | ordered IDs made inactive |
| `audit_event_id` | append-only event ID; null only for `noop` |
| `profile_version` | committed version or current version on conflict |

### E. Retrieval input — `MemoryQueryV1`

| Field | Type and rule |
|---|---|
| `schema_version` | constant `memory-query.v1` |
| `request_id` | current recommendation request ID |
| `domain` | `restaurant` or `movie` |
| `query_text` | current user request |
| `current_preferences` | parsed current-turn soft preferences |
| `current_constraints` | parsed current-turn hard constraints |
| `as_of` | temporal visibility boundary |
| `top_k` | positive bounded fact count |
| `token_budget` | maximum rendered-memory tokens |
| `mode` | `off`, `legacy`, or `v2`; server-selected arm |

### F. Retrieval output — `MemoryContextV1`

| Field | Type and rule |
|---|---|
| `schema_version` | constant `memory-context.v1` |
| `request_id`, `domain`, `mode` | exact input identifiers |
| `facts` | ordered active facts with IDs, values, validity, sources, and lexical/semantic/recency/confidence/final scores |
| `preference_patch` | typed object accepted by the existing domain graph; only retrieved active facts |
| `rendered_memory_block` | bounded deterministic text derived only from `facts`; otherwise empty |
| `excluded` | fact IDs plus `expired`, `superseded`, `deleted`, `wrong_domain`, `conflict`, `irrelevant`, or `budget` reason |
| `token_count` | tokens in the rendered block under the pinned tokenizer |
| `schema_version_used`, `policy_version`, `retriever_version` | reproducibility metadata |

Restaurant consumes both patch and grounded block. Movie consumes the typed
patch and never parses prose. Memory failure returns an empty valid context and
recommendation continues with B0 behaviour.

## Fusion and integration contract

The only permitted precedence is:

`manual profile/defaults` **<** `retrieved v2 preference_patch` **<**
`explicit current-request preferences and constraints`.

Hard filters run after fusion and before ranking. Memory can strengthen but
never relax the current request. Output fields must be accepted by the existing
restaurant/movie preference schema or be dropped with a warning; untyped
fields never leak into graph state.

Add owner-authorised endpoints for proposal, confirmation, fact list/update/
delete and query/preview. Existing profile GET/PUT continues transactionally,
preserves unknown/reserved metadata, and cannot mutate or resurrect v2 rows.
A request switch selects `off|legacy|v2`; production stays legacy until
acceptance, and itinerary execution forces v2 mutation and retrieval off.

## Deliverables

1. **D0 — Interim Report.** Mandatory system understanding: call/data-flow
   map, B0/B1 reproduction, at least eight measured failure examples, frozen
   schemas/predicate catalogue/evaluation plan and privacy/deletion threat
   model. A migration, in-memory retriever or confirmation mock is optional and
   cannot replace missing system understanding.
2. **D1 — Proposal and confirmation.** Typed extractor, abstention,
   source/owner validation, confirmation/edit/reject UI and fixtures.
3. **D2 — Versioned fact repository.** CRUD, validity, supersession,
   optimistic concurrency, audit, idempotency, deletion and migrations.
4. **D3 — Query-aware retriever.** Lexical + structured + time + confidence
   scoring is required; embeddings are stretch. Expose scores and exclusions.
5. **D4 — Adapters and controls.** Restaurant/movie adapters, deterministic
   block, fusion tests, feature flag, request disable and legacy preservation.
6. **D5 — Memory-management UI.** Inspect source/time/status/history and
   create, correct, expire or delete individual facts.
7. **D6 — Replay corpus and evaluator.** Synthetic personas, pooled qrels,
   one-command report, per-case artifacts and confidence intervals.

## Work allocation

| Owner | Primary responsibility | Shared responsibility |
|---|---|---|
| **Student A** | extractor, annotation guide, confirmation and management UI | contract reviews and qrel annotation |
| **Student B** | repository, conflict policy, audit, migrations and deletion | lifecycle fixtures and privacy tests |
| **Student C** | retriever, adapters, replay runner and statistics | baseline reproduction and integration |

All three must understand and defend the end-to-end contract.

## Evaluation interface

The evaluator consumes chronological JSONL; one row is one event:

```json
{"persona_id":"p01","seq":7,"timestamp":"2026-02-03T10:00:00Z","event_type":"correct","text":"I no longer like horror; prefer comedy","expected_operation":"UPDATE","expected_active_facts":["genre:comedy"],"relevant_fact_ids":[]}
```

`event_type` is `message`, `confirm`, `correct`, `forget` or `query`. Query rows
also contain `current_constraints`; mutation rows may contain
`expected_operation` and `expected_active_facts`; retrieval rows contain judged
`relevant_fact_ids`.

```text
python -m eval.memory_replay --fixture eval/fixtures/memory_v1.jsonl \
  --systems cold legacy v2 --out artifacts/memory-eval
```

Per case, write proposals, active facts, retrieved/injected IDs with ranks and
scores, recommendation IDs, latency, tokens and invariant violations. Report:

- operation macro-F1 including `NOOP`, and proposal precision;
- exact active-set/lifecycle accuracy;
- pooled graded NDCG@5 and judged-pool Recall@5 with unjudged rate;
- fact/query false activation and stale activation;
- blinded downstream quality plus hard-constraint violations;
- deletion resurrection, authorisation and idempotency failures; and
- p50/p95 latency, token compliance and persona-cluster bootstrap intervals.

Split by persona and preserve chronology. Pool at least top-10 per retriever,
canonicalise semantically equivalent B1/M2 facts, randomise judgement order and
double-label a shared stratified subset. Synthetic conversations are default;
participant data needs prior ethics/supervisor approval and a retention plan.

## Acceptance evidence

- Operation macro-F1 ≥0.80 and persistable-proposal precision ≥0.85.
- Exact lifecycle accuracy ≥0.90; every authorisation/idempotency fixture passes.
- Every deletion remains absent after cache clear, restart and source replay;
  current hard constraints are never overridden.
- The persona-bootstrap 95% lower bound for M2 NDCG@5 improvement exceeds the
  supervisor-frozen minimum versus the stronger retrieval baseline; 10%
  relative lift is the directional target.
- Fact-level false activation ≤5%; query-level rate and CI are reported.
- p95 retrieval ≤75 ms for 1,000 facts on declared hardware; budgets always hold.
- Downstream quality is non-inferior to B1 under a pre-frozen margin, point
  estimate improves, and constraint violations do not increase.

Freeze targets after a pilot and before opening the locked test. A careful null
result is valid research; changing labels or thresholds afterwards is not.

## Coding agents versus independent thinking

Coding agents can scaffold schemas, CRUD endpoints, migrations, UI forms and
fixtures. The viva focuses on what is safe to remember, conflict policy,
deletion evidence, qrel fairness and stage-level failure attribution.

## Reading list

| Reference | Role in this project |
|---|---|
| Salemi et al., **LaMP** (2023), [`papers/lamp.pdf`](papers/lamp.pdf), [arXiv](https://arxiv.org/abs/2304.11406) | Primary transferable retrieval method; not a mutable store. |
| Packer et al., **MemGPT** (2023), [`papers/memgpt.pdf`](papers/memgpt.pdf), [arXiv](https://arxiv.org/abs/2310.08560) | Bounded/tiered memory architecture inspiration only. |
| Maharana et al., **LoCoMo** (ACL 2024), [`papers/locomo.pdf`](papers/locomo.pdf), [ACL](https://aclanthology.org/2024.acl-long.747/) | Chronological and adversarial benchmark inspiration. |
| Wu et al., **LongMemEval** (ICLR 2025), [OpenReview](https://openreview.net/forum?id=pZiyCaVuti) | Stage-separated update, retrieval, reading and abstention evaluation. |

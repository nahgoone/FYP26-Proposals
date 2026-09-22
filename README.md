# MetaRec · Final Year Project Proposals (AY 2026/27)

[简体中文](README-zh.md) | **English**

This collection contains ten focused engineering-research proposals built around
MetaRec. Every project has a clear integration
point in the existing system, and each non-POI recommendation domain is an
independently assessable one-person project.

The briefs are designed to be attractive as learning projects as well as useful
to MetaRec: students can practise reliable AI systems, data engineering,
observability, memory, information retrieval or recommender-system evaluation,
and finish with a demonstrable component rather than an isolated notebook.

## Proposal overview

| ID | Project | People | Main learning outcome |
|---|---|:---:|---|
| [WP0](WP0-podcast-recommendation/README.md) | Podcast Recommendation as a New Domain | 1 | end-to-end domain extension, provider fusion, identity and ranking |
| [WP1](%5Btaken%5D%20WP1-music-recommendation/README.md) | Session-aware Music Recommendation | 1 | sequential recommendation and short-/long-term preference fusion |
| [WP2](%5Btaken%5D%20WP2-movie-recommendation/README.md) | Cold-start Hybrid Movie/TV Recommendation | 1 | collaborative/content hybrid ranking and cold-start evaluation |
| [WP3](%5Btaken%5D%20WP3-book-recommendation/README.md) | Cold-start and Diverse Book Recommendation | 1 | identity, hybrid ranking and accuracy-diversity trade-offs |
| [WP4](%5Btaken%5D%20WP4-product-recommendation/README.md) | Constraint-aware Product Recommendation | 1 | complex-query ranking, hard constraints and explainability |
| [WP5](%5Btaken%5D%20WP5-llm-service-management/README.md) | Multi-provider LLM Service Management Layer | 2 | provider adaptation, budgets, structured-output validation, bounded retry and usage accounting |
| [WP6](%5Btaken%5D%20WP6-local-poi-mcp/README.md) | Local POI Memory and MCP Retrieval Server | 2 | database design, cross-run identity, transactional ingestion, MCP and local retrieval |
| [WP7](WP7-entity-resolution/README.md) | Availability-aware POI Retrieval and Entity Resolution | 2 | provider health, pre-LLM tool scoping, within-run normalization and real-API evaluation |
| [WP8](%5Btaken%5D%20WP8-langgraph-debug-arena/README.md) | LangGraph Recommendation Trace in Debug Arena | 2 | event instrumentation, nested graph traces, redaction and interactive debugging |
| [WP9](WP9-preference-memory/README.md) | Confirmed, Temporal Preference Memory | 3 | fact lifecycle, conflict/forget semantics, query-aware retrieval and recommendation evaluation |

**Total planned capacity:** 16 students. Each folder contains a standalone
English proposal and a separate Simplified Chinese version. Folders whose name
starts with `[taken]` have already been chosen by a student team. Terms used
across the proposals are defined in the [Glossary](#glossary) at the end.

## Shared integration contracts and ownership

```text
online POI tools -> WP7 health/scope + batch normalization
                                  |
                                  v  POIObservationBatchV1
                        WP6 persistent POI store -> MCP local POI search

all LLM call sites -> WP5 request/result manager -> WP8 observes sanitized events

generic domain tools -> existing normalize/dedup baseline -> WP1/WP2/WP3/WP4 ranker seam

confirmed user facts -> WP9 retrieval -> structured preference patch + rendered context
```

The arrows are versioned interfaces, not cross-team schedule dependencies. Every consumer must ship a fixture producer or adapter so it can
be developed and assessed independently.

- **WP5 owns** LLM provider/model routing, attempt budgets, cost decisions,
  structured-response validation and exactly-once usage records. It receives
  WP7's complete base catalog and owns only a provider-specific, monotonically
  smaller `LLMToolProjectionV1`; that projection is the exact set sent to the
  LLM and checked again at dispatch.
- **WP7 owns** provider health overlays and the maximum eligible tool catalog
  before LLM-specific capability projection. WP5 cannot restore anything WP7
  excluded. WP7's `POIObservationBatchV1` is stateless output and does not
  create cross-run canonical IDs.
- **WP6 owns** cross-run POI upsert, stable local identity, source retention,
  merge audit and MCP retrieval. WP7-provided links are hints, not database truth.
- **WP8 owns** observation and presentation only. Instrumentation must not execute
  a graph, tool or LLM call twice and must not alter recommendation output.
- **WP9 owns** preference-fact confirmation, update/delete audit and retrieval.
  Current-request constraints always override remembered preferences.
- **WP1–WP4 own** only their domain-specific ranker/data/evaluator. The shared
  feature-flagged ranker hook is after existing normalization/de-duplication and
  before top-k selection. With the flag off, the current generic output is the
  baseline and remains unchanged.

## Start here: where these seams actually are

You do **not** have to reverse-engineer the whole backend before you can start.
Every seam named in the proposals is listed below with the file and symbol that
owns it. Paths are relative to `MetaRec-backend/` unless stated otherwise. Pin
your commit first, then confirm each row yourself — line numbers move, symbol
names rarely do, and confirming them *is* part of the Interim Report.

| What you are looking for | Where it lives |
|---|---|
| Every LLM call the product makes | 16 call expressions total: `llm_service.py` (11, across 9 functions), `internal/debug/router.py` (2), `main.py` `_debug_sdk_chat` (1), `agent/agent_plan.py` (1), `agent/agent_summary.py` (1). Counting these yourself is the first thing to do. |
| Provider clients | `client.py` — `create_sync_client`, `create_async_client`, `create_agent_sync_client`, `create_sync_azure_client` |
| Parameter-compatibility retries and tool-name sanitisation | `llm_compat.py` — `create_chat_completion`, `create_chat_completion_async` |
| Token/cost ledger | `llm_usage.py` — `record_response_usage`; scope opened by `service.py` `_usage_scope` |
| Rolling conversation summary | `conversation_context.py` — `compute_summary_update` returns `SummaryUpdate`; consumed by `service.py` `_apply_conversation_summary` → `llm_service.summarize_conversation` |
| Confirmation message + quick actions | `llm_service.generate_confirmation_payload`, called from `service.py` |
| Tool catalogue | `langgraph_metarec/tool_registry.py` — `ToolSpec`, `ToolRegistry.resolve/dispatch`, `build_default_tool_registry()` (18 tools) |
| Restaurant tool planning | `agent/agent_plan.py` (`SYSTEM_PROMPT` + `TOOLS`), invoked from `graphs/restaurant_graph.py`; post-plan allowlist is `_allowed_tools` |
| Generic candidate gathering | `graphs/generic_graph.py` — `build_generic_domain_graph`, `run_generic_domain_graph`, adapters in `GenericGraphAdapters` |
| Provider record → internal item | `graphs/generic_graph.py` — `normalize_tool_items`, `_item` |
| Dedup / merge / rank (the WP1–WP4 seam) | `graphs/generic_graph.py` — `_same_recommendation`, `_merge_recommendation_items`, `_rank_items`; applied as `state["items"] = _rank_items(items)[:10]` |
| Tool call parameters | `graphs/generic_graph.py` — `_parameters_for_tool` |
| Graph entry points | `graphs/request_orchestrator.py`, `routing_graph.py`, `task_graph.py`, `generic_graph.py`, `restaurant_graph.py` — all run via `await graph.ainvoke(...)` |
| Debug Arena | backend `internal/debug/router.py`; frontend `MetaRec-ui/src/ui/DebugArena.tsx` |
| Profile and legacy memory | `profile_model.py` — `normalize_profile`, `taste_persona_of`, `profile_memory_entries_from_preferences`, `merge_profile_memory_entries`, `summarize_profile_memory`, `apply_profile_memory_from_preferences`, `build_recommender_profile_block` |
| Per-domain preference forms | `preference_specs.py` — `supported_domains()`, `build_domain_form()` |
| Domain detection keywords | `langgraph_metarec/nodes/domain.py` — `DOMAIN_KEYWORDS` (7 domains) |
| Public response models | `main.py` — `RecommendationItemAPI`, `RestaurantAPI` (both `extra="forbid"`); internal shapes are `service.py` `RecommendationItem` and `Restaurant` |
| Result feedback (no item id) | `internal/feedback/router.py` — `FeedbackCreateAPI` |
| **Item-level interactions (the WP1–WP4 history seam)** | `internal/item_interactions/router.py`; store `business_repositories.PostgresItemInteractionRepository` (`list_for_user` is your read path); projection `business_models.to_interaction_v1`; UI `MetaRec-ui/src/ui/ItemInteractionControls.tsx`; tests `tests/test_item_interactions_*.py` |

### Five facts about the current system that surprise people

Read these before you design anything; each one has already caught someone out.

1. **Native tool calling happens in exactly one place.** Only the restaurant
   planner (`agent/agent_plan.py`) passes a real `tools=` argument to the
   Chat Completions API. The generic path does *not*: `propose_gather_action`
   serialises the available tool names into the prompt as JSON and then checks
   the model's answer against a Python list. Any design that assumes
   function-calling everywhere needs a second shape for the prompt-embedded
   path.
2. **Google Maps and Yelp are the same upstream account.** Both go through
   SerpAPI using one `SERPAPI_KEY` (`agent/agent_mcp/agent_google_map.py`,
   `agent/agent_mcp/agent_yelp.py`). They are separate *engines*, not separate
   vendors, and one quota or outage takes out both. Xiaohongshu is genuinely
   separate (TikHub).
3. **`gmap.source_matcher` does nothing.** Its adapter returns
   `{"matches": [], "status": "passthrough"}` and `restaurant_graph._allowed_tools`
   explicitly filters it out. There is **no** restaurant de-duplication today.
   The real merge logic (`_same_recommendation`, `_merge_recommendation_items`)
   lives in `generic_graph.py` and therefore only ever runs for hotel,
   attraction, movie, music, book and product.
4. **The three restaurant tools never report missing credentials.**
   `gmap.search`, `xhs.search` and `yelp.search` are registered without
   `status=_credential_status(...)`, so they stay `"active"` even with no API
   key. The other 15 tools do declare it. Also, `DEFAULT_TOOL_REGISTRY` is built
   once at import, so credential state is frozen at process start and `ToolSpec`
   is `frozen=True`.
5. **The SDK already retries behind your back.** `client.py` sets
   `max_retries` from `LLM_SDK_MAX_RETRIES`, default **2**. One logical call can
   therefore be up to three billed HTTP attempts, and `record_response_usage`
   only ever sees the last one.

## Standard operating procedure: your first two weeks

The workload tables in each proposal tell you *what phase delivers what*. This
section tells you *what to literally do first*, in order. Every team follows the
same steps; only step 6 differs per project. Budget: steps 1–4 in week 1,
steps 5–7 by the end of week 2.

### Step 1 — Pin your commit (day 1)

Clone `Meta-Recommendation`, pick the commit your supervisor names, and write
its hash into your project log. Every claim in your Interim Report ("the code
does X") cites this commit. You rebase deliberately, on your own schedule —
never silently.

### Step 2 — Get the toolchain running (day 1–2)

```bash
cd MetaRec-backend
py -3.10 -m venv .venv                     # 3.10 matches the python:3.10-slim deploy image
.venv/Scripts/python -m pip install -r requirements.txt -r requirements-dev.txt
cd ../MetaRec-ui && npm install
```

Rule: use Python 3.10 for anything you will compare against CI. Timer
resolution on Windows differs between Python versions, so a timing-dependent
bug can reproduce on one version and not on the other.

### Step 3 — Prove the tests pass before you change anything (day 2)

```bash
cd MetaRec-backend && .venv/Scripts/python -m pytest -q -m backend_unit   # needs no DB, no network
cd ../MetaRec-ui && npm test
```

Both suites green on your pinned commit is your baseline evidence. If they are
not green, stop and report it — do not build on a broken base. The
`runtime_contract` suite needs `DATABASE_URL` (Postgres); it is fine to leave
it to CI unless your project touches persistence (WP6, WP9, WP1–WP4 interactions).

### Step 4 — Run the product once (day 2–3)

`docker compose up --build`, open `http://localhost:5173`, and make one request
in a domain your project touches. You cannot design a seam for a flow you have
never seen. No provider keys yet? The request will degrade — watching *how* it
degrades is itself useful reading. Ask for credentials now (see the
supervisor-dependency table below), not the week you need them.

### Step 5 — Trace your path and write it down (week 1–2)

Take your project's row in the code-map table above and read every file on it,
in execution order, taking notes with `file:line` references. This document
becomes the system-map section of your Interim Report, so it is not throwaway
work. Definition of done: a teammate (or your supervisor) can follow your
notes to predict what the code does at each hop without opening the files.

### Step 6 — Reproduce your baseline with one command (week 2)

Each proposal names its baseline (B0, the cold arm, the current Debug Arena,
the current client behaviour). Reduce "reproduce it" to one script you can
rerun: fixed input in, captured output stored under `eval/fixtures/` or your
project's equivalent. First moves per project:

| Project | Your first baseline command targets |
|---|---|
| WP5 | Count physical HTTP attempts vs `record_response_usage` calls for one scripted request (`LLM_SDK_MAX_RETRIES` gap) |
| WP6 | Ingest a batch from your own fixture producer and diff two identical runs (idempotency) |
| WP7 | One `capture`-style run against fixtures; record which tools were advertised vs dispatched |
| WP9 | Same frozen request through B0 (no memory) and B1 (legacy profile) and diff the prompts |
| WP8 | Poll one Debug Arena run and save the raw record; that JSON is what you must not regress |
| WP0 | Run one existing domain end-to-end on fixtures; your podcast flow must produce the same shaped record |
| WP1–WP4 | Freeze one query's candidate list and reproduce `_rank_items`'s exact order offline |

### Step 7 — First integration PR, deliberately tiny (end of week 2)

One additive change behind your feature flag — a schema file, a fixture
producer, a no-op adapter — with a contract test, proving your write access,
flag wiring and review loop all work while the change is still trivially
revertible.

### Working conventions (all teams, all semester)

- **Branches:** `fyp/<project-id>/<topic>`, e.g. `fyp/wp6/ingest-idempotency`.
  Never commit to the working branch you branched from.
- **Feature flags:** `METAREC_*` names as your proposal specifies; missing
  means legacy/off; invalid values fail at startup, never fall through.
- **API changes:** any route/schema change regenerates contracts before the PR:
  `python scripts/export_openapi.py`, then in `MetaRec-ui`
  `npm run contract:gen && npm run contract:check`.
- **Migrations:** additive, one revision per PR, `upgrade`+`downgrade` both
  implemented, verified with `alembic upgrade head` against a scratch DB.
- **Fixtures:** deterministic, network-free, committed next to the tests that
  consume them. A test that hits a live provider does not merge.
- **PRs:** one seam per PR; the description states which proposal deliverable
  it serves and which tests prove it. Every backend test carries
  `backend_unit` or `runtime_contract` — collection fails otherwise.
- **Cadence:** bring to each bi-weekly standup: what merged, what is blocked
  (with the exact error), and the next fortnight's single most important goal.
  "Blocked since last time" with no written error is the one unacceptable state.

### How your work is judged (recap)

The assessment ladder is the same everywhere: (1) Interim Report — system
understanding, reproduced baseline, frozen contracts and evaluation plan;
(2) the Accept table in your proposal — every row is checkable and will be
checked; (3) the viva — you defending the decisions, not the line count.
Thresholds are piloted in Semester 1 and frozen before the locked test; a
well-supported null result passes, a leaked or post-hoc threshold does not.

## Existing-domain baseline decision

The current music, movie, book and product implementations are retained as the
frozen **B0 candidate-generation/normalization baseline**. Deleting them before
the projects start would force four students to rebuild routing, provider and UI
plumbing instead of studying recommendation. A new ranker is merged only behind
a domain feature flag; duplicated legacy ranking code may be removed after the
locked comparison and acceptance review.

The result-level thumbs feedback does not contain an item ID and must not be
presented as user-item collaborative data. The item-level signal the rankers
need is a **shared seam that already ships in MetaRec** (`/api/item-interactions`, table `item_interactions`): one store, one UI control,
one `ItemInteractionV1` projection, consumed identically by WP1–WP4. Students
read it through `item_interaction_repository.list_for_user(...)`; they do not
build a per-domain copy. The store starts empty on day one, so until real
events accumulate the core evaluation still stands on public/frozen data plus
query/profile content fallback — the seam is for the live integration and for
the honest "with real history" slice, not a substitute for a public dataset.

## What you need from the supervisor, and when to ask

Most of these projects are self-contained, but a few genuinely cannot start
without something only the supervisor can hand over. Ask early — in Semester 1
week 1–2, not the week you need it — and record the answer in your Interim
Report. If a request is still pending, say so and keep working on the
fixture-backed path; every proposal is designed so that nothing is blocked
waiting on a credential.

| Project | What only the supervisor can provide | Ask by |
|---|---|---|
| WP5 | Credentials and a written price table for at least two approved live LLM sources, plus a spending cap. Approval of which call sites may take a cheap route, and the frozen non-inferiority margin. | S1 w2 |
| WP6 | Confirmation of the retention/licence position for cached provider fields, since that decides your whole retention matrix. Approval before any local facade is enabled for itinerary requests (v1 answer: no). | S1 w3 |
| WP7 | SerpAPI and TikHub credentials with an explicit call/cost budget for live capture. Sign-off on the pooled-judging plan before you open the locked set. | S1 w2 |
| WP9 | Ethics determination if you want anything other than synthetic personas. Retention plan for any participant data. Frozen minimum effect before the locked test. | S1 w3 |
| WP8 | Confirmation of which redaction policy is acceptable for stored debug events, and administrator access to the Debug Arena. | S1 w4 |
| WP0 | Approval of each podcast provider's terms before you enable it live; a fixture-only adapter needs nothing. | S1 w4 |
| WP1–WP4 | Nothing blocking: the item-level interaction seam is already in your pinned commit. Ask only if you believe `ItemInteractionV1` needs a field you cannot derive from `payload.item`, `result_id` or `task_id` — and expect "no" unless all four domains need it. | — |

Two things the supervisor is **not** going to do for you, so plan around them:

- **Nobody will hand you a clean item-level interaction dataset.** The seam
  exists (`/api/item-interactions`) but its table is empty until real users
  tap Save / Not interested / Played — and the existing `/api/feedback` cannot
  fill the gap: look at `FeedbackCreateAPI` and you will see `result_id`,
  `task_id`, `branch_id`, `conversation_id`, `message_id` and no item ID
  anywhere. Any claim that MetaRec already has user–item collaborative data is
  wrong. Your locked evaluation stands on public data; live history is a
  separately reported slice, never the primary evidence.
- **The itinerary path is off limits and will stay off limits.** It is the
  supervisor's active research. You may read it, observe it through an approved
  seam, and prove you did not regress it. You may not edit the solver
  objectives, the retrieval loop, ETA/sanity logic or the itinerary task
  pipeline. Design your feature flag so that "itinerary request" is a
  first-class off switch from day one rather than something you retrofit.

## Interim Report rule for every proposal

The Interim Report is a required, graded deliverable and **system understanding
is part of the workload**. Every team must:

1. trace the relevant path in the pinned MetaRec commit and identify its exact
   integration seams and protected boundaries;
2. reproduce the existing or cold baseline with frozen, network-free fixtures;
3. freeze versioned input/output schemas, evaluation split/metrics, failure
   cases, data/ethics decisions and the Semester 2 risk plan; and
4. explain the design choices in student-authored diagrams or examples.

A preliminary implementation—such as one adapter, migration, baseline, event
collector or UI mock—is welcome but **optional at Interim**. It cannot replace
the required system analysis, and absence of a production feature at midpoint
does not by itself make the report incomplete.

## Ground rules for all projects

### Protected scope

The itinerary planner is the supervisor's active research path. Student PRs may
not edit itinerary solver objectives, retrieval loops, ETA/sanity logic or the
itinerary task pipeline. A proposal may observe a shared execution-context seam
or verify itinerary non-regression, but may not implement that seam by changing
the protected pipeline.

### Required engineering evidence

Every project ships:

1. versioned schemas and deterministic, network-free contract tests;
2. a one-command offline evaluator with per-case output, aggregate metrics,
   versions, latency/cost and a reproducible environment description;
3. a feature flag and rollback path for shared runtime changes;
4. an opt-in, bounded live smoke test where a real service is relevant; and
5. a data sheet covering provenance/licence, consent or ethics determination,
   minimization, access, retention, deletion and locked-test custody.

Provider volatility is never a CI dependency. Live retrieval without a judged
relevant set may report completion, schema-valid and non-empty rates, but must
not call those measurements “recall.” LLM judging may be a secondary analysis,
not the only primary ground truth.

### Merge and evaluation discipline

- Shared changes use assigned seams, additive/versioned migrations and a
  recorded feature-flag matrix. Formal experiments enable one intervention at
  a time before any combined ablation.
- Numerical improvement thresholds are piloted in Semester 1 and frozen before
  the locked test is opened. A well-supported null result is acceptable; unsafe
  contracts, leakage or irreproducible evaluation are not.
- Coding agents may assist implementation. The viva evaluates the student's
  understanding of contracts, model/baseline choices, data, experimental design,
  risks and failure analysis rather than code volume.

**Planning assumption:** two 13-week semesters at roughly ten focused hours per
student per week. Each proposal contains its own person-by-person workload plan.

## Glossary

Every proposal uses the terms below without re-defining them. If a term you
meet is not here and not defined in your own proposal, ask at the next standup
and it will be added.

### Project process and experiment design

| Term | Meaning in these proposals |
|---|---|
| Seam | An existing integration point in MetaRec (a function call, an adapter field, a table) where your component plugs in without rewriting the code around it. |
| Feature flag | A `METAREC_*` environment variable that switches your code on. Off or missing means the old behaviour, byte for byte. |
| Fixture / replay | Input captured once, frozen to a file and reused so tests never touch the network. Replay means re-running the system on those frozen inputs. |
| Pin a commit | Record the exact MetaRec commit hash you study, so every "the code does X" claim can be checked later. |
| Arm | One system configuration in a comparison experiment. |
| B0, B1, M2 | Arm IDs. **B** is a baseline and **M** is your proposed method. The number counts across the whole table, so there is no M1 because index 1 is already B1. B0 is always the unchanged current system. |
| Development set / locked test | You tune everything on development data. The locked test set is frozen early, kept unopened and scored once at the end. |
| Leakage | Any way information from the locked test (or from the future, in a time-ordered split) reaches training or tuning. It invalidates the result. |
| Pilot-frozen threshold, minimum effect | In Semester 1 you run a small pilot and propose a numeric target. The supervisor then fixes it in writing before the locked test is opened, so the pass bar cannot move after results are seen. |
| Directional target | The improvement you aim for. Missing it does not fail the project by itself. |
| Non-inferiority margin | The largest drop against a baseline that still counts as "not worse", fixed in advance. It is used when the aim is cheaper, faster or safer rather than better. |
| Null result | Your method does not beat the baseline by the frozen margin. It passes when the experiment is sound and honestly reported. |
| Ablation | Removing or disabling one component at a time to measure what it contributes. |
| Bootstrap confidence interval | Resample the evaluation units with replacement many times and read the spread of the metric. "Bootstrap by user" (or persona, query) means you resample whole users, because rows from one user are not independent. |
| CI | Two meanings. Next to a metric or a statistic it means confidence interval; in the context of tests and PRs it means continuous integration, the automatic test run on every PR. |
| Stretch | Optional work beyond the core scope. It is not needed to pass. |
| Data sheet | A short document covering where the data came from, its licence, consent, retention and deletion (after Gebru et al., *Datasheets for Datasets*). |
| Interim Report, viva | The graded midpoint report at the end of Semester 1, and the final oral examination. |

### Ranking and retrieval metrics

| Term | Meaning |
|---|---|
| Recall@K, Precision@K | Share of relevant items that appear in the top K, and share of the top K that are relevant. |
| NDCG@K | Normalized Discounted Cumulative Gain. It rewards relevant items more when they are ranked higher and supports graded labels (0/1/2). 1.0 is a perfect order. |
| MRR@K | Mean Reciprocal Rank: the average of 1/(rank of the first relevant item). |
| Pooled judging, judged pool | You cannot label a whole catalogue, so you pool the top results of every compared system and label only that pool. Recall is then measured against the pool, not against the real world. |
| Blinded 0/1/2 labels | Annotators grade each pooled item (0 not relevant, 1 partly, 2 relevant) without knowing which system produced it. |
| Qrels | "Query relevance judgements": the file of those labels. |
| Unjudged rate | Share of a system's top K that has no label in the pool. |
| Stratified | The query set deliberately covers every important slice (topic, language, popular/rare…) in fixed proportions. |
| Head / tail | Popular items versus the long tail of rarely consumed items. |
| Coverage, novelty, intra-list diversity | Share of the catalogue that ever gets recommended; how unpopular (unexpected) the recommended items are; how different the items within one list are from each other. |
| Macro-F1 | F1 computed per class and then averaged, so rare classes count equally. |
| p50 / p95 latency | Median and 95th-percentile response time. |

### Recommender methods

| Term | Meaning |
|---|---|
| Candidate generation vs ranking | First fetch a broad candidate set cheaply, then order it carefully. The WP1–WP4 ranker seam is the second stage. |
| Cold start | A user or item with little or no interaction history. |
| Implicit feedback | Behaviour such as saves or plays, as opposed to explicit ratings. |
| BM25 | A classic keyword-matching relevance score used by search engines. |
| MostPopular | Recommend the most-interacted items to everyone. It is a surprisingly strong baseline. |
| ItemKNN | Recommend items similar to the ones a user interacted with, where similarity comes from co-interaction. |
| EASE | Steck's "Embarrassingly Shallow Autoencoder": a closed-form linear item-item model and a strong sparse baseline. |
| BPR | Bayesian Personalized Ranking: learns from implicit feedback by ranking seen items above unseen ones. |
| SASRec, LightGCN | A self-attention next-item model and a graph-based collaborative filtering model. Both are covered in the relevant reading lists. |
| MMR, xQuAD | Re-ranking methods that trade relevance against diversity by penalising items too similar to those already chosen. |
| Calibrated popularity | A popularity score rescaled (for example log and min-max on development data) so it can be combined with other score components. |
| Fold-in | Computing a new user's vector from their interactions against an already trained model, without retraining. |
| Leave-last-out | Hold out each user's last interaction (or last two) as the test target. |

### Entity resolution

| Term | Meaning |
|---|---|
| Entity resolution | Deciding which records from different sources describe the same real thing. |
| Blocking, blocker recall | A cheap first filter that picks which record pairs are worth comparing, and the share of true matches that survive it. |
| Pairwise precision / recall / F1 | Metrics over record pairs predicted to match. |
| B³ (B-cubed) | Cluster-level precision/recall computed per record. It exposes over-merges that pairwise scores hide. |
| Over-merge, under-merge | Joining two different real entities, and failing to join two records of the same entity. |
| Entity-disjoint split | No real entity has records in both the development and the test set. |
| Canonical record, provenance | The merged record for one entity, and the record of which source each field came from. |

### Reliability and systems

| Term | Meaning |
|---|---|
| POI | Point of interest: a place such as a restaurant, hotel or attraction. |
| MCP | Model Context Protocol, an open standard for exposing tools and data to LLM clients. |
| Provider | An external API that supplies data (SerpAPI, TikHub, TMDB…) or an LLM vendor. |
| Advertise, dispatch | Show a tool to the LLM as available, and actually execute a tool call. |
| Allowlist | An explicit list of what is permitted; anything not on it is refused. |
| Fail closed | On error or doubt, fall back to the safe default (refuse, or use the baseline) rather than proceeding. |
| Probe (active / passive) | A cheap readiness call made on purpose, versus evidence taken from real calls. |
| TTL | Time to live: how long a cached value is trusted. |
| Circuit breaker, half-open | A pattern that stops calling a failing service. After a pause it lets a few trial calls through ("half-open") and only reopens traffic if they succeed. |
| Hysteresis, flapping | Requiring several consecutive results before changing state, so the state does not flip back and forth ("flapping") on noise. |
| Jitter, thundering herd | Randomising refresh times so many clients do not all hit a service at the same moment. |
| Blast radius, kill switch | How much breaks when one thing fails, and a switch that turns a feature off immediately. |
| Idempotency key | A client-chosen ID that makes a repeated request return the first result instead of acting twice. |
| Optimistic locking | Each update carries the version it read. If someone else changed the row since, the update is rejected. |
| Tombstone | A minimal marker kept after deletion so a replayed old event cannot bring the deleted data back. |
| Partial unique index | A database uniqueness rule that applies only to rows matching a condition, such as active rows. |
| Monotonic clock | A clock that never jumps backwards (`time.perf_counter`, `time.monotonic`). It is used for durations, not for wall time. |
| ULID | A sortable unique ID; example values in the proposals start with `01J`. |
| WAL | SQLite's write-ahead-log mode, which allows concurrent readers while one writer commits. |
| Facade | A thin adapter that exposes one system through another's interface, for example a `local.*` tool that looks like a normal MetaRec tool. |
| Fake clock, spy | Test doubles: a clock the test controls, and a wrapper that records calls so the test can assert on them. |
| PII | Personally identifiable information. |
| RFC 3339, BCP-47 | The standard timestamp format (`2026-08-20T10:00:00Z`) and the standard language-tag format (`en`, `zh-Hans`). |

### MetaRec internal names

| Term | Meaning |
|---|---|
| Generic graph | `generic_graph.py`, the shared LangGraph pipeline for hotel, attraction, movie, music, book and product. Restaurant has its own graph. |
| Seed pass | The generic graph's first gathering round, which calls every active tool for the domain. |
| Gather reasoner | An optional LLM step that runs only when the seed pass returns too few candidates and proposes one more tool call. |
| Domain lock | The orchestrator field that pins a conversation to one domain. |
| Fused preferences | The request's preferences after the stored profile's slice for that domain has been merged in. The current request always wins. |
| Health overlay | WP7's per-request view of provider health, laid over the fixed tool registry without changing it. |
| Debug Arena | MetaRec's internal admin page for creating and inspecting debug runs. |
| `RecommendationItemInternal` | The proposals' name for `service.py`'s `RecommendationItem`. The public `RecommendationItemAPI` has the same fields minus `raw`. |
| Itinerary path | The multi-stop trip planner. It is the supervisor's research code and is off limits to every project. |

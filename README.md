# MetaRec · Final Year Project Proposals (AY 2026/27)

[简体中文](README-zh.md) | **English**

This collection contains ten focused engineering-research proposals built around
MetaRec. The revision consolidates overlapping runtime work, retains only topics
with a clear integration seam, and turns each non-POI recommendation domain into
an independently assessable one-person project.

The briefs are designed to be attractive as learning projects as well as useful
to MetaRec: students can practise reliable AI systems, data engineering,
observability, memory, information retrieval or recommender-system evaluation,
and finish with a demonstrable component rather than an isolated notebook.

## Proposal overview

| ID | Project | People | Main learning outcome |
|---|---|:---:|---|
| [P1](P1-llm-service-management/README.md) | Multi-provider LLM Service Management Layer | 2 | provider adaptation, budgets, structured-output validation, bounded retry and usage accounting |
| [P3](P3-local-poi-mcp/README.md) | Local POI Memory and MCP Retrieval Server | 3 | database design, cross-run identity, transactional ingestion, MCP and local retrieval |
| [P4](P4-entity-resolution/README.md) | Availability-aware POI Retrieval and Entity Resolution | 2 | provider health, pre-LLM tool scoping, within-run normalization and real-API evaluation |
| [P6](P6-preference-memory/README.md) | Confirmed, Temporal Preference Memory | 3 | fact lifecycle, conflict/forget semantics, query-aware retrieval and recommendation evaluation |
| [P8](P8-langgraph-debug-arena/README.md) | LangGraph Recommendation Trace in Debug Arena | 2 | event instrumentation, nested graph traces, redaction and interactive debugging |
| [P9](P9-podcast-recommendation/README.md) | Podcast Recommendation as a New Domain | 1 | end-to-end domain extension, provider fusion, identity and ranking |
| [D1](D1-music-recommendation/README.md) | Session-aware Music Recommendation | 1 | sequential recommendation and short-/long-term preference fusion |
| [D2](D2-movie-recommendation/README.md) | Cold-start Hybrid Movie/TV Recommendation | 1 | collaborative/content hybrid ranking and cold-start evaluation |
| [D3](D3-book-recommendation/README.md) | Cold-start and Diverse Book Recommendation | 1 | identity, hybrid ranking and accuracy-diversity trade-offs |
| [D4](D4-product-recommendation/README.md) | Constraint-aware Product Recommendation | 1 | complex-query ranking, hard constraints and explainability |

**Total planned capacity:** 17 students. Each folder contains a standalone
English proposal and a separate Simplified Chinese version.

## What changed

- Former P1 and P10, plus the reusable fixture/replay portion of P2, are now one
  two-person LLM management project. The former general quality-harness project
  is no longer a separate student dependency.
- P4 now owns online POI provider health, dynamic tool visibility and single-run
  normalization/entity resolution. It does not own a persistent database.
- P3 is a new three-person project and exclusively owns permitted cross-run POI
  persistence, de-duplication, provenance and the local MCP search service.
- P6 remains a three-person project, but its papers now have explicit roles:
  LaMP contributes retrieval ideas, MemGPT only bounded-memory architecture
  ideas, and LoCoMo evaluation/data-construction ideas. The project does not
  claim that all three are directly deployable methods.
- P8 now captures and visualizes real LangGraph recommendation-chain events in
  the existing Debug Arena rather than building a generic trace viewer.
- Podcast remains the additional domain extension. The four already executable
  non-POI domains—music, movie/TV, book and product—are split into one-person
  recommender projects.
- Former P3, P5 and P7 topics are retired. Superseded directories are removed
  after useful papers are preserved in their successor projects.

## Shared integration contracts and ownership

```text
online POI tools -> P4 health/scope + batch normalization
                                  |
                                  v  POIObservationBatchV1
                        P3 persistent POI store -> MCP local POI search

all LLM call sites -> P1 request/result manager -> P8 observes sanitized events

generic domain tools -> existing normalize/dedup baseline -> D1/D2/D3/D4 ranker seam

confirmed user facts -> P6 retrieval -> structured preference patch + rendered context
```

The arrows are versioned interfaces, not semester-to-semester blocking
dependencies. Every consumer must ship a fixture producer or adapter so it can
be developed and assessed independently.

- **P1 owns** LLM provider/model routing, attempt budgets, cost decisions,
  structured-response validation and exactly-once usage records. It receives
  P4's complete base catalog and owns only a provider-specific, monotonically
  smaller `LLMToolProjectionV1`; that projection is the exact set sent to the
  LLM and checked again at dispatch.
- **P4 owns** provider health overlays and the maximum eligible tool catalog
  before LLM-specific capability projection. P1 cannot restore anything P4
  excluded. P4's `POIObservationBatchV1` is stateless output and does not
  create cross-run canonical IDs.
- **P3 owns** cross-run POI upsert, stable local identity, source retention,
  merge audit and MCP retrieval. P4-provided links are hints, not database truth.
- **P8 owns** observation and presentation only. Instrumentation must not execute
  a graph, tool or LLM call twice and must not alter recommendation output.
- **P6 owns** preference-fact confirmation, update/delete audit and retrieval.
  Current-request constraints always override remembered preferences.
- **D1–D4 own** only their domain-specific ranker/data/evaluator. The shared
  feature-flagged ranker hook is after existing normalization/de-duplication and
  before top-k selection. With the flag off, the current generic output is the
  baseline and remains unchanged.

## Existing-domain baseline decision

The current music, movie, book and product implementations are retained as the
frozen **B0 candidate-generation/normalization baseline**. Deleting them before
the projects start would force four students to rebuild routing, provider and UI
plumbing instead of studying recommendation. A new ranker is merged only behind
a domain feature flag; duplicated legacy ranking code may be removed after the
locked comparison and acceptance review.

The current result-level thumbs feedback does not contain an item ID and must
not be presented as user-item collaborative data. Each domain proposal therefore
defines `ItemInteractionV1`; until that seam supplies valid events, the core
evaluation uses public/frozen data plus query/profile content fallback.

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

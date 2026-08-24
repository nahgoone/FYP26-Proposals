# WP8 · LangGraph Recommendation Flow Visualisation in Debug Arena

[简体中文](README-zh.md) | **English**

| | |
|---|---|
| **Team size** | 2 |
| **Difficulty** | medium → challenging (●●●●○) |
| **Student strengths developed** | async execution tracing, LangGraph callbacks, versioned API design, privacy-aware observability, interactive graph visualisation and reproducible evaluation |
| **Baseline** | the existing Debug Arena run list, event/artifact view, raw JSON and 1.5-second polling |
| **Headline metrics** | trace correctness, parent/child coverage, zero behaviour change, capture overhead, redaction/size compliance and visual diff correctness |

## Background and why choose this project

Recommendation agents make many decisions before a user sees a result. A visual
execution map can turn an otherwise opaque run into an understandable story:
which branch was taken, which node was slow, where a failure began, and how two
runs differed. Building that map is a useful combination of backend systems,
data contracts and human-centred interface design.

This project is attractive to students who want more than a dashboard exercise.
The team will learn how asynchronous parent/child execution is represented,
how to instrument a live program without executing it twice, how to reveal
useful state changes without leaking private data, and how to test whether a
visual explanation is faithful to the underlying run. The final result is a
portfolio-quality debugging feature integrated into an existing agent system.

MetaRec already has an internal Debug Arena, so the students start from a real
baseline and can spend their effort on deeper observability and information
design rather than building an admin application from scratch.

## Current baseline: useful, but not a node trace

The proposal must describe the current system accurately.

- `MetaRec-ui/src/ui/DebugArena.tsx` can create, list and open debug runs, show
  status, events and artifacts, display raw JSON, and request an explanation.
  While a run is active, the browser fetches its record every 1.5 seconds.
- `MetaRec-backend/internal/debug/router.py` currently polls a task projection
  and records changes such as `status`, `progress`, `message` and `stage`.
  These are **coarse task/debug events**.
- The existing records do not provide a compiled graph topology, reliable
  LangGraph node start/end events, nested graph instances, callback run parents,
  ordered node-state diffs or an executed-path view.

Therefore, the present Debug Arena is the baseline to extend; it is not already
a true LangGraph node trace. The core transport may continue to poll. “Trace” in
this project means the faithful versioned node/run data below, not merely faster
delivery of the existing coarse status snapshots.

The backend currently pins `langgraph==1.1.10` and executes graphs with
`ainvoke`. The official LangGraph documentation describes both low-level
streaming, including subgraph namespaces, and the newer typed event-streaming
model. Those documents guide event semantics, but the core project must work
with the reviewed repository version and must not hide a framework upgrade as a
prerequisite.

## Problem statement

Add an opt-in LangGraph trace collector to MetaRec and integrate a linked DAG,
timeline, node details and two-run comparison into the existing Debug Arena.
The collector must observe each recommendation execution exactly once, preserve
static topology and dynamic parent/child relationships, assign an atomic event
sequence, create bounded allowlisted state diffs, and persist only redacted
debug data.

The system remains an internal administrator feature. When graph tracing is
disabled, recommendation behaviour and all existing API outputs remain
unchanged. Existing polling is the required delivery path; Server-Sent Events
(SSE) are stretch work only.

## Research questions

1. Can callback-based capture reconstruct the executed path across nested
   MetaRec graphs with correct ordering and parentage under concurrency,
   failure and cancellation?
2. Which bounded state-diff and redaction design gives developers useful
   evidence without exposing prompts, provider payloads, credentials or user
   profiles?
3. Can a linked DAG, timeline, node drawer and run diff make structural and
   timing differences reliably visible while preserving the current Debug
   Arena workflow?

## Non-negotiable invariants

1. **One business execution.** Instrumentation observes the existing graph
   invocation. It must never run `astream`/`stream_events` and then run
   `ainvoke` again for the same request. A side-effect counter test proves this.
2. **Explicit propagation.** One reviewed `RunnableConfig`/callback context is
   passed through every root and nested `ainvoke`; implicit task-local context
   alone is not sufficient.
3. **No semantic changes.** Tracing cannot alter prompts, tools, provider
   arguments, routing, ranking, retries, checkpoints, recommendation items or
   public response shapes.
4. **Safe before storage.** Allowlisting, redaction and bounding happen before
   an event reaches disk, an API response, the UI or the explanation endpoint.
5. **Disabled means absent.** The feature flag is off by default. With it off,
   existing requests and responses are byte-for-byte compatible and no graph
   trace is persisted.
6. **Polling is core.** The UI incrementally requests events after a sequence
   cursor using the existing polling lifecycle. SSE cannot replace a missing or
   incorrect trace contract.

## Scope and integration boundary

Permitted work is limited to a small trace module, reviewed graph-runner config
plumbing, internal debug storage/API, Debug Arena types/components and tests.
The current graph invocation inventory is below. Check the third column first —
it decides how much plumbing each runner needs, and it is the single most common
surprise in this project.

| Runner | Who calls it | Config passed to `ainvoke` today |
|---|---|---|
| `graphs/request_orchestrator.py` | `service.py` | `{"configurable": {"thread_id": ...}}` — **merge**, do not replace |
| `graphs/task_graph.py` | `service.py` | `{"configurable": {"thread_id": ...}}` — **merge**, do not replace |
| `graphs/routing_graph.py` | inside an orchestrator node | **none** — you must add a parameter |
| `graphs/generic_graph.py` | `service.py` | **none** — you must add a parameter |
| `graphs/restaurant_graph.py` | `service.py` | **none** — you must add a parameter |

So three of the five runners call `await graph.ainvoke(state)` with no second
argument at all. For those, "merge the trace config" really means "thread an
optional config parameter down from the caller and pass it," which touches
`service.py` and `request_orchestrator.py` signatures. Plan that plumbing as
work, not as a detail.

**These are not LangGraph subgraphs.** Each of the five is a separately compiled
graph that ordinary Python code invokes; none is registered as a node inside
another. That means LangGraph's own subgraph machinery — `subgraphs=True` on the
streaming APIs, dotted namespace paths — will *not* link them for you, and
looking for it is a dead end. Parentage has to come from the callback
`run_id`/`parent_run_id` chain plus the config you propagate yourself.

The relationships also differ, and your parent/child coverage metric should say
which is which: `routing_graph` genuinely runs *inside* an orchestrator node, so
it has a real parent node run. `restaurant_graph` and `generic_graph` are
launched from `service.py` under a task, so they are siblings beneath the task,
not children of any node run. Do not manufacture a node parent for them.

Every current and newly added nested `ainvoke` must go through one reviewed
helper or pass the same trace config explicitly. The helper must merge tracing
callbacks/metadata without overwriting checkpointer `thread_id` or other
business config. Independently invoked child graphs receive a new
`graph_instance_id` linked to the parent node run where one exists, and to the
task otherwise.

The team must not redesign recommendation logic, add a hosted LangSmith
dependency, build a general distributed tracing platform, or edit itinerary
constraints/solver behaviour. Generic LLM/tool spans may be represented as
metadata-only child events when already surfaced by the callback chain; raw
prompts, responses and provider records are out of scope.

## Complete input and output contracts

JSON Schema 2020-12 is normative. All objects below reject unknown top-level
fields, use UTC RFC 3339 timestamps, and use opaque IDs rather than user text.
Checked-in schemas and TypeScript/Python generated or hand-verified types must
remain equivalent.

### 1. Debug-run trace input: `GraphTraceConfigV1`

The existing `POST /internal/debug/behavior-tests` request gains one optional
field, `graph_trace_config`. Existing request fields and the existing start
response do not change. If the field is absent, no graph trace is requested. If
it is supplied while the server feature is disabled, the server returns a typed
`graph_trace_disabled` error rather than silently claiming capture.

```json
{
  "schema_version": "graph-trace-config/1.0",
  "enabled": true,
  "capture": {
    "graph_lifecycle": true,
    "node_lifecycle": true,
    "nested_graphs": true,
    "child_events": "tool_llm_metadata",
    "state_diff": "allowlisted_node_update"
  },
  "redaction_policy_id": "metarec-debug-safe-v1",
  "limits": {
    "max_events": 5000,
    "max_event_bytes": 16384,
    "max_trace_bytes": 2097152,
    "max_string_chars": 512,
    "max_collection_items": 50,
    "max_nesting_depth": 6
  },
  "retention_days": 7,
  "correlation": {
    "fixture_id": "optional-safe-id",
    "case_id": "optional-safe-id"
  }
}
```

| Field | Required | Semantics |
|---|:---:|---|
| `schema_version` | yes | Constant `graph-trace-config/1.0` |
| `enabled` | yes | Must be true to request capture; it cannot override the server feature flag or administrator check |
| `capture` | yes | All five keys are required; `child_events` is `none` or `tool_llm_metadata` (including the typed WP5/WP7 adapters below), and `state_diff` is `none` or `allowlisted_node_update` |
| `redaction_policy_id` | yes | One server-registered policy; a request cannot define or broaden an allowlist |
| `limits` | yes | Positive requested limits; the server rejects values above the hard caps shown in the example and may apply lower deployment caps |
| `retention_days` | yes | Integer 1–30; seven is the default and no request can extend the deployment maximum |
| `correlation` | no | Only `fixture_id` and `case_id`, each `[A-Za-z0-9._-]{1,64}`; no user or conversation text |

Tracing an already-running task through the existing “track task” workflow
cannot recover past node events. It may attach to a trace that was enabled when
the task began; otherwise the UI must display `trace_unavailable`, not invent a
path from coarse status records.

### 2. Atomic event output: `GraphRunEventV1`

```json
{
  "schema_version": "graph-run-event/1.0",
  "event_id": "opaque-event-id",
  "trace_id": "opaque-trace-id",
  "debug_run_id": "opaque-debug-run-id",
  "sequence": 17,
  "timestamp_utc": "2026-08-20T10:30:00.123Z",
  "monotonic_offset_ms": 84.2,
  "event_type": "node_end",
  "status": "completed",
  "graph_definition_id": "generic-domain@v1",
  "graph_instance_id": "opaque-graph-instance-id",
  "parent_graph_instance_id": "opaque-parent-instance-id",
  "node_id": "candidate_gather",
  "run_id": "opaque-callback-run-id",
  "parent_run_id": "opaque-parent-run-id",
  "runnable_type": "graph_node",
  "duration_ms": 42.8,
  "input_summary": {"keys": ["domain", "preferences"], "bytes": 220},
  "output_summary": {"keys": ["executions"], "bytes": 480},
  "state_diff": {
    "basis": "node_input_to_update",
    "added": {"candidate_count": 12},
    "changed": {},
    "removed": [],
    "omitted": [{"path": "$.raw", "reason": "not_allowlisted"}]
  },
  "metadata": {"domain": "movie", "tool": null, "model": null},
  "error": null,
  "redaction": {
    "policy_id": "metarec-debug-safe-v1",
    "redacted_paths": [],
    "truncated_paths": ["$.output_summary"],
    "stored_bytes": 1160
  }
}
```

Normative rules:

- `event_type` is one of `graph_start`, `graph_end`, `node_start`, `node_end`,
  `tool_start`, `tool_end`, `llm_start`, `llm_end`, `error`, `policy_start`,
  `policy_end` or `trace_truncated`. `status` is `running`,
  `completed`, `error`, `cancelled` or `incomplete`. Policy events are bounded
  typed WP5/WP7 adapter children, not synthetic LangGraph node visits.
- `sequence` starts at 1 and is assigned atomically per trace in accepted-event
  order. It is a stable UI/polling cursor, not a claim that concurrent work is
  causally sequential. Causality comes from `run_id`/`parent_run_id` and graph
  instance links.
- A lifecycle start/end pair shares one `run_id`; a terminal `error` for that
  lifecycle uses the same `run_id` instead of creating a second child span.
  Unknown parents are marked incomplete; they are never silently reparented.
- `timestamp_utc` is for display. Durations use a process-local monotonic clock;
  `duration_ms` is null on a start event and non-negative on a matched end.
- `state_diff.basis=node_input_to_update` compares the allowlisted input seen by
  that node with its allowlisted returned update. It is not a global serial
  state claim for parallel branches. `removed` is populated only for an
  explicit deletion/checkpoint fact, never inferred from an omitted update.
- Summary, diff, metadata and error values use a bounded safe-value grammar:
  null/boolean/finite number, bounded string, bounded list, or bounded object.
  Raw prompts, model responses, provider payloads, cookies, authorization
  headers, credentials, full profiles and conversation transcripts are invalid.
- Redaction and truncation markers are data, not UI guesses. If the trace limit
  is reached, the collector reserves room for one `trace_truncated` event,
  records a dropped count and stops accepting ordinary events.

The following required/null matrix is normative. “Triggering node run” means
the enclosing graph-node lifecycle whose `run_id` becomes the child event's
`parent_run_id`; tool, LLM and policy events must never be attached directly to
the graph root merely because their node parent was unavailable.

| Event type | `graph_instance_id` | `node_id` | `run_id` | `parent_run_id` | `runnable_type` |
|---|---|---|---|---|---|
| `graph_start` / `graph_end` | required | null | required; shared by the pair | null only for the root graph; nested graphs use the invoking node run | `graph` |
| `node_start` / `node_end` | required | required; stable topology node ID | required; shared by the pair | required; the containing graph run | `graph_node` |
| `tool_start` / `tool_end` | required | required; the triggering node ID | required child-span ID; shared by the pair | required; exactly the triggering node run | `tool` |
| `llm_start` / `llm_end` | required | required; the triggering node ID | required child-span ID; shared by the pair | required; exactly the triggering node run | `llm` for callback-native calls, or `llm_attempt_adapter` for WP5 physical attempts |
| `policy_start` / `policy_end` | required | required; the triggering node ID | required child-span ID; shared by the pair | required; exactly the triggering node run | `policy`, or `tool_scope_adapter` for WP7 scope decisions |
| `error` | inherited from the failed lifecycle and required | null only for a graph-level failure; otherwise the failed/enclosing node ID | required; the same ID as the failed open lifecycle | inherited from that lifecycle; null only for a root-graph failure | the same allowed value as the failed lifecycle |
| `trace_truncated` | root graph instance when known, otherwise null | null | null; this is a collector marker, not a lifecycle span | null | `trace_system` |

`runnable_type` is always present and non-null. Its complete v1 enum is
`graph`, `graph_node`, `tool`, `llm`, `policy`, `llm_attempt_adapter`,
`tool_scope_adapter` and `trace_system`. If a tool/LLM/policy callback cannot be
linked to its triggering node run, the collector records it as incomplete or
drops it with accounting; it must not invent a parent. A `trace_truncated`
marker may have no node and no callback run identity by design.

Every event contains every top-level key shown above; unavailable values are
explicitly null rather than omitted. `input_summary` and `output_summary` are
null or `{keys: string[], bytes: integer, value_types?: object,
item_count?: integer, omitted_count?: integer}`. `metadata` has only the
optional keys `domain`, `tool`, `model`, `attempt`, `task_id`, `llm_attempt`,
`tool_scope` and `tool_health`; identifiers are bounded safe IDs and `attempt`
is a positive integer. The three nested extension objects use the fixed
sanitized schemas below. `error` is null or
`{code, error_class, safe_message, retryable}`. `state_diff` is null or the
exact `{basis, added, changed, removed, omitted}` object shown above, where a
changed entry is `{before: SafeValue, after: SafeValue}` and an omitted entry
is `{path, reason}`. `redaction` is always present so the consumer knows which
policy produced the visible data.

- `llm_attempt` is null or `{request_id, attempt_id, provider_id, model_id,
  policy_leg, outcome, validation_status, total_tokens, cost_usd,
  pricing_snapshot_id, provider_price_table_version}`. It occurs on WP5-adapted
  `llm_start`/`llm_end`; start-only values are null.
- `tool_scope` is null or `{catalog_id, health_snapshot_id, policy_version,
  eligible_tool_names, excluded:[{name, reason_code}]}`. Names/reasons are
  allowlisted and collection bounds apply.
- `tool_health` is null or `{provider_id, state, reason_code, checked_at,
  expires_at}`. It never includes probe bodies, credentials or account quota.

### 3. Pollable trace output: `GraphTraceV1`

`GET /internal/debug/behavior-tests/{run_id}/graph-trace` accepts
`after_sequence` (integer, default 0) and `limit` (integer 1–500, default 200).
One response is capped at 512 KiB. The same contract represents an in-progress
page and the final trace.

```json
{
  "schema_version": "graph-trace/1.0",
  "trace_id": "opaque-trace-id",
  "debug_run_id": "opaque-debug-run-id",
  "status": "running",
  "config_snapshot": {
    "redaction_policy_id": "metarec-debug-safe-v1",
    "capture": {
      "graph_lifecycle": true,
      "node_lifecycle": true,
      "nested_graphs": true,
      "child_events": "tool_llm_metadata",
      "state_diff": "allowlisted_node_update"
    },
    "limits": {
      "max_events": 5000,
      "max_event_bytes": 16384,
      "max_trace_bytes": 2097152,
      "max_string_chars": 512,
      "max_collection_items": 50,
      "max_nesting_depth": 6
    },
    "retention_days": 7
  },
  "topology": {
    "definitions": [
      {
        "graph_definition_id": "generic-domain@v1",
        "name": "Generic domain graph",
        "nodes": [{"node_id": "candidate_gather", "label": "Candidate gather", "kind": "node"}],
        "edges": [{"source": "__start__", "target": "candidate_gather", "kind": "normal", "label": null}]
      }
    ],
    "instances": [
      {
        "graph_instance_id": "opaque-instance-id",
        "graph_definition_id": "generic-domain@v1",
        "parent_graph_instance_id": null,
        "parent_node_run_id": null,
        "namespace": [],
        "started_sequence": 1,
        "ended_sequence": null
      }
    ]
  },
  "events": [],
  "event_window": {
    "after_sequence": 0,
    "returned": 0,
    "next_after_sequence": 0,
    "has_more": false
  },
  "summary": {
    "started_at": "2026-08-20T10:30:00Z",
    "completed_at": null,
    "duration_ms": null,
    "visited_nodes": 0,
    "error_count": 0
  },
  "redaction_summary": {"redacted_value_count": 0, "truncated_value_count": 0},
  "truncated": false,
  "dropped_event_count": 0,
  "created_at": "2026-08-20T10:30:00Z",
  "expires_at": "2026-08-27T10:30:00Z"
}
```

`status` is `running`, `completed`, `failed`, `cancelled` or `incomplete`.
Static `definitions` show possible nodes/edges; dynamic `instances` and events
show what actually ran. An edge is `normal` or `conditional`; a condition label
must be a stable safe label, not executable source or user data. Nested graph
instances link through both `parent_graph_instance_id` and
`parent_node_run_id`. A crashed process can leave an `incomplete` trace with
unmatched starts, which the UI must display honestly.

All top-level fields in the example are required; `summary.completed_at` and
`summary.duration_ms` are nullable while a run is active. A topology definition
contains `graph_definition_id`, `name`, `nodes` and `edges`. Each node is
`{node_id, label, kind}`, where `kind` is `start`, `end`, `node`, `tool`, or
`llm`; each edge is `{source, target, kind, label?}`. Each dynamic instance has
exactly the seven fields shown above. `events` is an ordered
`GraphRunEventV1[]` containing only the requested page. `event_window` tells the
client how to request the next page. Counts in `summary` and
`redaction_summary` apply to the complete trace, not merely the returned page.
Topology and event bytes both count towards the trace and response limits.

### 4. Run-diff input and output

The comparison endpoint accepts `GraphTraceDiffRequestV1`:

```json
{
  "schema_version": "graph-trace-diff-request/1.0",
  "left_trace_id": "opaque-left-id",
  "right_trace_id": "opaque-right-id",
  "granularity": "definition_aggregate",
  "duration_tolerance_percent": 10
}
```

`granularity` is the required core constant `definition_aggregate`.
`duration_tolerance_percent` is a finite number from 0 to 100. Both trace IDs
must exist, be unexpired and be accessible to the authenticated administrator.
It returns:

```json
{
  "schema_version": "graph-trace-diff/1.0",
  "left_trace_id": "opaque-left-id",
  "right_trace_id": "opaque-right-id",
  "compatibility_warnings": [
    {"code": "different_redaction_policy", "message": "Some values are not comparable"}
  ],
  "topology_added": [{"graph_definition_id": "g@v2", "node_id": "new_node"}],
  "topology_removed": [],
  "visited_only_left": [],
  "visited_only_right": [{"graph_definition_id": "g@v1", "node_id": "fallback"}],
  "nodes": [
    {
      "graph_definition_id": "g@v1",
      "node_id": "candidate_gather",
      "aggregation": "definition_aggregate",
      "left": {"status": "completed", "invocation_count": 1, "duration_ms": 100.0},
      "right": {"status": "completed", "invocation_count": 1, "duration_ms": 140.0},
      "duration_delta_ms": 40.0,
      "duration_delta_percent": 40.0,
      "changed_state_paths": ["$.candidate_count"],
      "comparison": "different",
      "reasons": ["duration_over_tolerance"],
      "redacted_or_truncated": false
    }
  ],
  "summary": {"equal_nodes": 0, "different_nodes": 1, "not_comparable_nodes": 0}
}
```

All output fields shown are required. `compatibility_warnings` contains bounded
`{code, message}` objects. The four topology/visited arrays contain only
`{graph_definition_id, node_id}`. A node side is null when absent; otherwise it
contains `status`, non-negative `invocation_count` and nullable aggregate
`duration_ms`. `aggregation` is `definition_aggregate`; `comparison` is
`equal`, `different` or `not_comparable`. Nodes match by
`graph_definition_id + node_id`, never by event sequence or display label.
For repeated/nested/loop executions, `invocation_count` counts every start and
`duration_ms` is the sum of matched completed end durations. Aggregate status
uses the frozen severity order `error > cancelled > incomplete > completed`;
changed-state paths are a set union and do not pretend to pair invocations. The
UI labels this as a definition-level aggregate. `duration_delta_percent` is
null when the left duration is null or zero. Values hidden by policy are
`not_comparable` and are never fetched from unsafe storage. Per-instance diff
using a stable graph-instance path plus occurrence key is stretch work, not a
silent approximation in the core diff.

## Capture and persistence design

1. **Topology registry.** Extract reviewed node/edge metadata from each compiled
   graph and give each definition a stable versioned ID. Conditional topology
   is shown as possible paths; only events mark a path as visited.
2. **Collector.** Implement a LangChain/LangGraph-compatible callback handler
   that maps graph, chain/node, tool and LLM lifecycle callbacks into
   `GraphRunEventV1`. A `ContextVar` may carry correlation as a backup, but
   explicit `RunnableConfig` propagation is the source of truth.
   A small `TraceEventSinkV1` also accepts already typed metadata from WP5 and
   WP7 while a trace context is active. WP5 physical-attempt start/end maps to
   `llm_start`/`llm_end` with `runnable_type=llm_attempt_adapter`; WP7 scope
   decision start/end maps to `policy_start`/`policy_end` with
   `runnable_type=tool_scope_adapter`; normal provider retrieval remains
   `tool_start`/`tool_end` and may add `tool_health`. Adapter events use the
   current graph/node run as parent. WP5/WP7 own the decision and source schema;
   WP8 only validates, bounds, redacts, sequences, stores and displays it. The
   sink is a no-op when tracing is off and cannot synchronously influence the
   source operation.
3. **Single invocation helper.** Introduce one helper that merges the collector
   into the existing config and calls `ainvoke` once. All five reviewed graph
   runners, including nested calls, use it. A guard test fails when a production
   `ainvoke` bypasses the reviewed helper/config path.
4. **Safe state differ.** At node start/end, project only server-allowlisted
   state fields, sanitize values, apply bounds, and then compare the node input
   with its returned update. The default representation for a non-allowlisted
   value is an omission marker, not a hash that enables unwanted linkage.
5. **Atomic store.** Allocate sequence and append under one per-trace critical
   section or transactional append. Concurrent callbacks cannot perform an
   unlocked read-modify-write. Persist a terminal marker where possible and
   recover unmatched starts as `incomplete` after restart.
6. **Paged API.** Return only events after the supplied sequence cursor. The UI
   may poll at the current 1.5-second cadence, back off for terminal runs, and
   fetch until `has_more=false` without reordering or duplicating events.

### The existing store cannot meet invariant 5 — plan to replace it

Open `DebugTraceStorage` in `internal/debug/router.py` in week 1. It keeps
**one JSON file per run** under `MetaRec-backend/debug_traces/<run_id>.json`,
and every write is a whole-file `json.dump`. `append_event()` and `update()` both
do load → mutate → `save()`, and the `threading.Lock` guards only the `save()`
half, so the read-modify-write is genuinely unprotected. It is also a
`threading.Lock`, meaning single process only.

Two consequences you should design around from the start rather than discover
during your concurrency test:

- **Cost.** A 5,000-event trace stored this way rewrites the entire file on every
  event, which is quadratic in event count. Your own acceptance bar is 50
  concurrent traced runs — that will not hold on whole-file rewrites. An
  append-only event log (one row per event, keyed by `(trace_id, sequence)`)
  is the shape you want, whether you back it with Postgres or a separate
  append-only file per trace. Sequence allocation and append then become one
  guarded operation instead of a read-modify-write.
- **Durability.** `debug_traces/` is on the container filesystem, and the
  deployment target is a Hugging Face Docker Space whose filesystem is wiped on
  the 48-hour sleep/wake cycle and on every rebuild. `retention_days` between 1
  and 30 is therefore not something the current storage can honour in the
  deployed environment. Either put traces in Postgres alongside the rest of the
  app state, or state plainly in your report that retention is local-only and
  that the deployed Space keeps traces until its next restart. Do not claim a
  30-day retention you cannot deliver.

The official LangGraph [Event streaming documentation](https://docs.langchain.com/oss/python/langgraph/event-streaming)
explains typed projections and nested streams; the official
[Streaming documentation](https://docs.langchain.com/oss/python/langgraph/streaming)
documents updates, tasks, debug modes and subgraph namespaces. They are design
references, not permission to invoke a graph twice. With the pinned version,
callback/config capture around the existing `ainvoke` path is core. A reviewed
single-pass streaming migration may be studied only if it returns the same
business output and replaces, rather than accompanies, `ainvoke`.

## Debug Arena experience

The existing run list, event/artifact panels, raw JSON and explanation remain
available. Add four linked views:

1. **DAG.** Render static topology with nested graph groups. Nodes distinguish
   not visited, running, completed, error, cancelled and incomplete using both
   colour and icons/text. Conditional edges are visually distinct.
2. **Timeline.** Show events in `sequence` order with graph/node/type/status
   filters, duration bars and parent indentation. Selecting an event highlights
   the corresponding DAG node and graph instance.
3. **Node drawer.** Show safe input/output summaries, allowlisted state diff,
   duration, errors, invocation count, parent/children and explicit
   redacted/truncated/omitted markers. Never imply that an omitted value is
   empty.
4. **Run diff.** Compare two traces using stable definition/node IDs. Highlight
   branch, status, invocation-count, timing and safe state-path differences;
   show warnings for schema, policy, incomplete or truncated mismatches.

The graph must support keyboard selection, readable focus order and a
non-colour status cue. The timeline/raw JSON remains a usable fallback if
layout fails. Polling is sufficient for acceptance: a running event should
normally appear within two polling intervals. SSE with resume cursor,
back-pressure and disconnect recovery is stretch work.

## Security, redaction, bounds and retention

- Both `DEBUG_UI_ENABLED` and a new `DEBUG_GRAPH_TRACE_ENABLED` must be true;
  the latter defaults to false. Existing administrator authentication and role
  checks protect every trace/list/diff/delete route. Guessing a run ID never
  bypasses authorization.
- The redaction pipeline is allowlist → denied-key rules → value-pattern rules
  → structural limits. Seeded tests cover authorization/bearer values, API
  keys, cookies, passwords/secrets, email addresses, phone numbers and stable
  user identifiers. Passing these fixtures does not justify a claim that all
  possible PII is detectable.
- Raw prompts/responses, provider payloads, full user/conversation objects,
  checkpoints and exception strings are not stored. Errors use a reviewed
  code, class and bounded safe message. The explanation endpoint receives only
  the already-sanitized trace.
- Hard caps are 5,000 events, 16 KiB per event, 2 MiB persisted per trace, 512
  characters per string, 50 members per collection and nesting depth 6. One API
  page is at most 500 events and 512 KiB. Lower deployment limits are allowed.
- Default retention is seven days and the hard maximum is 30 days. Provide
  scheduled/start-up expiry cleanup and an administrator delete action. A trace
  stores `expires_at`; deleting a trace removes its events and diff access.
- Storage is local to the reviewed deployment. No trace or payload is sent to a
  hosted observability service as part of core work.

## Deliverables

1. **D0 — Interim Report (required).** Document the current request,
   orchestrator, routing, task/domain graph and Debug Arena flow; inventory all
   production graph definitions and `ainvoke` sites; reproduce the coarse
   polling baseline; define the v1 contracts, redaction threat model, ownership
   boundary, fixture plan, metrics and risk register. This system-understanding
   work is an assessed part of the scheduled workload. A preliminary collector,
   one synthetic trace fixture or a static UI mock is welcome but optional and
   is not required for interim acceptance.
2. **D1 — Contracts and fixture corpus.** Checked-in JSON Schemas, Python and
   TypeScript types, contract tests, stable topology IDs, and deterministic
   nested/parallel/failure/cancellation fixtures.
3. **D2 — Collector and propagation.** Callback collector, safe state differ,
   monotonic timing, atomic sequencing and the reviewed single-invocation helper
   propagated through every root and nested graph runner.
4. **D3 — Safe trace storage/API.** Atomic bounded append, incomplete-run
   recovery, paged polling cursor, auth, feature flags, deletion, retention and
   schema-version handling.
5. **D4 — Linked visual explorer.** DAG, timeline and node drawer integrated
   into the existing Debug Arena with loading, empty, truncated, incomplete and
   error states plus raw JSON fallback.
6. **D5 — Run diff.** Stable node matching, structural/status/count/timing/state
   path comparison, compatibility warnings and deterministic diff fixtures.
7. **D6 — Evaluation and handover.** Correctness, concurrency, security,
   no-behaviour-change and overhead results; operator guide; rollback demo; and
   a concise failure analysis rather than screenshots alone.

## Evaluation protocol

### A. Trace fidelity

- Freeze labelled fixture manifests before capture. Each manifest lists graph
  definitions, possible topology, expected visited nodes, parent links and
  lifecycle events.
- Cover a simple branch, nested graph, repeated node, parallel nodes, tool/LLM
  stub, exception, timeout, cancellation, truncation and process-restart
  incomplete trace.
- Assert one root, valid parent references, no parent cycles, exactly one start
  and at most one terminal event per finished run, non-negative monotonic
  durations and atomic increasing sequences. Below configured limits, fixture
  sequences must be contiguous and no event may be lost.
- Run at least 50 concurrent traced requests and prove that trace IDs, graph
  instances, parents, sequence allocators and state snapshots never leak across
  requests.

### B. Behaviour and performance

- Use deterministic fake LLM/tool adapters. Compare tracing off and on outputs
  byte-for-byte, including public response and persisted business result.
- Give a graph node a side-effect counter. Every test request increments it
  exactly once with tracing off, on, failed and cancelled.
- After warm-up, run at least 100 paired executions in each mode. Report median
  and p95 runtime, trace size, event count and dropped count. Measure the no-op
  feature-flag path separately.

### C. Safety and UI correctness

- Seed every declared secret/PII pattern in keys, values, nested collections,
  exceptions and over-size fields. Inspect persisted bytes and API/UI payloads,
  not only the sanitizer return value.
- Component/integration tests verify polling cursors without gaps/duplicates,
  DAG/timeline selection synchronisation, accessible statuses, honest
  truncated/incomplete states and stable run-diff output.
- Test expired/deleted traces, non-admin access, disabled flags and guessed IDs.

## Measurable acceptance criteria

| | Target |
|---|---|
| **Accept** | 100% of the five inventoried production `ainvoke` sites and their nested calls use the reviewed config/helper; a guard test catches a new bypass |
| **Accept** | Every below-limit labelled fixture has the exact expected visited nodes and lifecycle counts, one root, 100% valid parent references, no cycles, contiguous sequence and zero lost events |
| **Accept** | At least 50 concurrent runs show no cross-trace parent, sequence or state leakage |
| **Accept** | Deterministic recommendation/public outputs are byte-identical with tracing off and on, and every side-effect fixture executes exactly once |
| **Accept** | All seeded sensitive patterns are absent from persisted/API/UI bytes; raw prompts, responses, provider payloads and full profiles are absent by construction |
| **Accept** | Every over-size fixture respects the declared per-value/event/trace/page caps, emits honest truncation metadata and keeps the UI responsive |
| **Accept** | DAG, timeline and drawer remain linked during polling; a new event appears within two 1.5-second polling intervals under the local test setup |
| **Accept** | Definition-aggregate run diff exactly matches frozen structural, status, invocation-count, summed-duration and safe-state-path-union fixtures, labels aggregation, and reports non-comparable data honestly |
| **Accept** | After 100 paired warm runs, enabled tracing has median overhead at most 5% and p95 overhead at most 10% on the declared fake-adapter environment; the disabled no-op path is reported separately |
| **Accept** | Feature flags, administrator authorization, expiry cleanup and explicit deletion pass integration tests; with the flag off, existing API output contains no new field |
| **Stretch** | SSE delivery with `Last-Event-ID`-style resume, back-pressure, dropped-event accounting and polling fallback |
| **Stretch** | A single-pass migration to a compatible LangGraph typed event-stream API, with identical business output and no second invocation |
| **Stretch** | Per-instance run diff using a documented stable graph-instance path and occurrence key, including repeated/looped subgraphs |

A rigorous result that misses a performance target still provides useful
analysis, but it does not satisfy that acceptance row. The team must not remove
slow/error fixtures after seeing results.

## Workload plan (2 people)

| Phase | Weeks | Member A — backend/trace | Member B — visualisation/evaluation |
|---|---|---|---|
| System understanding | S1 w1–4 | Map graph/config/callback paths and current debug storage; reproduce nested/concurrent baseline | Map Debug Arena/API/types and 1.5 s polling; define visual tasks and baseline fixtures |
| Interim Report | S1 w5–6 | Joint system map, v1 contracts, threat model, propagation inventory and risk register; preliminary collector is optional | Joint UI information model, fixture/metric plan and evaluation protocol; static mock is optional |
| Contract + collector | S1 w7–10 | Schemas, topology IDs, callback collector, safe differ and deterministic clock | TypeScript contract parity, fixture inspector, initial DAG/timeline components |
| Integration + storage | S1 w11–13 | Single-invocation helper across all nested `ainvoke`, atomic append, paging, flags/auth/retention | Polling cursor integration, node drawer, loading/error/truncation states and accessibility |
| Run diff + hardening | S2 w1–5 | Incomplete recovery, concurrency, size/security and compatibility tests | Two-run diff, stable node matching, layout stability and component tests |
| Locked evaluation | S2 w6–10 | Fidelity, no-double-run and overhead experiments | UI/diff correctness, redaction inspection and reproducible result visualisation |
| Handover | S2 w11–13 | Operator/rollback guide and backend report | Frontend guide, final demo, failure analysis and report integration |

Member A owns collector correctness and safe persistence. Member B owns the
linked visual explorer and deterministic diff/evaluation tooling. Both jointly
own the contract, privacy decisions, integration review and final evaluation.
The Interim Report workload is explicitly budgeted in Semester 1 weeks 1–6;
it is not an extra deliverable added on top of implementation.

## Risks and safeguards

- **Callbacks disappear at a nested boundary.** Pass one explicit config
  through every runner, preserve existing config keys, and maintain a repository
  guard test over production `ainvoke` calls.
- **Instrumentation executes work twice.** One helper owns the invocation;
  side-effect counters cover success, failure and cancellation.
- **Concurrent events corrupt a JSON record.** Sequence allocation and append
  share one lock/transaction; restart fixtures expose unmatched starts rather
  than rewriting history.
- **A state diff becomes a data leak.** Project allowlisted state before
  comparison, omit unknown values, sanitize before persistence, and test stored
  bytes. Hashes are not a universal privacy solution.
- **Topology is mistaken for execution.** Possible edges and visited events are
  separate fields and separate visual encodings.
- **Sequence is mistaken for causality.** The UI uses parent links for causality
  and sequence only for accepted-event order/polling.
- **Large traces freeze the UI.** Enforce server bounds, page by cursor,
  virtualise long timelines and render nested groups lazily.
- **Framework documentation drifts.** Pin the tested version and contract;
  record any upgrade separately and prove identical single-execution output.
- **A tracked task has no historical trace.** Show `trace_unavailable`; do not
  reconstruct fictitious nodes from coarse task status.

## Coding agents vs independent thinking

Coding agents can scaffold schemas, callback adapters, graph components and
test fixtures. They cannot decide which state is safe to expose, prove that an
event tree is causally faithful, choose honest diff semantics for concurrency,
or interpret an overhead/privacy failure. The viva will focus on those design
decisions, counterexamples and measured evidence.

## Reading list

| Reference | Read it for |
|---|---|
| Sigelman et al., **Dapper, a Large-Scale Distributed Systems Tracing Infrastructure** — [`papers/dapper.pdf`](papers/dapper.pdf) | Trace/span identity, parentage and low-overhead instrumentation concepts; MetaRec is not required to reproduce Google's distributed system |
| LangGraph, **Event streaming** — [official documentation](https://docs.langchain.com/oss/python/langgraph/event-streaming) | Typed projections, state/output/subgraph streams and the distinction between event streaming and lower-level stream modes; compare documented versions with the repository pin |
| LangGraph, **Streaming** — [official documentation](https://docs.langchain.com/oss/python/langgraph/streaming) | `updates`, `tasks`, `debug`, v2 stream parts, subgraph namespaces and explicit config caveats in async code |
| Heer, Kong & Agrawala, **Sizing the Horizon: The Effects of Chart Size and Layering on the Graphical Perception of Time Series Visualizations**, CHI 2009 — [DOI](https://doi.org/10.1145/1518701.1518708) | Evidence-led choices for timeline scale and layering rather than decorative complexity |
| OWASP, **Logging Cheat Sheet** — [official guidance](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html) | Sensitive-data exclusion, sanitisation, access control, retention and secure failure handling for diagnostic records |

## Boundary

This project may make reviewed, low-intrusion changes solely to capture and
display LangGraph execution metadata. It must not change recommendation
semantics, execute a graph twice, make tracing available to non-administrators,
store raw sensitive payloads, or require a hosted observability product. See
the [collection-wide rules](../README.md).

# WP5 · Multi-Provider LLM Service Management Layer

[简体中文](README-zh.md) | **English**

> Unfamiliar term? Terms shared across the proposals are defined in the [shared glossary](../README.md#glossary).

| | |
|---|---|
| **Team size** | 2 |
| **Difficulty** | medium → challenging (●●●●○) |
| **Core dependencies** | Supervisor-approved credentials and price tables for at least two live LLM sources; frozen offline fixtures |
| **Headline metrics** | contract-valid result rate, bounded-failure recovery, exactly-once physical-attempt cost, and cost at matched call-site quality |

## Background

Modern AI products rarely depend safely on one model endpoint. Providers differ
in authentication, model names, supported parameters, structured-output
features, tool-call formats, rate limits, error responses, usage reporting and
price. Even providers that advertise an OpenAI-compatible API can disagree on
small details that turn a valid request into a production failure. A useful LLM
layer must therefore do more than hide an SDK call: it must make capability,
budget, validation, retry, fallback and accounting decisions explicit.

This project lets students build that layer as a piece of production-quality AI
infrastructure. They will learn multi-vendor API adaptation, typed interface and
JSON Schema design, reliability engineering, semantic contract testing,
cost-quality experimentation, observability and safe rollout. These skills
transfer directly to agent platforms, AI gateways and any service that must use
stochastic paid APIs responsibly.

MetaRec already has working clients, compatibility helpers and a token/cost
ledger. They are the baseline and integration seams, not code to discard. The
student contribution is a coherent management policy above them, with a typed
contract that existing call sites can adopt incrementally.

## Problem statement

Build a backward-compatible **LLM service management layer** that can:

1. adapt at least two supervisor-approved live LLM sources plus one
   deterministic fake source through a capability registry;
2. accept one versioned logical request and return one versioned logical result
   across sync and async call paths;
3. enforce end-to-end deadline, physical-attempt, token and monetary budgets;
4. distinguish transport retry, provider-compatibility retry, output-validation
   retry and model/provider fallback;
5. validate structured responses with JSON Schema and a registered,
   call-site-specific semantic validator before an answer is released;
6. record every physical provider attempt exactly once, including failed,
   compatibility, repair, cheap and escalation legs; and
7. reduce cost at a small allowlist of low-risk call sites while unknown or
   high-risk sites fail closed to their current baseline route.

Quality checking in this project uses frozen fixtures, deterministic validators,
replay and regression reporting. It does **not** build a general
LLM-as-a-judge platform, meaning a system in which one LLM grades another
LLM's outputs.

## What students should be able to demonstrate

By the viva, both students should be able to explain and demonstrate:

- why API compatibility is a declared capability rather than a provider-name
  assumption;
- how a logical request, a policy leg and a physical provider attempt differ;
- why retrying a paid stochastic call changes latency, cost and possibly output;
- how JSON syntax, JSON Schema validity and domain semantics are separate
  acceptance gates;
- how a cost comparison counts every paid leg and preserves a quality bound;
- how fail-closed policy, feature flags and a kill switch limit blast radius;
  and
- how an offline replay can be reproducible without pretending that cached
  outputs measure current live-provider availability.

## Core scope and ownership

The core implementation covers the shared sync/async completion path and every
production call site is inventoried. Structured validation and accounting may
serve all inventoried sites, but cost routing is enabled only for these two
initial low-risk tags:

- `conversation.summary` (today: `llm_service.summarize_conversation`), only
  when trusted structured metadata states `contains_itinerary_state=false`; and
- `confirmation.payload` (today: `llm_service.generate_confirmation_payload`),
  only when `contains_itinerary_state=false` and `request_mode=single_domain`.

`request_mode` reuses the routing vocabulary that already exists in
`routing_graph.py`: `single_domain`, `multi_domain`, `itinerary` and
`domain_error`. Do not invent a new name for it. Only `single_domain` is
cheap-route eligible in v1; every other value, and any absent value, takes the
baseline route.

Neither field exists at either call site today, so you have to build their
authoritative producers rather than inspect the prompt. Look at the two
signatures first and you will see why:
`summarize_conversation(client, prior_summary, new_turns, model)` receives two
plain strings, and `generate_confirmation_payload(...)` receives `domain` but
no routing mode. The typed evidence you need lives one level up:

- `summary_safety_context.v1` — the persisted messages that
  `conversation_context.compute_summary_update` folds into `new_turns_text`
  still carry `metadata`, and an itinerary turn is marked there with
  `metadata["domain"] == "itinerary"`, `metadata["graph"] == "itinerary_graph"`
  and a `metadata["itinerary"]` block (written in `service.py`). Derive the flag
  from those typed markers *before* the text is flattened — the cleanest place
  is to return it alongside the existing `SummaryUpdate` dataclass. Any relevant
  message you cannot classify yields `unknown` and the baseline route.
- `confirmation_context.v1` — reads the `active_route["mode"]` value the request
  orchestration path already holds.

Each producer emits `producer_id`, `context_version` and `produced_at_utc`; the
manager accepts only registered, fresh versions. Eligible single-domain and
ineligible/unknown fixtures for both producers are mandatory. That gives
`conversation.summary` a real enrolment path without asking the LLM layer to
infer safety from conversation text.

Missing, stale or contradictory safety context fails closed to the current
baseline model. Itinerary extraction/repair, tool planning, gather actions,
general intent/preference analysis and final recommendation generation are on a
tested **never-cheap-route** list. A third cost-routed site is stretch work and
requires its own fixtures, labels and supervisor approval.

WP7 owns provider health and tool scoping. Any tools entering `LLMRequestV1` are
the complete WP7 `ScopedToolCatalogV1`, not a second look-alike schema. WP5 may
derive an `LLMToolProjectionV1` that translates names or removes a tool the
selected LLM source cannot support, but every projected source tool must occur
in the catalog. The exact projection drives the outbound LLM definitions, tool
choice validation and the post-response dispatch guard; dispatch also checks
the parent WP7 catalog. WP5 can therefore only shrink the eligible set and can
never add back a tool WP7 excluded. WP8 may observe bounded metadata described by
its trace adapter; it does not choose providers, retry or charge usage.

### Two tool shapes, not one — check this before you design the projection

MetaRec does not use OpenAI function calling everywhere. There are exactly two shapes today, and `LLMToolProjectionV1` has to render
into both:

| Shape | Where | How the tool list reaches the model | How the answer is checked |
|---|---|---|---|
| **Native `tools=`** | `agent/agent_plan.py` (`TOOLS`), called synchronously from `graphs/restaurant_graph.py` | Real `tools=[...]` argument on the Chat Completions call | `llm_compat._restore_tool_names` un-sanitises the dotted names, then `restaurant_graph._allowed_tools` re-filters the plan |
| **Prompt-embedded** | `llm_service.propose_gather_action`, called from `service.py` for every generic domain | Tool names and their tunable parameters are `json.dumps`-ed into the user message | `if action.get("tool") not in tools: return None` — a plain Python membership test |

Consequences you should design for rather than discover late:

- The dotted-name sanitisation in `llm_compat._sanitize_tool_names` only fires
  when `request["tools"]` is a list, so on the generic path it never runs at all.
  A projection that only handles the SDK shape silently does nothing for six of
  the seven domains.
- `_GATHER_TUNABLE_PARAMS` in `llm_service.py` is a second hardcoded description
  of the tool surface, parallel to `tool_registry.ToolSpec.input_schema` and to
  `agent_plan.SYSTEM_PROMPT`'s `[可用工具]` ("available tools") block. Three copies of the same facts
  is exactly the drift WP7's single catalog is meant to remove; say in your
  Interim Report which of them your projection becomes the source for.
- "Tool visibility" on the generic path therefore means *which names appear in
  the prompt JSON and in that membership list*, not which appear in an SDK
  argument. Your invariant tests must assert against the rendered prompt too,
  not only the SDK kwargs.

## Provider capability registry

The registry is configuration, not secret storage. Each `ProviderCapabilityV1`
entry has the following fields and is validated at startup:

| Field | Type and rule |
|---|---|
| `schema_version` | Constant `llm-provider-capability.v1` |
| `provider_id` | Stable non-secret identifier; shared endpoints/accounts are represented once |
| `adapter_kind` | `openai_compatible`, `azure_openai`, or another supervisor-approved adapter |
| `enabled` | Boolean deployment switch; false entries are never selected |
| `credential_status` | `ready`, `missing`, `invalid`, or `unchecked`; no credential value is stored |
| `models` | Non-empty list of model IDs with context-window and output-token limits |
| `features` | Booleans for sync, async, streaming, JSON object, JSON Schema, tools, forced tool choice, seed and provider usage fields |
| `parameter_rules` | Supported/renamed/forbidden generation fields and tool-name pattern |
| `transport_defaults` | Connect/read deadline and rate/concurrency caps; SDK internal retry is zero on the managed path |
| `price_table_version` | Frozen price-table identifier plus per-model input/output price; never silently uses today's price |
| `data_policy_ref` | Reviewed retention/region/terms note; requests whose privacy class is incompatible are not routed here |
| `health_ref` | Current provider-readiness reference and observation time; it is not a replacement for WP7 tool health |

At least two different approved live sources must pass a manual capability
smoke test. The deterministic fake implements every declared outcome without
network access and is the source of truth for unit tests.

One manager-level `PricingSnapshotV1` has a `pricing_snapshot_id`, currency
(`USD` in v1), effective time and a mapping from each allowed
provider/model to its provider `price_table_version` and input/output rates.
This lets one logical request aggregate cross-provider fallback costs without
pretending every provider uses the same price-table version.

## Input contract — `LLMRequestV1`

The management API exposes sync and async forms of the same strict schema.
Unknown top-level fields are rejected. Provider-only wire parameters do not
leak into this contract.

| Field | Required | Type and semantics |
|---|:---:|---|
| `schema_version` | yes | Constant `llm-request.v1` |
| `request_id` | yes | Unique logical-request ID; reused only for an explicitly idempotent replay |
| `policy_tag` | yes | Stable call-site purpose from the reviewed inventory; unknown tags use the baseline route |
| `messages` | yes | Bounded ordered list of `{role, content, name?}`; roles are `system`, `developer`, `user`, `assistant`, or `tool` |
| `generation` | yes | `{temperature?, max_output_tokens, seed?, stop?}`; unsupported optional fields may be removed only by a recorded compatibility rule |
| `response_contract` | yes | Object defined below; the layer never infers a schema from model prose |
| `routing_policy` | yes | `{mode, baseline_route, cheap_route?, fallback_routes[], allowed_provider_ids[]}`; `mode` is `baseline` or `cheap_first` |
| `budget` | yes | `{deadline_ms, max_physical_attempts, max_input_tokens?, max_output_tokens, max_total_tokens?, max_cost_usd}`; every value is positive and the deadline is end-to-end |
| `pricing_snapshot_id` | yes | Manager-level snapshot that covers every allowed provider/model route for this request |
| `tools` | no | The complete WP7 `ScopedToolCatalogV1` with `catalog_id`, `health_snapshot_id`, `tools[]` and `excluded[]`; absence means no tools |
| `tool_choice` | no | `none`, `auto`, or one original tool name already present in `tools.tools` |
| `policy_context` | yes | Allowlisted typed facts `{contains_itinerary_state, request_mode, safety_class, producer_id, context_version, produced_at_utc}` from a registered call-site producer; `request_mode` uses the existing `single_domain`/`multi_domain`/`itinerary`/`domain_error` vocabulary; never derived from prompt text or model output |
| `trace_context` | no | `{trace_id?, parent_span_id?, correlation_id}` containing identifiers only |
| `privacy` | yes | `{data_class, allow_prompt_logging, allow_response_cache}`; logging remains metadata-only by default |

`response_contract` contains:

| Field | Type and semantics |
|---|---|
| `kind` | `text`, `json`, or `tool_calls` |
| `schema_id` | Stable call-site schema name and version |
| `json_schema` | Required for `json`; optional contract for tool arguments; `additionalProperties` policy is explicit |
| `semantic_validator_id` | Registered deterministic validator, or `none` only for reviewed free-text baseline sites |
| `validator_inputs` | Bounded, schema-checked facts already known at the call site; no arbitrary conversation dump |
| `allow_empty` | Boolean; an empty result is never confused with a failed parse |

Invalid requests fail before any physical attempt and cost zero. A forced tool
not present in the scoped catalog is `policy.invalid_tool_scope`, not a reason
to restore that tool.

For each selected LLM source, WP5 records an internal `LLMToolProjectionV1` with
`projection_id`, parent `catalog_id`/`health_snapshot_id`, `provider_id`, and
ordered `definitions[]` entries containing `source_tool_name`, outbound
`llm_tool_name`, description and JSON `parameters` projected from WP7's
`input_schema`. Source names are a strict subset of `ScopedToolCatalogV1.tools`;
the dotted-name restoration must return the original source name. A returned
tool call passes only if it belongs to both the projection and its still-valid
parent catalog.

## Output contract — `LLMResultV1`

| Field | Type and semantics |
|---|---|
| `schema_version` | Constant `llm-result.v1` |
| `request_id`, `policy_tag` | Exact logical-request identifiers from the input |
| `status` | `succeeded`, `degraded`, or `failed` |
| `output` | `{kind, text?, json?, tool_calls[]}`; exactly the member allowed by `kind` is populated |
| `selected_route` | `{provider_id, model_id, policy_leg}` for the released answer; null on failure |
| `validation` | `{json_parse, json_schema, semantic, validator_id, errors[]}` where each gate is `passed`, `failed`, or `not_applicable` |
| `attempts` | Ordered `PhysicalAttemptV1[]`, including unsuccessful and discarded responses |
| `usage` | Sum of all attempts: input/output/total tokens, provider-reported/estimated flags, `cost_usd` and one manager-level `pricing_snapshot_id`; attempts retain their own provider price-table versions |
| `timing` | `{started_at_utc, completed_at_utc, total_latency_ms, deadline_ms}`; monotonic time is used for duration |
| `degradation` | Null or `{reason_code, from_route?, to_route?, released_fallback}` |
| `error` | Null on success; otherwise one `LLMErrorV1` with code, class, retryability, message-safe detail and last attempt ID |
| `trace` | Correlation IDs only; WP8 consumes emitted events rather than raw prompts/responses |

`succeeded` means the preferred/approved route produced an output that passed
every applicable gate. `degraded` still has a valid released output but used a
declared fallback or exhausted the preferred route. `failed` has no released
output. A syntactically valid but semantically invalid object is never marked
successful.

Each `PhysicalAttemptV1` contains:

`attempt_id`, `request_id`, one-based `attempt_number`, `provider_id`,
`model_id`, `policy_leg` (`baseline`, `cheap`, `escalation`, or `fallback`),
`attempt_kind` (`initial`, `transport_retry`, `compatibility_retry`,
`validation_retry`, or `route_fallback`), UTC start, monotonic latency,
`outcome`, optional HTTP status/provider request ID, applied compatibility
changes, validation summary, token counts, cost, price-table version and a safe
error code. One invocation of a provider SDK method creates exactly one attempt
and exactly one usage event, even when it raises or returns no usage object.

## Error and retry semantics

Errors use the following stable classes:

| Class | Required codes | Default action |
|---|---|---|
| `request` | `invalid_request`, `unknown_schema`, `invalid_tool_scope` | Fail before provider call |
| `policy` | `unsafe_site`, `provider_not_allowed`, `capability_mismatch`, `privacy_policy_mismatch` | Fail closed to baseline when allowed; otherwise fail |
| `budget` | `deadline_exhausted`, `attempt_budget_exhausted`, `token_budget_exhausted`, `cost_budget_exhausted` | No new attempt |
| `transport` | `connect_error`, `timeout`, `rate_limited`, `provider_5xx` | Bounded retry/fallback when idempotent and budget remains |
| `compatibility` | `unsupported_parameter`, `unsupported_response_format`, `unsupported_tools` | Apply one registered adaptation per field, then retry |
| `validation` | `malformed_json`, `json_schema_violation`, `semantic_violation`, `invalid_tool_call` | One bounded repair attempt or baseline escalation if policy permits |
| `provider` | `auth_failed`, `provider_4xx`, `content_blocked`, `empty_response`, `usage_missing` | Normally non-retryable except explicitly mapped cases |
| `internal` | `adapter_error`, `validator_error`, `cancelled` | Safe failure; never expose secrets |

Retry layers do not nest invisibly. Managed clients set SDK automatic retries
to zero, so the layer can count every physical attempt. Check what today's
number is before you assume this is a no-op: `client.py` passes
`max_retries` from `LLM_SDK_MAX_RETRIES`, **default 2**, into every
`OpenAI`/`AsyncOpenAI` construction. One logical call can therefore already be
three billed HTTP attempts, and `record_response_usage` only ever sees the last
one — measuring that gap is a good first result for your baseline. Backoff, `Retry-After`,
deadline and expected next-attempt cost are checked before sleeping or calling.
A compatibility retry changes only the field named by a tested capability rule.
A validation retry uses a versioned call-site repair template and the original
trusted validator inputs; it cannot ask the model to invent missing evidence.
All attempts, including discarded cheap answers, are charged.

## Backward-compatible integration

The implementation must preserve current public imports while introducing a
typed gateway, for example `invoke_llm(request)` and
`invoke_llm_async(request) -> LLMResultV1`.

- **`client.py`:** keep `create_sync_client`, `create_async_client` and
  `create_agent_sync_client`. Their implementation may delegate to the provider
  registry. Azure fallback and OpenAI-compatible deployments remain usable.
- **`llm_compat.py`:** keep `create_chat_completion` and
  `create_chat_completion_async`. A shim constructs `LLMRequestV1`, strips
  MetaRec-only policy fields before the provider SDK call, preserves tool-name
  sanitization/restoration, invokes the typed layer and projects a successful
  result back to the SDK-shaped response expected by legacy callers.
- **`llm_usage.py`:** extend the current ledger rather than create a second
  counter. Add request/policy/attempt/provider/leg/pricing-snapshot/provider-price-version fields and an
  `attempt_id` idempotency key. Responses returned through the compatibility
  shim are marked as already recorded, so existing
  `record_response_usage(...)` calls become idempotent instead of double
  charging.
- **Call sites:** add a reviewed `policy_tag`, response-contract ID and minimal
  typed policy context. Prompts and business schemas do not change merely to
  enroll in the service layer.
- **WP7/WP8:** preserve the one-way scoped-tool invariant described above and
  expose stable metadata events for WP8 without raw prompts, secrets or provider
  payloads.

Sync and async paths must pass the same contract/fault matrix. The global kill
switch restores the current baseline provider/model choices while retaining
safe validation and accounting.

## Deliverables

1. **D0 — Interim Report (required).** The report includes a system map of all
   LLM call sites and current client/compat/usage flow, reproduced baseline
   behavior and cost, the proposed contracts, ownership boundaries, risk
   register and frozen evaluation plan. This system-understanding work is part
   of the scheduled workload. A preliminary adapter or demo is welcome but
   optional and is not required for interim acceptance.
2. **D1 — Inventory and capability registry.** Catalogue every production call
   site, contract, baseline model, risk class and fallback. Validate two live
   approved sources manually and the deterministic fake in CI.
3. **D2 — Typed service layer and shims.** Implement the schemas, sync/async
   gateway, provider adapters and the three compatibility seams above.
4. **D3 — Budgeted reliability engine.** Implement deadline-aware transport,
   compatibility and validation retry plus provider/model fallback with a fake
   clock and deterministic faults.
5. **D4 — Structured validation.** Version JSON Schemas and semantic validators
   for the enrolled structured call sites; preserve malformed/invalid examples
   as regression fixtures.
6. **D5 — Exactly-once usage and controls.** Record all physical attempts,
   enforce cost/token/attempt budgets, expose per-tag/per-provider totals, and
   provide enrollment flags and a kill switch.
7. **D6 — Low-risk cost policy.** Inventory spend first, then compare current
   baseline, always-cheap, always-baseline, heuristic cheap-first and the proposed
   validated cheap-first route on identical site-specific fixtures.
8. **D7 — Replay and regression report.** One offline command emits per-case
   outcomes, aggregate quality/validity/cost/latency, paired confidence
   intervals, configuration hashes and failure slices. No live LLM judge is
   part of this project.

## Evaluation protocol

- Freeze provider/model revisions, price table, prompt and schema versions,
  fixture IDs and the MetaRec commit. Network-free unit tests use the fake
  source; live sources run only under an explicit credential and spending cap.
- Build at least 150 privacy-reviewed requests for each cheap-first call site.
  Split by user/conversation or semantic template. Labels and call-site
  invariants are fixed before the locked test; an LLM judge does not create the
  gold labels.
- Compare all systems on identical requests. Count cheap, repair, retry,
  escalation and failure legs. Report enrolled-site saving and whole-workload
  saving as different denominators.
- Use paired cluster-bootstrap confidence intervals at conversation/user group
  level. Freeze the non-inferiority margin and final sample size after a pilot,
  before opening locked labels.
- Fault tests cover timeout, connection reset, 429/`Retry-After`, 5xx,
  unsupported parameters, missing usage, malformed JSON, schema-valid but
  semantically wrong JSON, invalid tool calls, provider outage and recovery.
- Run a tool-scope invariant corpus in which WP7 excludes tools. Every outbound
  request must contain the same set or a strict subset, never a superset.

## Measurable outcomes

| | Target |
|---|---|
| **Accept** | Two approved live sources pass the documented manual capability matrix; the fake source covers every error/validation state in network-free tests |
| **Accept** | 100% of inventoried production call sites have a stable policy tag, response-contract ID, risk class and tested baseline fallback |
| **Accept** | In the deterministic fault matrix, no execution exceeds its declared deadline, attempt, token or cost budget, and every case terminates with a valid `LLMResultV1` |
| **Accept** | Exactly one usage event exists for every fake physical SDK invocation and none for a pre-call rejection; aggregate token/cost totals match the attempt records exactly |
| **Accept** | On at least 500 structured fixture executions, no malformed, schema-invalid, semantically invalid or out-of-scope tool result is released; report the binomial upper bound rather than claiming universal zero risk |
| **Accept** | Unknown/high-risk tags and itinerary-bearing versions of the two low-risk tags take the baseline route in 100% of contract tests |
| **Accept** | The WP7 scoped-tool invariant has zero reintroduced tools across normal, stale-health and outage fixtures |
| **Accept** | For each enrolled site, report the paired quality–cost curve and confidence interval against current, always-cheap and always-baseline routes; released quality must satisfy the supervisor-frozen non-inferiority margin. A 25% per-site saving is the directional target, not a post-hoc pass rule; an honest null result is acceptable when every systems/safety criterion is met |
| **Accept** | Gateway-only p95 overhead is at most 10 ms on the declared fake-provider benchmark; accepted-cheap, retry, repair and escalation end-to-end p50/p95 are reported separately |
| **Stretch** | A FrugalGPT-style learned correctness scorer and calibrated threshold replaces the heuristic acceptance policy for one site |
| **Stretch** | A RouteLLM-style pre-generation router is evaluated at the same held-out quality bound |
| **Stretch** | A third live provider adapter or third low-risk call site with its own contract and locked corpus |

The 25% cost reduction is a pre-registered research target, not permission to
lower quality. Effect size, CI, eligible-traffic coverage and price sensitivity
must be reported even when the result is null.

## Workload plan (2 people)

| Phase | Weeks | Member A — providers/reliability | Member B — contracts/cost/evaluation |
|---|---|---|---|
| System understanding | S1 w1–4 | Reproduce client/compat behavior; inventory provider capabilities and retry layers | Inventory call sites/usage; reproduce baseline cost and structured failures |
| Interim Report | S1 w5–6 | Joint system map, baseline evidence, architecture/contract review and risk register; preliminary code is optional | Joint frozen fixtures, metrics, splits and evaluation plan; preliminary code is optional |
| First implementation | S1 w7–10 | Provider registry, fake adapter, sync/async gateway and budgets | Request/result schemas, JSON Schema and semantic-validator registry |
| Reliability + shims | S1 w11–13 | Retry/fallback engine and `client.py`/`llm_compat.py` compatibility | Exactly-once `llm_usage.py`, idempotency and first regression runner |
| Cost policy | S2 w1–5 | Provider/model policy, fault hardening and kill switch | Site corpora, labels, cheap-first rules and threshold pilot |
| Locked evaluation | S2 w6–10 | Live capability/latency runs under capped budgets | Paired quality-cost evaluation, CIs, price sensitivity and scope tests |
| Handover | S2 w11–13 | Operations guide and rollback demo | Reproducibility package, report and failure analysis |

Both members review safety classification, semantic validators and accounting.
The Interim Report is not extra work added on top of the schedule: S1 weeks
1–6 explicitly budget system understanding and baseline reproduction.

## Risks and safeguards

- **Hidden SDK retries defeat accounting.** This is not hypothetical: the
  default is `LLM_SDK_MAX_RETRIES=2` today. Managed clients disable them and
  make the service layer the only retry owner.
- **Valid JSON can still be wrong.** A call-site validator checks known domain,
  allowed action keys and supplied facts after JSON Schema validation.
- **Retries can multiply cost.** The next attempt is admitted only when time,
  attempt, token and cost budgets all permit it.
- **A cheap model may pass superficial checks.** Locked semantic labels and
  false-accept analysis accompany deterministic contracts.
- **Provider drift changes capability and price.** Registry and price versions
  are frozen in every report; capability smoke tests never run implicitly in
  PR CI.
- **Tool availability is not an LLM decision.** WP5 consumes WP7's catalog and
  enforces monotonic removal.
- **Logs can expose private text.** Attempt events contain hashes, sizes,
  contract status and usage by default, not raw messages or outputs.

## Coding agents vs independent thinking

Coding agents can scaffold adapters, schemas, fake clients, parsers and metric
code. They cannot decide which calls are safe to route cheaply, invent gold
semantic labels, infer provider terms, or justify a retry/cost policy. The viva
focuses on those decisions, counterexamples and failure analysis.

## Boundary

Work is centred on a self-contained LLM management module plus backward-
compatible changes to `client.py`, `llm_compat.py`, `llm_usage.py` and reviewed
call-site metadata. Do not change recommendation ranking, provider-tool
selection, prompts merely to improve the experiment, itinerary logic or solver
behavior. WP7 scopes tools; WP8 observes events. See the
[collection-wide rules](../README.md).

## Reading list

| Reference | Read it for |
|---|---|
| Chen, Zaharia, Zou, **FrugalGPT: How to Use Large Language Models While Reducing Cost and Improving Performance**, 2023 — [local PDF](papers/frugalgpt.pdf); [arXiv:2305.05176](https://arxiv.org/abs/2305.05176) | Learned correctness scoring and a cost-quality frontier; learned routing is stretch here |
| Ong et al., **RouteLLM: Learning to Route LLMs with Preference Data**, 2024 — [local PDF](papers/routellm.pdf); [arXiv:2406.18665](https://arxiv.org/abs/2406.18665) | Pre-generation routing under a quality constraint; stretch comparison |
| Dean & Barroso, **The Tail at Scale**, 2013 — [local PDF](papers/the-tail-at-scale.pdf); [CACM](https://cacm.acm.org/research/the-tail-at-scale/) | Tail latency and why duplicate work needs an explicit cost/load budget |
| Brooker, **Timeouts, Retries, and Backoff with Jitter** — [AWS Builders' Library](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/) | Deadline-aware retry, idempotency, retry amplification and jitter |
| JSON Schema, **2020-12 Specification** — [official specification](https://json-schema.org/specification) | Portable structural validation; it does not replace semantic validation |

# WP8 · 将 LangGraph 推荐链路可视化接入 Debug Arena

**简体中文** | [English](README.md)

> 遇到不熟悉的术语，请查阅[统一术语表](../README-zh.md#术语表)。

| | |
|---|---|
| **团队人数** | 2 人 |
| **难度** | 中等 → 有挑战（●●●●○） |
| **能够培养的能力** | 异步执行追踪、LangGraph callback、版本化 API 设计、隐私友好的可观测性、交互式图可视化与可复现实验 |
| **现有 baseline** | Debug Arena 已有的 run 列表、event/artifact 视图、原始 JSON 与 1.5 秒轮询 |
| **核心指标** | trace 正确性、父子关系覆盖率、业务行为零变化、采集开销、脱敏/大小约束合规性和 run diff 正确性 |

## 背景与为什么值得选择

推荐 Agent 在向用户给出结果之前会经过许多决策。把一次执行画成可交互的链路，可以把原本不透明的运行过程变成容易理解的故事：系统走了哪个分支、哪个节点最慢、故障从哪里开始，以及两次运行为什么不同。这类工作把后端系统、数据契约与以人为中心的界面设计结合在了一起。

这个项目不只是“做一个 dashboard”。学生将学习如何表达异步执行中的父子关系，如何在不重复执行任务的前提下观测真实程序，如何呈现有用的状态变化而不泄露私人数据，以及如何验证可视化内容确实忠实于底层运行。最终成果会是一个接入真实 Agent 系统、适合作为个人作品展示的调试功能。

MetaRec 已经具有内部 Debug Arena，因此学生可以从真实 baseline 出发，把时间投入到更深入的可观测性和信息设计，而不必从零重建管理端应用。

## 当前 baseline：已有用途，但不是真正的节点 trace

- `MetaRec-ui/src/ui/DebugArena.tsx` 已能创建、列出和打开 debug run，展示状态、events、artifacts 与原始 JSON，并请求解释。run 进行时，浏览器每 1.5 秒读取一次记录。
- `MetaRec-backend/internal/debug/router.py` 当前轮询 task projection，并记录 `status`、`progress`、`message` 和 `stage` 等变化。这些是**粗粒度 task/debug events**。
- 现有记录不包含 compiled graph topology、可靠的 LangGraph 节点开始/结束事件、nested graph instance、callback run 父子关系、有序的节点状态 diff 或实际执行路径视图。

因此，现有 Debug Arena 是需要扩展的 baseline，而不是已经完成的 LangGraph node trace。本项目的核心传输仍可采用轮询。“Trace”在本项目中指下文定义的、忠实且版本化的节点/run 数据，而不是简单地更快传输现有粗粒度状态快照。

后端当前固定使用 `langgraph==1.1.10`，并以 `ainvoke` 执行 graph。LangGraph 官方文档同时介绍了包含 subgraph namespace 的低层 streaming，以及更新的 typed event-streaming 模型。这些文档用于指导事件语义，但核心项目必须适配经过审查的仓库版本，不能把未说明的框架升级隐藏为前置条件。

## 问题定义

为 MetaRec 增加一个 opt-in LangGraph trace collector，并在现有 Debug Arena 中接入相互联动的 DAG、timeline、node details 和两次 run 对比。collector 必须只观察一次真实推荐执行，保留静态 topology 与动态父子关系，以原子方式分配事件 sequence，生成受限且经过 allowlist 的 state diff，并且只持久化已脱敏的 debug 数据。

系统仍然只作为内部管理员功能。当 graph tracing 关闭时，推荐行为和所有现有 API 输出保持不变。现有 polling 是必做交付路径；Server-Sent Events（SSE）仅为 stretch work。

## 研究问题

1. 基于 callback 的采集能否在并发、故障和取消条件下，正确重建跨 nested MetaRec graph 的实际路径、顺序和父子关系？
2. 怎样设计有边界的 state diff 与 redaction，才能给开发者提供足够证据，同时不暴露 prompt、provider payload、credential 或用户 profile？
3. 相互联动的 DAG、timeline、node drawer 和 run diff 能否可靠地呈现结构与耗时差异，同时保留现有 Debug Arena 工作流？

## 不可违反的约束

1. **一次业务执行。** instrumentation 只能观察现有 graph invocation。绝不能针对同一个请求先运行 `astream`/`stream_events`，再运行一次 `ainvoke`。必须用 side-effect counter 测试证明这一点。
2. **显式传播。** 同一个、经过审查的 `RunnableConfig`/callback context 必须传入所有 root 和 nested `ainvoke`；不能只依赖隐式 task-local context。
3. **不改变语义。** tracing 不得改变 prompt、tool、provider 参数、routing、ranking、retry、checkpoint、recommendation item 或公开 response shape。
4. **落盘前即安全。** allowlisting、redaction 和大小限制必须发生在 event 到达磁盘、API response、UI 或 explanation endpoint 之前。
5. **关闭即不存在。** feature flag 默认关闭。关闭时，现有请求和响应必须 byte-for-byte 兼容，并且不能持久化 graph trace。
6. **Polling 是核心。** UI 使用现有 polling lifecycle，并依据 sequence cursor 增量读取 event。SSE 不能掩盖缺失或错误的 trace contract。

## 范围与接入边界

允许修改的范围仅包括小型 trace module、经过审查的 graph runner config 传递、internal debug storage/API、Debug Arena types/components 以及测试。当前 graph invocation 清单为：

先看第三列——它决定了每个 runner 需要多少管道工作。

| Runner | 谁调用它 | 目前传给 `ainvoke` 的 config |
|---|---|---|
| `graphs/request_orchestrator.py` | `service.py` | `{"configurable": {"thread_id": ...}}` —— 要**合并**，不要替换 |
| `graphs/task_graph.py` | `service.py` | `{"configurable": {"thread_id": ...}}` —— 要**合并**，不要替换 |
| `graphs/routing_graph.py` | orchestrator 的某个 node 内部 | **没有** —— 需要你新增参数 |
| `graphs/generic_graph.py` | `service.py` | **没有** —— 需要你新增参数 |
| `graphs/restaurant_graph.py` | `service.py` | **没有** —— 需要你新增参数 |

也就是说五个 runner 里有三个今天是 `await graph.ainvoke(state)`，压根没有第二个
参数。对这三个来说，"合并 trace config" 实际含义是"从调用方一路把一个可选 config
参数传下来"，会动到 `service.py` 和 `request_orchestrator.py` 的函数签名。请把这
部分管道当成正经工作量来排期，不要当细节。

**这些不是 LangGraph subgraph。** 五张图各自独立编译，由普通 Python 代码调用，
没有任何一张被注册为另一张图里的 node。这意味着 LangGraph 自带的 subgraph 机制
——streaming API 上的 `subgraphs=True`、带点的 namespace 路径——**不会**帮你把它们
串起来。父子关系只能来自 callback 的 `run_id`/`parent_run_id`
链，加上你自己传播的 config。

它们之间的关系也不一样，你的 parent/child 覆盖率指标要区分清楚：
`routing_graph` 确实运行在 orchestrator 的一个 node **内部**，因此有真实的父
node run；而 `restaurant_graph` 和 `generic_graph` 是从 `service.py` 在某个 task
之下启动的，它们是 task 之下的**兄弟**，不是任何 node run 的子节点。不要给它们
伪造一个 node 父节点。

每一个当前或未来新增的 nested `ainvoke` 都必须经过同一个已审查 helper，或显式传递相同 trace config。helper 在合并 tracing callbacks/metadata 时，不得覆盖 checkpointer `thread_id` 或其他业务 config。独立调用的 child graph 获得新的 `graph_instance_id`：存在父 node run 时链接到它，否则链接到所属 task。

团队不得重构推荐逻辑、添加 hosted LangSmith 依赖、建设通用分布式 tracing 平台，或修改 itinerary constraint/solver 行为。若 callback chain 已经暴露通用 LLM/tool 生命周期，可以把它们表示为仅含 metadata 的 child event；原始 prompt、response 与 provider record 均不在范围内。

## 完整输入输出契约

JSON Schema 2020-12 是规范性表示。以下所有 object 均拒绝未知 top-level field，使用 UTC RFC 3339 时间戳，并使用 opaque ID 而非用户文本。需提交 JSON Schema，并确保 TypeScript/Python 的生成类型或人工校验类型与其一致。

### 1. Debug run trace 输入：`GraphTraceConfigV1`

现有 `POST /internal/debug/behavior-tests` request 新增一个 optional field：`graph_trace_config`。现有 request 字段和 start response 均不变化。字段缺失表示不请求 graph trace。若 server feature 已关闭但请求仍提供该字段，server 必须返回 typed `graph_trace_disabled` error，而不能静默宣称已经采集。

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

| 字段 | 必填 | 语义 |
|---|:---:|---|
| `schema_version` | 是 | 常量 `graph-trace-config/1.0` |
| `enabled` | 是 | 必须为 true 才请求采集；不能绕过 server feature flag 或管理员检查 |
| `capture` | 是 | 五个 key 全部必填；`child_events` 为 `none` 或 `tool_llm_metadata`（包含下文类型化 WP5/WP7 adapter），`state_diff` 为 `none` 或 `allowlisted_node_update` |
| `redaction_policy_id` | 是 | server 注册的 policy；request 不能自行定义或扩大 allowlist |
| `limits` | 是 | 正整数请求限制；超过示例中的 hard cap 时 server 必须拒绝，并可采用更低的 deployment cap |
| `retention_days` | 是 | 1–30 的整数；默认 7 天，任何请求都不能超过 deployment maximum |
| `correlation` | 否 | 只允许 `fixture_id` 和 `case_id`，各自匹配 `[A-Za-z0-9._-]{1,64}`；不得包含用户或 conversation 文本 |

通过现有“track task”流程追踪一个已经运行的 task，不能恢复过去的 node event。如果 task 开始时已经启用 trace，则可附着到该 trace；否则 UI 必须显示 `trace_unavailable`，不能根据 coarse status record 编造路径。

### 2. 原子 event 输出：`GraphRunEventV1`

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

规范性规则：

- `event_type` 为 `graph_start`、`graph_end`、`node_start`、`node_end`、`tool_start`、`tool_end`、`llm_start`、`llm_end`、`error`、`policy_start`、`policy_end` 或 `trace_truncated`。`status` 为 `running`、`completed`、`error`、`cancelled` 或 `incomplete`。Policy event 是有界、类型化的 WP5/WP7 adapter child，不是虚构的 LangGraph node visit。
- `sequence` 从 1 开始，按每条 trace 接受 event 的顺序原子分配。它是稳定的 UI/polling cursor，并不表示并发任务在因果上串行。因果关系由 `run_id`/`parent_run_id` 与 graph instance link 表达。
- 同一 lifecycle start/end pair 共用一个 `run_id`；该 lifecycle 的 terminal `error` 沿用同一个 `run_id`，不能另造第二个 child span。未知 parent 必须标记为 incomplete，不能静默挂到其他 parent。
- `timestamp_utc` 用于展示。duration 使用 process-local monotonic clock；start event 的 `duration_ms` 为 null，匹配的 end event duration 必须非负。
- `state_diff.basis=node_input_to_update` 比较该 node 实际看到的 allowlisted input 与其返回的 allowlisted update。对于并行 branch，它不声称代表全局串行 state。只有存在明确 deletion/checkpoint fact 时才填充 `removed`，不能根据 update 中缺失字段进行推断。
- summary、diff、metadata 与 error value 使用有界 safe-value grammar：null/boolean/有限 number、有界 string、有界 list 或有界 object。原始 prompt、model response、provider payload、cookie、authorization header、credential、完整 profile 与 conversation transcript 均为非法输入。
- Redaction 与 truncation marker 是数据，而非 UI 猜测。达到 trace limit 时，collector 必须预留一个 `trace_truncated` event 的空间，记录 dropped count，并停止接受普通 event。

下表是规范性的 required/null matrix。“触发它的 node run”指包围该操作的 graph-node lifecycle；该 node 的 `run_id` 必须成为 child event 的 `parent_run_id`。Tool、LLM 与 policy event 不能因为找不到 node parent 就直接挂到 graph root。

| Event type | `graph_instance_id` | `node_id` | `run_id` | `parent_run_id` | `runnable_type` |
|---|---|---|---|---|---|
| `graph_start` / `graph_end` | 必填 | null | 必填，pair 共用 | 只有 root graph 可为 null；nested graph 使用调用它的 node run | `graph` |
| `node_start` / `node_end` | 必填 | 必填，使用稳定 topology node ID | 必填，pair 共用 | 必填，使用 containing graph run | `graph_node` |
| `tool_start` / `tool_end` | 必填 | 必填，使用触发它的 node ID | 必填的 child-span ID，pair 共用 | 必填，且必须恰为触发它的 node run | `tool` |
| `llm_start` / `llm_end` | 必填 | 必填，使用触发它的 node ID | 必填的 child-span ID，pair 共用 | 必填，且必须恰为触发它的 node run | callback-native 调用使用 `llm`；WP5 physical attempt 使用 `llm_attempt_adapter` |
| `policy_start` / `policy_end` | 必填 | 必填，使用触发它的 node ID | 必填的 child-span ID，pair 共用 | 必填，且必须恰为触发它的 node run | `policy`；WP7 scope decision 使用 `tool_scope_adapter` |
| `error` | 从失败 lifecycle 继承且必填 | 只有 graph-level failure 可为 null；否则使用失败/包围它的 node ID | 必填，沿用失败且尚未闭合的 lifecycle ID | 从该 lifecycle 继承；只有 root-graph failure 可为 null | 与失败 lifecycle 相同的 allowed value |
| `trace_truncated` | 已知时使用 root graph instance，否则为 null | null | null；这是 collector marker，不是 lifecycle span | null | `trace_system` |

`runnable_type` 始终存在且不得为 null。完整 v1 enum 为 `graph`、`graph_node`、`tool`、`llm`、`policy`、`llm_attempt_adapter`、`tool_scope_adapter` 和 `trace_system`。若 tool/LLM/policy callback 无法链接到触发它的 node run，collector 必须把它记为 incomplete，或在保留 dropped accounting 的情况下丢弃；不得编造 parent。`trace_truncated` 按设计可以没有 node 和 callback run identity。

每条 event 都必须包含上例中的全部 top-level key；不可用的 value 必须显式为 null，而不能省略。`input_summary` 与 `output_summary` 为 null，或 `{keys: string[], bytes: integer, value_types?: object, item_count?: integer, omitted_count?: integer}`。`metadata` 只允许 optional key `domain`、`tool`、`model`、`attempt`、`task_id`、`llm_attempt`、`tool_scope` 与 `tool_health`；identifier 必须是有界 safe ID，`attempt` 是正整数。后三个 nested extension object 使用下面冻结的 sanitized schema。`error` 为 null，或 `{code, error_class, safe_message, retryable}`。`state_diff` 为 null，或上例中严格的 `{basis, added, changed, removed, omitted}` object，其中 changed entry 为 `{before: SafeValue, after: SafeValue}`，omitted entry 为 `{path, reason}`。`redaction` 始终必填，使 consumer 能够知道可见数据由哪条 policy 产生。

- `llm_attempt` 为 null 或 `{request_id, attempt_id, provider_id, model_id,
  policy_leg, outcome, validation_status, total_tokens, cost_usd,
  pricing_snapshot_id, provider_price_table_version}`。它出现在 WP5 adapter 的
  `llm_start`/`llm_end`；只在 end 可知的值在 start 中为 null。
- `tool_scope` 为 null 或 `{catalog_id, health_snapshot_id, policy_version,
  eligible_tool_names, excluded:[{name, reason_code}]}`。Name/reason 使用 allowlist，
  collection 受统一 bounds 限制。
- `tool_health` 为 null 或 `{provider_id, state, reason_code, checked_at,
  expires_at}`，绝不包含 probe body、credential 或 account quota。

### 3. 可轮询 trace 输出：`GraphTraceV1`

`GET /internal/debug/behavior-tests/{run_id}/graph-trace` 接受 `after_sequence`（整数，默认 0）和 `limit`（1–500 的整数，默认 200）。单个 response 最大为 512 KiB。同一个 contract 同时表示进行中的 page 与最终 trace。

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

`status` 为 `running`、`completed`、`failed`、`cancelled` 或 `incomplete`。静态 `definitions` 展示可能存在的 node/edge；动态 `instances` 与 events 展示实际执行内容。edge 为 `normal` 或 `conditional`；condition label 必须是稳定且安全的 label，不能是 executable source 或用户数据。nested graph instance 同时通过 `parent_graph_instance_id` 和 `parent_node_run_id` 建立链接。process crash 可能留下含 unmatched start 的 `incomplete` trace，UI 必须如实显示。

示例中的全部 top-level field 均为 required；run 仍在进行时，`summary.completed_at` 与 `summary.duration_ms` 可以为 null。topology definition 包含 `graph_definition_id`、`name`、`nodes` 和 `edges`。每个 node 为 `{node_id, label, kind}`，其中 `kind` 为 `start`、`end`、`node`、`tool` 或 `llm`；每条 edge 为 `{source, target, kind, label?}`。每个 dynamic instance 严格包含示例中的七个 field。`events` 是只含本次所请求 page 的有序 `GraphRunEventV1[]`。`event_window` 告诉 client 如何请求下一页。`summary` 与 `redaction_summary` 中的 count 针对完整 trace，而非仅针对返回 page。topology 与 event byte 都计入 trace 和 response limit。

### 4. Run diff 输入与输出

comparison endpoint 接受 `GraphTraceDiffRequestV1`：

```json
{
  "schema_version": "graph-trace-diff-request/1.0",
  "left_trace_id": "opaque-left-id",
  "right_trace_id": "opaque-right-id",
  "granularity": "definition_aggregate",
  "duration_tolerance_percent": 10
}
```

`granularity` 是 core 固定值 `definition_aggregate`。`duration_tolerance_percent` 是 0–100 的有限 number。两个 trace ID 都必须存在、尚未过期，并可由当前 authenticated administrator 访问。返回：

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

上例中的全部 output field 均为 required。`compatibility_warnings` 包含有界 `{code, message}` object。四个 topology/visited array 只包含 `{graph_definition_id, node_id}`。某侧 node 不存在时，其 side 为 null；否则包含 `status`、非负 `invocation_count` 和 nullable aggregate `duration_ms`。`aggregation` 为 `definition_aggregate`；`comparison` 为 `equal`、`different` 或 `not_comparable`。Node 按 `graph_definition_id + node_id` 匹配，绝不能按 event sequence 或 display label 匹配。对于 repeated/nested/loop execution，`invocation_count` 统计全部 start，`duration_ms` 是所有 matched completed end duration 之和。Aggregate status 使用冻结顺序 `error > cancelled > incomplete > completed`；changed-state path 取 set union，不假装逐 invocation 配对。UI 必须标注这是 definition-level aggregate。Left duration 为 null 或 0 时，`duration_delta_percent` 为 null。被 policy 隐藏的 value 报告为 `not_comparable`，不得从不安全存储读取。使用稳定 graph-instance path + occurrence key 的 per-instance diff 属于 stretch，core 不能静默近似。

## 采集与持久化设计

1. **Topology registry。** 从每个 compiled graph 提取经过审查的 node/edge metadata，并为每个 definition 提供稳定的版本化 ID。conditional topology 表示可能路径；只有 event 才能把路径标为 visited。
2. **Collector。** 实现与 LangChain/LangGraph 兼容的 callback handler，把 graph、chain/node、tool 和 LLM lifecycle callback 映射为 `GraphRunEventV1`。`ContextVar` 可作为 correlation 备用手段，但显式 `RunnableConfig` 传播才是事实来源。Trace context active 时，小型 `TraceEventSinkV1` 还接收 WP5/WP7 已类型化的 metadata。WP5 physical-attempt start/end 映射为 `llm_start`/`llm_end` 且 `runnable_type=llm_attempt_adapter`；WP7 scope decision start/end 映射为 `policy_start`/`policy_end` 且 `runnable_type=tool_scope_adapter`；普通 provider retrieval 仍为 `tool_start`/`tool_end`，可附 `tool_health`。Adapter event 以当前 graph/node run 为 parent。WP5/WP7 拥有 decision/source schema；WP8 只负责 validation、bounding、redaction、sequence、storage 和 display。Tracing off 时 sink 为 no-op，且不能同步影响 source operation。
3. **单次 invocation helper。** 引入一个 helper，把 collector 合并进现有 config，并且只调用一次 `ainvoke`。五个经过审查的 graph runner（包括 nested call）全部使用该 helper。若 production `ainvoke` 绕过已审查的 helper/config path，guard test 必须失败。
4. **安全 state differ。** 在 node start/end 时，只投影 server allowlist 中的 state field，完成 sanitization 与 bounds 后，再比较 node input 和返回 update。非 allowlisted value 默认表示为 omission marker，而不是可能带来不必要关联的 hash。
5. **原子 store。** sequence 分配和 append 必须处于同一个 per-trace critical section 或 transaction 中。并发 callback 不得执行无锁 read-modify-write。条件允许时持久化 terminal marker；restart 后将 unmatched start 恢复为 `incomplete`。
6. **分页 API。** 只返回 supplied sequence cursor 之后的 event。UI 可保持现有 1.5 秒 cadence，run 终止后退避，并持续读取至 `has_more=false`，且不能重排或重复 event。

### 现有存储满足不了设计第 5 条（Atomic store）——请按"要换掉它"来排期

第一周就把 `internal/debug/router.py` 里的 `DebugTraceStorage` 打开看。它是
**一个 run 一个 JSON 文件**，放在 `MetaRec-backend/debug_traces/<run_id>.json`，
而且每次写入都是整文件 `json.dump`。`append_event()` 和 `update()` 都是
load → 改 → `save()`，而那把 `threading.Lock` 只锁住了 `save()` 这一半，
所以 read-modify-write 实际上是没有保护的。而且它是 `threading.Lock`，
只在单进程内有效。

有两个后果请在设计之初就绕开，别等到跑并发测试时才发现：

- **开销。** 一条 5,000 event 的 trace 这样存，等于每来一个 event 就重写一遍整个
  文件，随 event 数量呈平方增长。而你自己的验收标准是 50 个并发 traced run
  ——整文件重写扛不住。你想要的形状是 append-only 事件日志（一 event 一行，
  以 `(trace_id, sequence)` 为键），底层用 Postgres 或每条 trace 一个独立的
  append-only 文件都行。这样 sequence 分配和追加就变成一次被保护的操作，
  而不是 read-modify-write。
- **持久性。** `debug_traces/` 位于容器文件系统上，而部署目标是 Hugging Face
  Docker Space——它的文件系统会在 48 小时休眠/唤醒周期以及每次 rebuild 时被清空。
  因此 1–30 天的 `retention_days` 在部署环境里是当前存储根本兑现不了的。
  要么把 trace 放进 Postgres、和应用其他状态放在一起；要么在报告里明确写出
  "retention 仅限本地，部署的 Space 只保留到下次重启"。**不要承诺一个你交付不了的
  30 天保留期。**

LangGraph 官方 [Event streaming 文档](https://docs.langchain.com/oss/python/langgraph/event-streaming)介绍 typed projection 与 nested stream；官方 [Streaming 文档](https://docs.langchain.com/oss/python/langgraph/streaming)介绍 updates、tasks、debug mode 与 subgraph namespace。它们是设计参考，并不允许把一个 graph 执行两次。在仓库当前固定版本下，基于现有 `ainvoke` path 的 callback/config capture 是核心方案。只有在经过审查、能返回相同业务输出并且替换而非陪跑 `ainvoke` 时，才可以研究 single-pass streaming migration。

## Debug Arena 体验

保留现有 run list、event/artifact panel、原始 JSON 和 explanation，并增加四个相互联动的视图：

1. **DAG。** 展示带 nested graph group 的静态 topology。node 使用颜色与 icon/text 同时区分 not visited、running、completed、error、cancelled 和 incomplete。conditional edge 需要不同视觉样式。
2. **Timeline。** 按 `sequence` 展示 event，支持 graph/node/type/status filter、duration bar 和 parent indentation。选择 event 时，高亮相应 DAG node 与 graph instance。
3. **Node drawer。** 展示安全 input/output summary、allowlisted state diff、duration、error、invocation count、parent/children，以及明确的 redacted/truncated/omitted marker。不得暗示 omitted value 为空。
4. **Run diff。** 使用稳定 definition/node ID 比较两条 trace。高亮 branch、status、invocation-count、timing 与安全 state-path 差异；schema、policy、incomplete 或 truncated 不一致时显示 warning。

graph 必须支持 keyboard selection、可读的 focus order 和非颜色 status cue。若 layout 失败，timeline/raw JSON 仍需作为可用 fallback。polling 足以通过验收：在本地测试环境中，新运行 event 通常应在两个 polling interval 内出现。带 resume cursor、back-pressure 和断线恢复的 SSE 属于 stretch work。

## 安全、脱敏、大小限制与 retention

- 只有 `DEBUG_UI_ENABLED` 与新增的 `DEBUG_GRAPH_TRACE_ENABLED` 同时为 true 时才可使用；后者默认 false。所有 trace/list/diff/delete route 均复用现有管理员认证与 role 检查。猜中 run ID 不能绕过授权。
- redaction pipeline 顺序为 allowlist → denied-key rule → value-pattern rule → structural limit。seeded test 覆盖 authorization/bearer value、API key、cookie、password/secret、email address、phone number 和稳定 user identifier。通过这些 fixture 不能被表述成“能够识别所有 PII”。
- 不存储 raw prompt/response、provider payload、完整 user/conversation object、checkpoint 或原始 exception string。error 使用经过审查的 code、class 和有界安全 message。explanation endpoint 只能接收已经 sanitized 的 trace。
- hard cap 为每条 trace 5,000 events、每条 event 16 KiB、每条 trace 持久化 2 MiB、每个 string 512 字符、每个 collection 50 members、nesting depth 6。每个 API page 最多 500 events 且不超过 512 KiB。deployment 可以设定更低限制。
- 默认 retention 为 7 天，hard maximum 为 30 天。必须提供 scheduled/start-up expiry cleanup 与管理员 delete action。trace 存储 `expires_at`；删除 trace 后同时删除 events 与 diff access。
- storage 仅位于经过审查的本地 deployment。core work 不会把 trace 或 payload 发送给 hosted observability service。

## 交付内容

1. **D0 — Interim Report（必做）。** 记录当前 request、orchestrator、routing、task/domain graph 与 Debug Arena flow；盘点所有 production graph definition 和 `ainvoke` site；复现 coarse polling baseline；定义 v1 contract、redaction threat model、ownership boundary、fixture plan、metrics 和 risk register。系统理解是已排期且需要考核的 workload。preliminary collector、一条 synthetic trace fixture 或 static UI mock 均可以提交，但属于可选内容，不是 Interim 通过条件。
2. **D1 — Contract 与 fixture corpus。** 提交 JSON Schema、Python 与 TypeScript type、contract test、稳定 topology ID，以及 deterministic nested/parallel/failure/cancellation fixture。
3. **D2 — Collector 与传播。** callback collector、安全 state differ、monotonic timing、atomic sequencing，以及传递到所有 root/nested graph runner 的 reviewed single-invocation helper。
4. **D3 — 安全 trace storage/API。** atomic bounded append、incomplete-run recovery、paged polling cursor、auth、feature flag、delete、retention 与 schema-version 处理。
5. **D4 — 联动 visual explorer。** 将 DAG、timeline 与 node drawer 接入现有 Debug Arena，完整处理 loading、empty、truncated、incomplete 和 error state，并保留 raw JSON fallback。
6. **D5 — Run diff。** 稳定 node matching、structural/status/count/timing/state-path comparison、compatibility warning 与 deterministic diff fixture。
7. **D6 — Evaluation 与 handover。** correctness、concurrency、security、no-behaviour-change 与 overhead 结果；operator guide；rollback demo；以及简洁的 failure analysis，而非只提交截图。

## 评测协议

### A. Trace fidelity

- 采集前冻结 labelled fixture manifest。每个 manifest 列出 graph definition、possible topology、expected visited node、parent link 与 lifecycle event。
- 覆盖 simple branch、nested graph、repeated node、parallel node、tool/LLM stub、exception、timeout、cancellation、truncation 和 process-restart incomplete trace。
- 断言 one root、parent reference 有效、无 parent cycle、每个已完成 run 恰有一个 start 且最多一个 terminal event、monotonic duration 非负、sequence 原子递增。在配置 limit 以内，fixture sequence 必须连续且不能丢 event。
- 至少并发运行 50 条 traced request，证明 trace ID、graph instance、parent、sequence allocator 与 state snapshot 不会跨请求泄漏。

### B. 行为与性能

- 使用 deterministic fake LLM/tool adapter。逐字节比较 tracing off/on 的 output，包括 public response 和持久化 business result。
- 为 graph node 设置 side-effect counter。每条测试 request 在 tracing off、on、failed 和 cancelled 情况下都只能增加一次。
- warm-up 后，各 mode 至少执行 100 次 paired run。报告 median/p95 runtime、trace size、event count 与 dropped count。单独测量 feature flag 关闭时的 no-op path。

### C. 安全与 UI 正确性

- 在 key、value、nested collection、exception 和 oversize field 中植入所有声明的 secret/PII pattern。检查 persisted bytes 与 API/UI payload，而不只是 sanitizer 返回值。
- component/integration test 验证 polling cursor 无 gap/duplicate、DAG/timeline selection 同步、status accessible、truncated/incomplete state 表达诚实，以及 run-diff output 稳定。
- 测试 expired/deleted trace、non-admin access、disabled flag 与 guessed ID。

## 可量化验收标准

| | 目标 |
|---|---|
| **Accept** | 盘点出的 5 个 production `ainvoke` site 及其 nested call 100% 使用 reviewed config/helper；guard test 能发现新增 bypass |
| **Accept** | 每个 limit 以内的 labelled fixture 都具有完全符合预期的 visited node 与 lifecycle count、one root、100% valid parent reference、无 cycle、连续 sequence 且零 event 丢失 |
| **Accept** | 至少 50 条并发 run 中不存在跨 trace 的 parent、sequence 或 state 泄漏 |
| **Accept** | deterministic recommendation/public output 在 tracing off/on 时 byte-identical，且每个 side-effect fixture 恰好执行一次 |
| **Accept** | 所有 seeded sensitive pattern 均不会出现在 persisted/API/UI bytes 中；raw prompt、response、provider payload 和完整 profile 在结构上不可存储 |
| **Accept** | 所有 oversize fixture 均符合声明的 per-value/event/trace/page cap，产生诚实 truncation metadata，并保持 UI 响应 |
| **Accept** | polling 过程中 DAG、timeline 与 drawer 始终联动；本地测试中，新 event 在两个 1.5 秒 polling interval 内出现 |
| **Accept** | Definition-aggregate run diff 与冻结的 structural、status、invocation-count、summed-duration 和 safe-state-path-union fixture 完全一致，明确标注 aggregation，并诚实报告不可比较数据 |
| **Accept** | 100 次 warm paired run 后，开启 tracing 的 median overhead 不超过 5%，p95 overhead 不超过 10%（在声明的 fake-adapter 环境中）；另行报告 disabled no-op path |
| **Accept** | feature flag、administrator authorization、expiry cleanup 与 explicit deletion 通过 integration test；flag 关闭时现有 API output 不包含新 field |
| **Stretch** | SSE delivery，支持类似 `Last-Event-ID` 的 resume、back-pressure、dropped-event accounting 与 polling fallback |
| **Stretch** | single-pass 迁移到兼容的 LangGraph typed event-stream API，保持业务 output 相同且绝不进行第二次 invocation |
| **Stretch** | 使用书面化 stable graph-instance path 与 occurrence key 的 per-instance run diff，覆盖 repeated/looped subgraph |

即使未达到某项性能目标，严谨的负面结果仍具有分析价值，但不能算作通过该验收行。团队不得在看到结果后删除 slow/error fixture。

## 两人工作计划

| 阶段 | 周次 | 成员 A — backend/trace | 成员 B — visualisation/evaluation |
|---|---|---|---|
| 系统理解 | S1 w1–4 | 梳理 graph/config/callback path 与当前 debug storage；复现 nested/concurrent baseline | 梳理 Debug Arena/API/types 与 1.5 秒 polling；定义 visual task 和 baseline fixture |
| Interim Report | S1 w5–6 | 共同完成系统图、v1 contract、threat model、传播清单与 risk register；preliminary collector 可选 | 共同完成 UI information model、fixture/metric plan 与评测协议；static mock 可选 |
| Contract + collector | S1 w7–10 | Schema、topology ID、callback collector、安全 differ 与 deterministic clock | TypeScript contract parity、fixture inspector、初版 DAG/timeline component |
| Integration + storage | S1 w11–13 | 把 single-invocation helper 接到所有 nested `ainvoke`，实现 atomic append、paging、flag/auth/retention | polling cursor 集成、node drawer、loading/error/truncation state 与 accessibility |
| Run diff + hardening | S2 w1–5 | incomplete recovery、concurrency、size/security 与 compatibility test | two-run diff、稳定 node matching、layout stability 与 component test |
| Locked evaluation | S2 w6–10 | fidelity、no-double-run 与 overhead 实验 | UI/diff correctness、redaction inspection 与可复现结果可视化 |
| Handover | S2 w11–13 | operator/rollback guide 与 backend report | frontend guide、final demo、failure analysis 与 report integration |

成员 A 负责 collector correctness 与安全 persistence；成员 B 负责联动 visual explorer 和 deterministic diff/evaluation tooling。两人共同负责 contract、隐私决策、integration review 与最终评测。Interim Report workload 已明确安排在第一学期第 1–6 周，不是额外叠加在实现之外的工作。

## 风险与防护

- **Callback 在 nested boundary 丢失。** 向每个 runner 显式传递同一 config，保留已有 config key，并维护覆盖 production `ainvoke` call 的 repository guard test。
- **Instrumentation 重复执行任务。** 一个 helper 独占 invocation；side-effect counter 覆盖 success、failure 与 cancellation。
- **并发 event 损坏 JSON record。** sequence allocation 与 append 共用同一 lock/transaction；restart fixture 暴露 unmatched start，而不是重写历史。
- **State diff 变成数据泄漏。** 比较前先投影 allowlisted state，省略未知 value，落盘前 sanitize，并测试 stored byte。hash 并不是通用隐私方案。
- **把 topology 错当成 execution。** possible edge 与 visited event 使用分离字段和分离 visual encoding。
- **把 sequence 错当成 causality。** UI 使用 parent link 表示因果，只用 sequence 表示 accepted-event order/polling。
- **大 trace 使 UI 卡顿。** server 强制 bounds，按 cursor 分页，长 timeline 使用 virtualisation，nested group lazy render。
- **框架文档发生变化。** 固定测试版本与 contract；单独记录任何升级，并证明仍是相同 output 的单次执行。
- **tracked task 没有历史 trace。** 显示 `trace_unavailable`；不能从 coarse task status 重建虚构 node。

## Coding Agent 与独立思考

Coding agent 可以辅助搭建 schema、callback adapter、graph component 和 test fixture，但不能决定哪些 state 可以安全展示，不能自动证明 event tree 在因果上忠实，也不能替学生选择并发 diff 的诚实语义或解释 overhead/privacy failure。答辩将重点检查这些设计决策、反例和测量证据。

## 阅读材料

| 资料 | 阅读目的 |
|---|---|
| Sigelman 等，**Dapper, a Large-Scale Distributed Systems Tracing Infrastructure** — [`papers/dapper.pdf`](papers/dapper.pdf) | 理解 trace/span 身份、父子关系与低开销 instrumentation；本题不要求复刻 Google 的分布式系统 |
| LangGraph，**Event streaming** — [官方文档](https://docs.langchain.com/oss/python/langgraph/event-streaming) | typed projection、state/output/subgraph stream，以及 event streaming 与低层 stream mode 的区别；同时比较文档版本与仓库固定版本 |
| LangGraph，**Streaming** — [官方文档](https://docs.langchain.com/oss/python/langgraph/streaming) | `updates`、`tasks`、`debug`、v2 stream part、subgraph namespace，以及 async code 中显式 config 的注意事项 |
| Heer、Kong 与 Agrawala，**Sizing the Horizon: The Effects of Chart Size and Layering on the Graphical Perception of Time Series Visualizations**，CHI 2009 — [DOI](https://doi.org/10.1145/1518701.1518708) | 用证据指导 timeline scale 与 layering，而不是增加装饰性复杂度 |
| OWASP，**Logging Cheat Sheet** — [官方指南](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html) | diagnostic record 的敏感数据排除、sanitisation、access control、retention 与安全失败处理 |

## 边界

本项目可以进行经过审查、低侵入的修改，但目的仅限于采集和展示 LangGraph execution metadata。不得改变推荐语义，不得重复执行 graph，不得向非管理员开放 tracing，不得存储原始敏感 payload，也不得要求 hosted observability product。请同时遵守[项目集通用规则](../README-zh.md)。

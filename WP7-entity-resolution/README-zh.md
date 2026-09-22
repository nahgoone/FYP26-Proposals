# WP7 · 可用性感知的多来源 POI 召回与实体解析

**简体中文** | [English](README.md)

> 遇到不熟悉的术语，请查阅[统一术语表](../README-zh.md#术语表)。

| | |
|---|---|
| **团队人数** | 2 人 |
| **难度** | 中等 → 较难（●●●●○） |
| **Core 范围** | 两条召回路径上的 health-aware tool scoping；Google Maps–Yelp 餐厅实体解析；可复现的 live capture/offline scoring |
| **核心指标** | Outage 时避免的无效调用、provider 恢复、pooled Recall@K/NDCG、blocker/pairwise/B³ 质量与 top-10 重复率 |

## 背景

推荐 Agent 的能力受限于它真正能够调用的工具。凭证可能失效、配额可能耗尽、
provider 可能返回 malformed data，而一分钟前还健康的服务下一分钟就可能不可
用。继续向 LLM 展示已经失效的工具会浪费 token 和时间，还会诱导模型生成
无法执行的计划。与此同时，不同地点服务成功返回的数据也经常以不同名称、
标识和字段描述同一家真实场所。没有实体解析时，重复结果会占据推荐位置，
字段来源也会变得不清晰。

本项目在召回边界上同时处理这两个实际问题。学生将学习 API health modelling、
缓存健康探测、安全 tool scoping、故障恢复、schema normalization、record linkage、
cluster evaluation、provenance，以及可复现的线上/离线实验。本题适合希望同时
理解 Agent 基础设施和推荐系统数据质量的学生。

MetaRec 已有 tool registry、restaurant planner 和 generic-domain retrieval
graph。本项目增加版本化 availability snapshot 和无状态、可衡量的 POI resolution
输出，而不是替换整条推荐 pipeline。

请特别注意这里"现有 baseline"到底指什么，因为**各领域并不一样**。
`generic_graph.py` 确实有单次运行内的合并 heuristic——`_same_recommendation`
接 `_merge_recommendation_items` 和 `_rank_items`。请仔细读它，它比看上去更严格：
**每一个分支都要求规范化标题相等**，URL 相同则确认为一个 match，只有
`hotel`/`attraction` 才会退而使用 300 米坐标半径或地址匹配。但那张 graph 服务的是酒店、景点、电影、音乐、图书、商品，
**餐厅并不走它**。餐厅路径走的是 `restaurant_graph.py`，其中完全没有去重；
而看起来最像该干这件事的那个工具 `gmap.source_matcher` 其实是个空壳：它的
adapter 直接返回 `{"matches": [], "status": "passthrough"}`，并且
`restaurant_graph._allowed_tools` 明确把它从 allowlist 里剔除了。

所以对你要评测的 Google Maps × Yelp 餐厅 corpus 来说，诚实的现状 baseline 就是
**完全不合并**。这其实是好消息，因为它给了你一个干净的"不合并"
baseline（B0），但这意味着你不能把提升报成"相对
某个已有 matcher"，并且应当把 `generic_graph._same_recommendation` 当作**邻近
领域的设计参考**，而不是你要打败的对象。

## 问题定义

构建一个 **可用性感知的多来源召回层**：每个逻辑召回请求只使用一个不可变
health snapshot；在 LLM 或确定性 gather loop 能够选择工具之前删除不可用
工具；在有界 request contract 下执行剩余工具；并输出类型化 observation
batch。

Core 实体解析研究对冻结的 Google Maps 与 Yelp 餐厅记录进行 normalization、
blocking、pair scoring、保守的 conflict-aware clustering，并输出带字段级
provenance 的 batch-local canonical records。真实召回通过一条显式 capture
命令采集，再由无网络 score 命令评测。因为没有 provider 暴露完整的相关
catalogue，报告必须把相关性分母称为 **pooled judged set**，绝不能称为完整
catalogue 的 absolute recall。

## 学习成果

答辩时，两名学生都应能够：

- 区分 configuration readiness、active probe 与 passive request evidence；
- 解释 snapshot freshness、hysteresis 与 recovery，同时避免每个用户请求都
  发起探测；
- 证明 tool scoping 在 LLM planning 前完成，并在 dispatch 时再次检查；
- 在不编造值的情况下定义缺失字段，并在 merge 中保留字段 provenance；
- 区分 blocking error、pair-classification error 和 clustering error；
- 解释为什么 pairwise F1 可能掩盖有破坏性的 over-merge；
- 实现 pooled Recall@K/NDCG，并准确说明其分母；以及
- 从允许保留的 snapshots 复现线上实验，同时不把网络调用放进 unit-test CI。

## Core 范围与边界

Availability 与 scoping 覆盖两条共享召回路径：

1. **Restaurant planner 路径。** `agent/agent_plan.py` 目前把同样这三个工具
   （Google Maps、Yelp、XHS）写了**两遍**：一遍是 `SYSTEM_PROMPT` 里
   `[可用工具]` 段落的自然语言说明，另一遍是作为真实 `tools=` 参数传给 SDK 的
   `TOOLS` 常量。两者都必须在调用**之前**由 scoped catalog 生成，而且必须来自
   **同一个** catalog。只在 LLM 选择失效工具以后才过滤 plan 并不合格，但现有的
   post-plan allowlist（`restaurant_graph._allowed_tools`）仍作为纵深防御（defense in
   depth）保留。
2. **Generic active-resolve 路径。** 这条路径**不使用** SDK function calling，
   所以不要去找什么 `tools=` 参数来过滤。工具列表是由
   `llm_service.propose_gather_action` 依据 `_GATHER_TUNABLE_PARAMS` 表，
   以 JSON 形式塞进 prompt 送给模型的；回复则由一句普通的
   `action.get("tool") not in tools` 成员检查来校验。请在 seed pass 或 gather
   reasoner 看到任何名字之前，把同一个 `HealthSnapshotV1` overlay 应用到
   `ToolRegistry.resolve(...)`，并且让你的 invariant 测试同时断言**渲染后的
   prompt**，而不只是 registry。测试应自动枚举 registry，避免未来工具静默绕过
   health scoping。

Availability 机制可扩展到所有 domain，并盘点 registered tools 所代表的每个
physical provider。被正式评测的 live retrieval 与实体解析 corpus 则刻意收窄
为 Google Maps 与 Yelp 餐厅 venue records。XHS 返回 social notes，并不是
权威 POI；XHS 的可用性仍要 scope，但一条 note 不得被转换成 canonical venue。

本项目只拥有 **单次请求、内存/batch-local** matching。它不创建数据库、不
分配跨请求持久 canonical POI ID，也不暴露 MCP server。下游 local-POI MCP
项目（WP6）独占 persistence、migrations、跨运行 upsert/identity 与 search。该项目
从 WP7 接收的唯一 ingestion contract 是 `POIObservationBatchV1`。

WP5 接收已经 scoped 的 tool catalog，并且只能保持或缩小它；参见
[LLM 服务管理契约](../%5Btaken%5D%20WP5-llm-service-management/README-zh.md)。WP8 可以观察
health/scope/retrieval，但仅限 WP8 trace context active 时，WP7 通过
`TraceEventSinkV1` 发出冻结的 sanitized `tool_scope`/`tool_health` metadata；
WP8 把它映射到既有 node/tool lifecycle event，且不得改变 policy。

## Availability 模型

在 tool policy registry 中增加稳定 `provider_id`。共享同一 upstream account、
quota 或 outage 的多个工具共享一个 provider ID。Health 是 immutable tool
specification 上的 overlay；一个请求不得修改全局 `ToolSpec.status`，否则会与
其他请求发生竞态。`ToolSpec` 是 `@dataclass(frozen=True)`，而
`DEFAULT_TOOL_REGISTRY` 在 import 时只构建一次，所以现状里的 status 在进程启动
那一刻就被冻结了——overlay 正是你拿到"运行期间可变"取值的方式。

现有 registry 有两件事会直接影响你的 `provider_id` 划分，请在 Interim Report
里就定下来：

- **Google Maps 和 Yelp 是同一个上游账号。** 两个 adapter 都用同一个
  `SERPAPI_KEY` 调 SerpAPI（`agent/agent_mcp/agent_google_map.py` 与
  `agent/agent_mcp/agent_yelp.py`，差别只在 `engine=`）。按本项目自己的规则
  ——同账号、同配额、同 outage——它们属于同一个 provider。建议把 SerpAPI
  **账号**建模为 provider，把 **engine** 建模为其下的 service：这样 key/配额
  故障会正确地同时打掉两边，而单个 engine 的 schema 错误则不会。小红书才是真正
  独立的（TikHub，`TIKHUB_API_KEY`），也是你唯一真实的跨厂商对照。
  请在 outage 评测里把话说清楚："surviving-provider results" 只对**非账号级**
  的故障模式有意义；账号级和 engine 级 outage 要分行报告，不要平均成一个恢复
  指标。
- **三个餐厅工具从不上报凭据状态。** `gmap.search`、`xhs.search`、`yelp.search`
  注册时没有带 `status=_credential_status(...)`，所以即使没有配置 API key，
  `ToolSpec.matches(active_only=True)` 依然会把它们返回。另外 15 个工具则声明了
  （例如 `tmdb.*` 用 `TMDB_API_ACCESS_TOKEN`）。补上这个缺口是本项目一个真实且
  可量化的首个成果，也正是下文把"configuration evidence"单列为一类证据、而不是
  默认它已经存在的原因。

Health 综合：

- **configuration evidence：** credential 与必要 endpoint configuration 是否
  存在；
- **cached active probes：** 只有在 provider 存在低成本 readiness call，且其
  条款/预算允许时才主动探测；以及
- **passive evidence：** 从真实 dispatch 得到的 typed success、timeout、429、
  5xx、schema failure 与 recovery observations。

状态为 `healthy`、`degraded`、`down`、`recovering`、`misconfigured` 和
`unknown`。`down` 与 `misconfigured` 工具绝不展示。`degraded` 只有在显式
request policy 允许时才可展示，并且必须标记。`recovering` 只接受有界
half-open probe，在达到冻结的成功规则前不展示。过期 snapshot 变为
`unknown`；排除还是允许 `unknown` 必须是显式冻结并在报告中呈现的 policy，
不能静默把它当作 healthy。

Probe result 具有 TTL、连续成功/失败阈值与 jittered refresh，避免 thundering
herd。正常 request construction 只读 cache，不发网络 probe。Manual/scheduled
refresh 与 live capture 使用独立 call/cost budgets。Dispatch 要再次检查
snapshot/policy，使 planning 后变为不可用的工具返回 typed failure，而不是
发起无界调用。

## 输入契约 — `RetrievalRequestV1`

未知顶层字段直接拒绝。任何 provider call 前，domain-specific preferences
必须通过引用的 preference schema。

| 字段 | 必填 | 类型与语义 |
|---|:---:|---|
| `schema_version` | 是 | 固定为 `retrieval-request.v1` |
| `request_id` | 是 | 唯一逻辑召回 ID |
| `execution_context` | 是 | `standalone` 或 `itinerary`；policy 共享，但不修改受保护 itinerary code |
| `mode` | 是 | `live` 或 `fixture`；fixture mode 禁止网络访问 |
| `domain` | 是 | 可执行 domain；实体解析验收数据使用 `restaurant` |
| `query` | 是 | 现有 routing 之后得到的非空用户召回 query |
| `locale` | 是 | 用于 normalization 与 provider parameters 的 BCP-47-style language/locale |
| `location` | 否 | `{text?, latitude?, longitude?, radius_meters?}`；坐标必须成对出现，radius 有上限 |
| `preference_schema_id` | 是 | 现有 domain preference contract 的版本 |
| `preferences` | 是 | 在 `preference_schema_id` 下有效的对象；未知 provider parameter 不得透传 |
| `required_tags` | 是 | 已由 routing 选定的 normalized tool tags |
| `top_k` | 是 | 正整数 result cutoff，上限由 evaluation configuration 指定 |
| `provider_allowlist` | 否 | 稳定 provider IDs；缺失表示 domain/tags 与 policy 允许的所有 provider |
| `health_policy` | 是 | `{snapshot_id?, max_age_seconds, allow_degraded, allow_unknown}`；提供 snapshot ID 时必须精确解析 |
| `budget` | 是 | `{deadline_ms, max_physical_calls, max_response_bytes?}`；均为正数，并作用于整个 retrieval |
| `privacy` | 是 | `{data_class, allow_snapshot_capture}`；只有获批时才保留 raw provider data |
| `trace_context` | 否 | 只含 correlation identifiers |

Invalid request 不产生 health probe 或 provider call。`empty` 是有效 provider
outcome，不能表示成 transport failure。

## 输出契约 A — `HealthSnapshotV1`

| 字段 | 类型与语义 |
|---|---|
| `schema_version` | 固定为 `health-snapshot.v1` |
| `snapshot_id` | 该 snapshot 的 immutable ID/hash |
| `registry_version` | 构建它所使用的 tool/provider policy 版本 |
| `observed_at_utc`, `valid_until_utc` | Snapshot 时间窗；内部 duration 使用 monotonic clock |
| `policy_version` | 控制 TTL、thresholds、hysteresis 和 unknown/degraded 行为的版本 |
| `providers` | 当前 scope 中每个 physical provider 的有序 `ProviderHealthV1[]` |

每个 `ProviderHealthV1` 包含 `provider_id`、`account_id`、所有受影响
`tool_names`、`state`、`evidence_source`（`configuration`、`active_probe`、
`passive` 或 `combined`）、`checked_at_utc`、`expires_at_utc`、可选 probe
latency、连续成功/失败次数、可选 `retry_after_utc`、一个安全 `reason_code`，
以及 `details_redacted=true`。其中绝不包含 credential、raw response body 或用户
query。

`provider_id` 和 `account_id` 是**故意分成两个字段**的，上面的 SerpAPI 情况就是
原因。`provider_id` 标识下游消费者看到的**数据来源**（`serpapi-google-maps`、
`serpapi-yelp`、`tikhub-xiaohongshu`）——这也是流入 `POIObservationBatchV1` 的
那个值，因为存储侧需要知道一条记录来自哪个 engine。`account_id` 标识**凭据与
配额边界**（一个 `serpapi` 账号覆盖两个 engine，一个 `tikhub` 账号）。
Configuration evidence 以及 auth/配额失败挂在 `account_id` 上并向下扩散到它下面
的每个 `provider_id`；schema 错误和单 engine 错误只挂在 `provider_id` 上。
这个拆分要尽早做对——如果把两者压成一个字段，你要么会掩盖一次共享 outage，
要么会造出一次假的独立恢复。

## 输出契约 B — `ScopedToolCatalogV1`

| 字段 | 类型与语义 |
|---|---|
| `schema_version` | 固定为 `scoped-tool-catalog.v1` |
| `catalog_id` | Scoped result 的 immutable hash/ID |
| `request_id` | `RetrievalRequestV1.request_id` |
| `registry_version`, `health_snapshot_id`, `policy_version` | 做出该决定所用的精确 inputs |
| `domain`, `required_tags` | Scope 条件 |
| `created_at_utc`, `valid_until_utc` | Catalog lifetime，不得晚于 health snapshot |
| `tools` | 可被选择的有序 `{name, provider_id, description, input_schema, health_state}` 列表 |
| `excluded` | 有序 `{name, provider_id, health_state, reason_code}` 列表 |

`tools` 必须是按 domain/tags 与 request allowlist 做 registry resolve 后的子集。
任何 `down` 或 `misconfigured` tool 均不得出现。同一个 catalog 决定
restaurant/generic planning 的最大工具集和 base dispatch allowlist。WP5 接收完整
catalog，而非仅接收 ID，并可创建只含严格子集、工具名可逆映射的 provider-specific
`LLMToolProjectionV1`。完全相同的 projection 驱动 outbound prompt/SDK definition
和第二层 dispatch membership check；父 catalog 仍是 health authority。因此 WP5
和模型都不能扩张 WP7 的 eligible set。

Core policy 在 health 方面把 WP6 的 `provider_id=local-poi-mcp` facade（WP6 v1
只有两个：`local.hotel.search` 和 `local.attraction.search`；restaurant facade
是 WP6 的拓展项）当作普通 dependency，同时再执行 execution-context gate。MCP
handshake/schema probe 成功后，它们可以进入 `standalone` request；即使健康，在
`itinerary` catalog 中仍全部以 `context_not_approved` 排除。注意两个项目的先后
关系：WP6 自带 flag + probe + standalone-only gate，不依赖你们即可验收，所以这条
catalog 规则是叠加在 WP6 gate 之上的纵深防御——不是 WP6 要等的东西。这样无需让
WP5 或 LLM 推断限制，也不会修改现有 itinerary 链路。

## 输出契约 C — `POIObservationBatchV1`

这是交给 local-POI MCP 项目的唯一 handoff。它严格且版本化；缺失 provider
字段保持 null。

| 字段 | 类型与语义 |
|---|---|
| `schema_version` | 固定为与 WP6 完全共享的 `poi-observation-batch/1.0` |
| `batch_id` | 此次单次 retrieval execution 的唯一 ID |
| `request_id` | 来源逻辑请求 |
| `captured_at` | ISO-8601 UTC batch 创建时间 |
| `query_context` | `{domain, language, location_text?, center?, radius_m?}`；`center` 是可空 `{latitude, longitude}`，坐标必须成对出现 |
| `observations` | Matching 前的 normalized provider records |
| `within_batch_links` | 只连接本 batch observations 的 pairwise links |
| `provider_errors` | Typed per-provider diagnostics；不能因为另一 provider 成功就隐藏 error |
| `extensions` | Namespaced additive data；WP7 把 policy/source-run 与 batch-local clustering detail 放在这里 |

双方共享的最小 wire example 为：

```json
{
  "schema_version": "poi-observation-batch/1.0",
  "batch_id": "01J...",
  "request_id": "opaque-run-id",
  "captured_at": "2026-08-20T10:30:00Z",
  "query_context": {
    "domain": "restaurant",
    "language": "zh",
    "location_text": "Jurong East",
    "center": {"latitude": 1.333, "longitude": 103.742},
    "radius_m": 3000
  },
  "observations": [{
    "observation_id": "gmap:place:abc",
    "rank": 1,
    "provider_id": "serpapi-google-maps",
    "tool_name": "gmap.search",
    "provider_record_id": "abc",
    "observed_at": "2026-08-20T10:29:58Z",
    "name": "Example Cafe",
    "address": "1 Example Street, Singapore",
    "coordinates": {"latitude": 1.333, "longitude": 103.742},
    "categories": ["cafe"],
    "phone": null,
    "url": "https://example.invalid/place/abc",
    "rating": 4.4,
    "reviews_count": 120,
    "price_level": null,
    "field_presence": ["name", "address", "coordinates", "rating"],
    "raw_payload_hash": "sha256:...",
    "retention_class": "derived-fields-30d",
    "expires_at": "2026-09-19T10:29:58Z",
    "extensions": {}
  }],
  "within_batch_links": [],
  "provider_errors": [],
  "extensions": {}
}
```

Normative 顶层 wire shape 与 WP6 ingestion shape 完全相同；禁止新增顶层字段。
`extensions.retrieval_policy` 包含 `status`（`success`、`partial`、`empty` 或
`failed`）、`execution_context`、`registry_version`、
`health_snapshot_id`、`scoped_catalog_id`、warnings 与 `source_runs`。每个
source run 包含 `run_id`、`tool_name`、`provider_id`、`started_at`、
`latency_ms`、`outcome`（`success`、`empty`、`timeout`、`rate_limited`、
`provider_error`、`schema_error` 或 `skipped`）、item count、attempt count、
可选 safe error code 与 response hash/snapshot reference。

每个 observation 包含：

- Batch 内唯一 `observation_id`；`provider_id`、`tool_name`、可为 null 的
  `provider_record_id` 与 `observed_at`；
- `rank`，即该 source run 内从 1 开始的排名，以及非空原始 `name`；
- 可为 null 的字符串 `address` 与可为 null 的 `coordinates`
  （`{latitude, longitude}`）；
- 字符串列表 `categories`、可为 null 的字符串 `phone`/`url`、可为 null 的
  0–5 normalized 数值 `rating`、可为 null 的非负整数 `reviews_count`，以及可为
  null 的 0–4 整数 `price_level`；缺失/未知值绝不能变成 0；
- `field_presence`，显式记录哪些 provider fields 存在，以及对应保留或不保留
  source payload 的 `raw_payload_hash`；
- `retention_class` 与可为 null 的 `expires_at`，执行 provider/data-sheet 的
  retention 决定；以及
- `extensions`，WP7 可在其中加入 `poi_type`、normalized name/aliases、详细
  address parts、hours、安全 description/snippet、source-run ID、
  normalized-field provenance 与 `untrusted_text_fields`。

如果 provider rating 不是 0–5，`extensions.rating_normalization` 必须记录
original value/scale 与 `normalization_policy_version`；无法合理映射时，共享
`rating` 为 null。同样，映射后的 0–4 `price_level` 要在 extensions 中保留原始
provider value 和 policy version。WP6 导入完全相同的语义，且不比较 normalization
未知的值。

每个 `within_batch_links` 条目包含 `left_observation_id`、
`right_observation_id`、decision（`match`、`no_match` 或 `review`）、confidence、
贡献 feature scores 与显式 conflicts。每个 `provider_errors` 条目包含
`provider_id`、`tool_name`、code、retryability、`occurred_at` 与安全 detail。

WP7 的可选 cluster views 放在
`extensions.entity_resolution = {match_groups, canonical_records}`。Match
group 含 batch-local group ID 与 member observation IDs；canonical record 含
batch-local entity ID、member IDs 与 value-plus-source fields，字段冲突必须
保留而非静默平均。这两种 ID 都不是 durable POI identity，observation 中也
不得包含 persistent `poi_id`。MCP 项目分配自己的 persistent ID，并可在后续
batch 到达后修正 identity。

交给 WP6 的 handoff 只包含外部来源 capture。`provider_id=local-poi-mcp` 或
`local.*` tool 返回的结果是对同一数据库的读取，绝不能重新成为本 batch 的
observation。一个推荐 request 同时使用外部与本地工具时，WP7 产生只包含外部 source
run 的独立 batch；本地 access 可以出现在有界 WP8 trace metadata 中，但不重新写入。
WP6 也必须以 `SELF_INGEST_FORBIDDEN` 拒绝错误的自写回 batch。

## 错误语义

| 类别 | Codes 与含义 |
|---|---|
| `request` | `invalid_request`、`unsupported_domain`、`invalid_preference_schema` — 不调用 provider |
| `health` | `snapshot_not_found`、`snapshot_stale`、`provider_misconfigured`、`provider_down`、`provider_recovering`、`no_eligible_tools` |
| `scope` | `tool_not_in_registry`、`tool_not_allowed`、`tool_became_unavailable` |
| `transport` | `timeout`、`connect_error`、`rate_limited`、`provider_5xx`、`deadline_exhausted` |
| `contract` | `provider_schema_error`、`normalization_error`、`snapshot_not_permitted` |
| `entity` | `blocking_miss`、`match_conflict`、`cluster_conflict`、`missing_identity_fields` |

存放在 `extensions.retrieval_policy.status` 的状态按下述语义解释。`success` 表示所有
attempted source 完成，且至少输出一个 observation。
`partial` 表示至少有一个 usable observation，同时至少有一个 source error。
`empty` 表示所有 attempted source 都有效完成，但 observation 为零。`failed`
表示由于 request、health、scope 或 execution failure 没有产生 usable
observation。报告与 MCP handoff 必须保留这些区别。

## 实体解析方法

1. 为大约十个新加坡 neighbourhoods 冻结版本化 Google Maps 与 Yelp
   snapshots。保留 source IDs、collection time、missingness 和 snapshot hashes。
   Provider ID 缺失或不明确时，只分配 batch/snapshot-local record ID；不得从
   列表中任意选择一个元素。
2. 在 proposed blocker 之外独立定义 gold entities。对完整的 neighbourhood
   内 Google–Yelp Cartesian products，或书面说明的独立 high-recall superset，
   标注至少 500 个 pairs。按 gold entity 切分，并留出至少两个 neighbourhoods。
3. 只在真实字段存在时 normalize Unicode names、transliteration-aware tokens、
   phone、neighbourhood、address 与 coordinates。绝不能生成 Yelp coordinates
   或 addresses。
4. 对所有 held-out gold cross-provider links 计算 multi-pass blocker recall，
   再使用显式 missingness features 进行 pair scoring。Threshold 只在 development
   data 上选择。
5. 形成保守的 conflict-aware clusters 并输出可检查 provenance。比较三个方案：
   no merge（如上所述，这才是餐厅域真实的 baseline）、把
   `generic_graph._same_recommendation` 移植到餐厅记录上作为有文档的参考
   heuristic、以及你提出的方法。

XHS note-to-venue linking 和 learned Ditto pair scorer 均为彼此独立的 stretch。

## Live capture 与离线评测接口

学生必须提供且只需提供一条书面化 live capture 命令和一条无网络 scoring
命令，例如：

```text
python -m metarec_poi_eval capture --queries data/query-set-v1.json \
  --out artifacts/capture-v1 --budget config/live-budget-v1.json

python -m metarec_poi_eval score --snapshot artifacts/capture-v1 \
  --qrels data/pooled-qrels-v1.json \
  --availability-labels data/availability-labels-v1.json \
  --out reports/report-v1.json
```

第一条命令必须显式启用、通过 credential gate、限制 rate/cost，并记录 provider
条款/配置日期。第二条命令绝不访问网络。其 library interface 为：

```text
evaluate_retrieval(snapshot, qrels, availability_labels=None) -> RetrievalReportV1
```

`snapshot` 包含冻结 requests、health snapshots、scoped catalogs、source runs
与 observation batches。`qrels` 对全部对比系统 pooled query–entity candidates
赋予 blinded 0/1/2 relevance grades，并包含 deduplication 所需 gold entity
links。

`AvailabilityLabelsV1` 是独立 oracle 输入，不能从同一次 scoping decision 推断。
每行包含精确 `catalog_id`、`tool_name`、`expected_usable`（`true`、`false` 或
`unknown`）、`oracle_source`（`fault_fixture` 或 `independent_probe`）、
`observed_at`、`expires_at` 和安全 reason code。Replay 使用 deterministic fault
injector 作为 truth。Opt-in live evaluation 可以在单独预算、相邻时间内，即使对
hidden tool 也执行 independent probe；production 不这样做。缺失/过期 label 为
`unknown`，不进入 TP/FP/FN/TN，同时报告 labelled coverage。缺少此参数时 evaluator
不生成 confusion matrix，只报告可观察的 visible-tool/invalid-call 指标。

`RetrievalReportV1` 包含逐 query records、aggregates、bootstrap CIs、
configuration/data hashes，以及明确分开的四部分：

1. **Operational retrieval：** request/provider success、valid-empty、valid-item
   rate、K 内 unique candidates、missing fields、physical calls、response bytes、
   p50/p95 latency 与 typed errors。
2. **Pooled judged retrieval：** 总体与按 provider/query slice 的 pooled
   Recall@K 和 NDCG@K。它是对 judged pool 的 recall，**不是 Google Maps、
   Yelp 或现实世界的 absolute recall**。
3. **Scoping：** 只对有独立 label 的 decision，以 usable-visible 为 TP、
   unusable-visible 为 FP、usable-hidden 为 FN、unusable-hidden 为 TN；同时报告
   oracle/labelled coverage 以及避免的 invalid planned/dispatch calls。
4. **Outage/recovery：** 请把 **账号级** 与 **engine 级** outage 分行报告。
   一个过期的 `SERPAPI_KEY` 会同时拿掉 Google Maps 和 Yelp、只剩小红书，
   所以单一平均的 "surviving-provider" 数字会悄悄夸大系统的冗余度。请说明
   实际存在多少个独立凭据边界（现状：2 个）。指标包含 deadline completion、
   surviving-provider results、
   state-transition time、使用的 probes/calls 与 false recovery。

实体指标为 blocker recall、pairwise precision/recall/F1、B³
precision/recall/F1、over/under-merge rate 与 top-10 duplicate rate。CI 应按
场景使用 whole query 或 gold entity/neighbourhood resampling；同一 entity 的
pairs 不是独立样本。

## 交付物

1. **D0 — Interim Report（必需）。** 包含两条召回路径的系统图、复现的
   registry/planner/dedup baselines、provider inventory、拟议输入输出契约、
   隐私/条款与 outage risks，以及冻结的 capture/score evaluation plan。
   系统理解明确计入工作量。初步 probe、normalizer 或 UI 可选。
2. **D1 — Provider/health registry。** 将每个 registered tool 映射到 physical
   provider、configuration readiness、probe policy、共享 quota 与 state machine。
   使用 fake clock 和确定性测试实现 cached snapshots。
3. **D2 — Pre-planning tool scoping。** 将一个 `ScopedToolCatalogV1` 接入完整
   restaurant `TOOLS` 路径与 generic active-resolve 路径，并提供 final dispatch
   guard 和 WP5 handoff。
4. **D3 — Availability 与 recovery harness。** 在无网络和无真实 sleep 下
   注入 credential loss、timeout、429、5xx、malformed response、stale snapshot、
   flapping 与 recovery。
5. **D4 — Contracts 与 observation adapter。** 实现全部四种版本化 schema
   与 additive registry fields。WP7 与 WP6 必须 import 同一个
   `POIObservationBatchV1` JSON Schema artifact：canonical hash 与
   `poi-observation-batch/1.0` 版本完全一致；同一份 checked-in JSON fixture
   必须同时通过 WP7 producer boundary 与 WP6 consumer boundary 验证。
6. **D5 — 餐厅解析 package。** 为冻结 Google Maps/Yelp batches 实现
   normalization、blocking、pair scoring、conflict-aware clustering 与 provenance。
7. **D6 — Capture/score evaluator。** 交付两条命令、pooled qrels、baselines、
   CI，以及包含上述四部分且本科生易读的 HTML/JSON report。
8. **D7 — Operational controls。** TTL/config controls、manual refresh、
   credential/call-budget gates、stale-state visibility、rollback，以及 provider
   outage/recovery live demo。

## 可衡量成果

| | 目标 |
|---|---|
| **验收** | Contract tests 枚举每个 registry tool 与每个 restaurant planner `TOOLS` 条目；每项均有 provider ID、health policy 和显式 scoped/excluded outcome |
| **验收** | 在 100% 确定性 cases 中，`down` 与 `misconfigured` tools 在 LLM planning 和 generic gathering 前消失；seeded outage 不产生可避免的 invalid tool dispatch |
| **验收** | 正常 request burst 每 provider、每 TTL 最多发起一次 active probe；stale snapshot 有标记，恢复 provider 仅在达到冻结的 half-open success rule 后重新展示 |
| **验收** | 每个 outage fixture 在 request deadline 内结束，并以正确 typed reason 返回 `partial`、`empty` 或 `failed`；有效 surviving-provider results 得到保留 |
| **验收** | Local MCP 健康且 feature 开启时，standalone catalog 可以展示其 facade（WP6 v1 为两个）；每个 itinerary catalog 都以 `context_not_approved` 全部排除，LLM 与 dispatch spy 观察到相同 catalog/projection |
| **验收** | 所有 held-out gold Google–Yelp links 上 blocker recall ≥0.95 |
| **验收** | Entity-disjoint locked test 上 pairwise F1/precision ≥0.85，且 B³ F1/precision ≥0.85 |
| **验收** | 在满足 B³ 下限的同时，top-10 duplicate rate 相较最强适用 baseline 至少降低 40%；报告 over-merge rate |
| **验收** | Capture/offline 报告包含 operational、pooled Recall@10/NDCG@10 与 outage metrics；只有提供独立 `AvailabilityLabelsV1` 时才包含 scoping confusion，并报告 labelled coverage，否则明确标 unavailable；proposed union/resolution 的 pooled NDCG 保持在 pilot 后冻结的、相对更好单 provider 的 non-inferiority margin 内 |
| **验收** | 在声明机器上，100-tool replicated registry 的 scope construction p95 ≤10 ms；100 个 pre-normalized candidate pairs 的 matching+clustering p95 ≤100 ms |
| **验收** | WP7 与 WP6 使用同一个 canonical `POIObservationBatchV1` JSON Schema/hash；一份共享 JSON fixture 同时通过 producer/consumer contract tests，malformed variants 在两端均失败，并且不输出 persistent/cross-request `poi_id` |
| **验收** | 混合 external/local retrieval fixture 只向 WP6 输出 external-only batch；handoff 中没有 `provider_id=local-poi-mcp` 或 `local.*` observation，防御性重放不改变 WP6 状态 |
| **验收** | `pytest -m backend_unit` 确定性且无网络；live capture 绝不是 PR 必需条件 |
| **拓展** | XHS note-to-venue linking，必须支持 `no_link` 并单独报告 recall@k/link precision |
| **拓展** | Ditto 只替换 pair scorer，并在冻结 latency/memory budget 内提升 held-out F1 |

真实 provider success 与 latency 数值下限在 capped pilot 后冻结，因为学生无法
控制当前 API 状态。Schema、scoping、budget 与 offline entity-resolution targets
则在打开 locked test 前固定。

## 工作量计划（2 人）

| 阶段 | 周次 | 成员 A — availability/scoping | 成员 B — data/resolution/evaluation |
|---|---|---|---|
| 系统理解 | S1 w1–4 | 追踪 restaurant `TOOLS`、generic resolve 与 dispatch；映射 providers 和当前 status 行为 | 复现当前 normalization/dedup；审计 Google/Yelp fields 与 snapshot constraints |
| Interim Report | S1 w5–6 | 共同完成 architecture、baseline、contracts、health risks 与 scoping tests；初步代码可选 | 共同完成 corpus/evaluation plan、qrel units 与 provider-data plan；初步代码可选 |
| Health core | S1 w7–10 | Provider IDs、state machine、cached probes/passive observations 与 fake clock | Snapshot loader、normalized observation schema 与初版 gold guide |
| Integration | S1 w11–13 | Restaurant pre-planning + generic active-resolve integration；outage/recovery demo | 初始 neighbourhood labels、blocker 与 baseline adapters |
| Resolution | S2 w1–5 | Dispatch race guard、policy hardening 与 WP5/WP8 event seams | 500+ pairs、pair scorer、clustering、provenance 与 B³ evaluator |
| Evaluate | S2 w6–10 | Live capped capture、availability oracle/scoping、probe/latency 与 outage study | Pooled qrels、Recall/NDCG、duplicate study、CI 与 MCP contract tests |
| Handover | S2 w11–13 | Operations/rollback guide 与 demo | Reproducibility package、data sheet、report 与 error taxonomy |

两名成员都要审核 tool ownership、health-policy thresholds、match definitions 与
最终报告。S1 第 1–6 周明确计入系统理解和 baseline reproduction；准备 Interim Report 的工作量已经算在计划工时里。

## 挑战与保护措施

- **静态 credential check 不是 liveness。** 综合 configuration、active 与
  passive evidence，并在 snapshot 中保留 evidence source。
- **Probe 可能造成它要测量的 outage。** 缓存并限制 probes；只有条款允许时
  才使用 provider-specific cheap operation。
- **Tool prompt 可能与 SDK tools 不一致。** 两者从同一 catalog 生成，并保留
  post-plan/dispatch allowlist。
- **Planning 后 health 仍可能改变。** Dispatch 再检查 policy，并在原 deadline
  内返回 typed `tool_became_unavailable`。
- **不对称缺失字段容易诱发编造。** Null 与 presence flags 是一等数据；绝不
  生成 Yelp coordinates。
- **Transitive matching 可能 over-merge。** Conservative clustering 与 B³
  暴露 pairwise/purity metrics 隐藏的错误。
- **Pooled recall 的分母有限。** UI/report 中必须始终标为 “pooled Recall@K”。
- **Persistence ownership 必须清晰。** Batch IDs 不是 durable entity IDs；
  只有 MCP 项目拥有跨请求 state 与 migrations。

## 编码智能体与独立思考

编码智能体可以搭建 state machines、schemas、normalization functions、blocking、
metric implementations 与 report pages。它不能决定 probe 是否合规或具有代表
性、在看到模型输出后重新定义 venue identity、编造 qrels，或证明 outage/merge
policy 合理。答辩重点是这些选择与具体失败案例。

## 边界

允许的修改包括 additive provider/health registry、cached health service、
pre-planning scoped-tool projection、dispatch guard、无状态 POI resolution
package 与 offline evaluator。本项目不得持久化 POI、分配跨请求 canonical ID、
实现 MCP、改变 ranking objectives，或编辑受保护的 itinerary planner/solver
code。共享 request/tool seams 可在 itinerary execution 中应用同一 policy，但
必须通过 contract-equivalence tests。参见[项目集合规则](../README-zh.md)。

## 阅读材料

| 论文 / 资料 | 位置 | 阅读目的 |
|---|---|---|
| Konda 等，**Magellan: Toward Building Entity Matching Management Systems**，VLDB 2016 | `papers/magellan.pdf` · [VLDB](https://www.vldb.org/pvldb/vol9/p1197-pkonda.pdf) | End-to-end sampling、labeling、blocking 与 matching workflow |
| Bagga 与 Baldwin，**Entity-Based Cross-Document Coreferencing Using the Vector Space Model**，1998 | `papers/bcubed.pdf` · [ACL Anthology](https://aclanthology.org/P98-1012/) | B³ entity-cluster evaluation |
| Amigó 等，**A Comparison of Extrinsic Clustering Evaluation Metrics Based on Formal Constraints**，2009 | [DOI](https://doi.org/10.1007/s10791-008-9066-8) | 为什么 purity/pairwise scores 不足 |
| Li 等，**Deep Entity Matching with Pre-Trained Language Models (Ditto)**，VLDB 2020 | `papers/ditto.pdf` · [arXiv:2004.00584](https://arxiv.org/abs/2004.00584) | Stretch learned pair matcher，不是 availability method |
| Microsoft Azure Architecture Center，**Health Endpoint Monitoring pattern** | [官方 pattern](https://learn.microsoft.com/en-us/azure/architecture/patterns/health-endpoint-monitoring) | Probe design、external dependencies 与 monitoring boundaries |
| Microsoft Azure Architecture Center，**Circuit Breaker pattern** | [官方 pattern](https://learn.microsoft.com/en-us/azure/architecture/patterns/circuit-breaker) | Open/recovery/half-open 语义，以及避免重复发起注定失败的调用 |
| SerpAPI，**Google Maps Local Results API** 与 **Yelp Search API** | [Maps](https://serpapi.com/maps-local-results) · [Yelp](https://serpapi.com/yelp-search-api) | Core capture 使用的真实 provider contracts；采集前再次核验条款 |

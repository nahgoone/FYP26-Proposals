# WP6 · 本地 POI 记忆库与 MCP 检索服务

**简体中文** | [English](README.md)

| | |
|---|---|
| **人数** | 3 人 |
| **难度** | 较难（●●●●○） |
| **可获得的能力** | 数据建模、实体解析、事务型存储、MCP 工具设计、智能体接入、检索评测 |
| **上游输入** | WP7 的 `POIObservationBatchV1`；导师同时提供固定样例生成器，因此本项目不必等待 WP7 |
| **核心指标** | 幂等写入、去重/合并质量、本地检索 NDCG@10、MCP 契约正确性与 p95 时延 |

## 背景与选题价值

在线地点服务很有用，但每次结果都是短暂的：推荐智能体可能反复为同一地点
查询付出等待时间与调用成本，而此前发现的优质地点在请求结束后便被遗忘。
一个保留来源与冲突信息的本地地点记忆库，可以让这些观察结果得到复用，同时
又不会假装不同服务提供方的记录总能完全一致。

本题适合希望完成一套完整数据系统、而不只训练单个模型的学生。团队将学习如何
设计规范化数据库、使去重决策可审计、以标准 MCP 工具向智能体暴露数据，并从
检索质量与系统性能两方面进行评测。最终成果是一项接口清晰、测试完整、可现场
演示的工程作品。

MetaRec 已能从餐厅、酒店和景点工具返回地点候选。本项目在其旁新增独立的本地
持久化与检索组件，不重写在线服务适配器，也不修改行程规划器。

## 问题定义

构建本地 POI 存储：接收每次推荐运行中依照服务条款允许保存的地点观察记录，
将重复观察解析为稳定的本地实体，保留各来源的证据与冲突，并向智能体提供一个
必做、只读的 MCP 工具 `search_local_pois`。

系统必须既能离线独立使用，也能安全接入在线系统。写入应具备幂等性，事务在
进程重启后仍正确；模棱两可的记录不得静默合并；服务提供方的数据保留规则必须
得到执行；MCP 结果还须确定性地映射到 MetaRec 现有 `RecommendationItem` 结构。

## 研究问题

1. 怎样的分阶段身份解析策略，能够在提升跨请求去重效果的同时，将破坏性 POI
   误合并控制在可接受水平？
2. 相较“只使用本次在线召回”，持续积累的本地观察能否改善有人工相关性标注的
   top-k 检索质量，并在在线服务故障时提高结果覆盖？
3. 一个紧凑的 MCP 契约能否为智能体提供足够的检索信息，同时严格限制时延、
   返回体大小、来源暴露及提示注入风险？

## 范围与所有权边界

- **WP7 负责在线召回：** 服务测活、工具可见性、实时抓取、单批次规范化，以及
  可选的批内实体关联。
- **WP6 负责持久化：** 数据库迁移、跨批次实体身份、upsert、合并审计、保留/
  删除策略和本地检索。
- WP7 给出的关联只能作为提示，不能直接视为真值。即便只拿到导师提供的原始合法
  批次样例，WP6 也必须能够独立完成持久化身份判断。
- 核心实现是在独立仓库接口后的本地 SQLite WAL 数据库。PostgreSQL 适配为拓展
  目标；不得仅为方便演示就把 WP6 表混入 MetaRec 现有业务数据库。
- 核心领域是 `restaurant`、`hotel` 和 `attraction`。Podcast、电影、音乐、图书
  与商品不是 POI，v1 写入器必须拒绝这些记录。

## 完整输入输出契约

所有 schema 都必须带版本，时间统一为 UTC；未知的必需枚举值应被拒绝，未来可
增量扩展的字段放入 `extensions`。规范表示采用 JSON Schema 2020-12。

### 1. 写入输入：`POIObservationBatchV1`

无论生产方是 WP7 还是导师提供的样例适配器，WP6 均接收以下边界：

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
  "observations": [
    {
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
    }
  ],
  "within_batch_links": [],
  "provider_errors": [],
  "extensions": {}
}
```

批次必填字段为 `schema_version`、`batch_id`、`request_id`、`captured_at`、
`query_context`、`observations` 与 `provider_errors`。每条观察必须包含本地观察
ID、从 1 开始的 rank、服务提供方/工具身份、观察时间、非空名称、字段存在清单、
payload hash 和保留类别。地址、坐标及原生 provider ID 允许为空，因为真实服务暴露的字段并不
对称；写入器不得补造缺失值。

`query_context` 在入库前必须最小化：不得持久化用户 ID、完整对话文本、凭证或
原始自由文本画像。存储策略可以保留粗粒度位置/搜索签名，但在保留类别禁止时，
不得保存原始 query。

WP7/WP6 wire 中的 `rating` 只能为 null 或规范到 0–5 的数值。如果 provider 使用
其他 scale，WP7 要在 observation `extensions` 中记录 original value/scale 与
`normalization_policy_version`；无法合理转换时，共享 `rating` 保持 null。
`price_level` 只能为 null 或按冻结 mapping 得到的 0–4 整数，原始 provider 值保留在
`extensions`。WP6 不比较 normalization 未知的评分或价格。

### 2. 写入输出：`POIIngestReceiptV1`

```json
{
  "schema_version": "poi-ingest-receipt/1.0",
  "batch_id": "01J...",
  "status": "committed",
  "idempotent_replay": false,
  "counts": {
    "received": 10,
    "inserted_observations": 7,
    "updated_observations": 3,
    "created_entities": 4,
    "linked_to_existing": 5,
    "ambiguous": 1,
    "rejected": 0
  },
  "assignments": [
    {
      "observation_id": "gmap:place:abc",
      "poi_id": "poi_01J...",
      "decision": "exact_provider_id",
      "confidence": 1.0,
      "merge_audit_id": "merge_01J..."
    }
  ],
  "warnings": [],
  "errors": [],
  "committed_at": "2026-08-20T10:30:01Z"
}
```

`status` 只能为 `committed`、`rejected` 或 `failed`。相同内容使用同一个
`batch_id` 重放时，返回逻辑上相同的 receipt，并标记
`idempotent_replay=true`；同一 ID 对应不同内容则必须拒绝。`ambiguous` 应生成
人工检查/审计记录并暂时保留为独立实体，而不是自动合并。事务失败时只暴露经过
清洗的类型化错误，并且不得留下部分批次。

### 3. 统一数据库契约

最低限度的逻辑表如下：

| 表 | 必须承担的作用与字段 |
|---|---|
| `ingest_batch` | `batch_id`、内容 hash、schema 版本、抓取/提交时间、状态与计数 |
| `poi_entity` | 稳定 `poi_id`、规范名称、可空地址/坐标、类别、状态、首次/最近出现时间与行版本 |
| `poi_source_observation` | 原生 ID 存在时唯一 `(provider_id, provider_record_id)`，否则使用确定性的 snapshot key；另含 `poi_id`、各可空来源字段、观察/过期时间、payload hash 与保留类别 |
| `poi_recall_observation` | 每次召回中每条已接受结果的不可变成员记录：唯一 `(batch_id, observation_id)`、`poi_id`、来源观察 key、从 1 开始的 rank 与 observed time |
| `poi_alias` | 规范化别名、已知时的语言/文字体系、`poi_id`、来源与置信度 |
| `poi_field_value` | `poi_id`、字段名、类型化值、来源观察、是否选作展示值及有效期；冲突值必须保留 |
| `poi_merge_audit` | 参与比较的实体/观察 ID、决策、特征分数、策略版本、时间及可选人工操作 |

外键、唯一约束和迁移测试均为必做。实体合并不得销毁来源记录，并须能依据审计
记录执行 split/undo。到期清理应移除禁止继续保存的来源值及派生检索索引；仅当
幂等性确有需要时，才可保留不含原始内容的最小 tombstone。

### 4. 必做 MCP 工具输入：`search_local_pois`

MCP 服务应锁定立项时导师批准的官方 SDK 版本与协议 revision。v1 工具是只读、
幂等、封闭世界工具。

```json
{
  "query": "quiet cafe",
  "domain": "restaurant",
  "center": {"latitude": 1.333, "longitude": 103.742},
  "radius_m": 3000,
  "categories": ["cafe"],
  "min_rating": 4.0,
  "sources": ["serpapi-google-maps", "serpapi-yelp"],
  "freshness_days": 30,
  "limit": 10,
  "cursor": null
}
```

`query` 与 `center` 均可单独省略，但两者至少提供一个。`domain` 必须属于三个
POI 领域。`radius_m` 只有在提供 `center` 时才合法，范围为 50-50,000；`limit`
范围为 1-20。列表值应去重，`cursor` 是不透明且稳定的翻页 token；设置
`additionalProperties=false`，防止智能体把未经审核的过滤器带入 SQL。

Checked-in input schema 明确定义 default/null：

| 字段 | 必填 | 规则 |
|---|:---:|---|
| `query` | 否 | null 或 trim 后 1–300 字符；它与 `center` 至少提供一个 |
| `domain` | 是 | `restaurant`、`hotel` 或 `attraction` |
| `center` | 否 | null，或合法范围内成对出现的 latitude/longitude |
| `radius_m` | 否 | 无 `center` 时必须为 null；否则为 50–50,000 整数 |
| `categories`、`sources` | 否 | 默认 `[]`；去重且有数量/长度上限的 string |
| `min_rating` | 否 | null 或共享 0–5 scale 上的数值 |
| `freshness_days` | 否 | null 或 1–3,650 整数 |
| `limit` | 否 | 默认 10；1–20 整数 |
| `cursor` | 否 | null，或为完全相同 normalized filters 签发的不透明 token |

### 5. 必做 MCP 结构化输出

```json
{
  "schema_version": "local-poi-search/1.0",
  "snapshot_id": "poi-snapshot-01J...",
  "snapshot_at": "2026-08-20T10:31:00Z",
  "items": [
    {
      "poi_id": "poi_01J...",
      "name": "Example Cafe",
      "address": "1 Example Street, Singapore",
      "phone": null,
      "coordinates": {"latitude": 1.333, "longitude": 103.742},
      "distance_m": 120,
      "categories": ["cafe"],
      "rating": 4.4,
      "reviews_count": 120,
      "price_level": null,
      "url": "https://example.invalid/place/abc",
      "source_names": ["serpapi-google-maps"],
      "source_refs": [
        {
          "provider_id": "serpapi-google-maps",
          "provider_record_id": "abc",
          "source_observation_id": "gmap:place:abc"
        }
      ],
      "source_count": 1,
      "last_seen_at": "2026-08-20T10:29:58Z",
      "match_reasons": ["text", "category", "distance"],
      "field_provenance": {"rating": ["gmap:place:abc"]}
    }
  ],
  "next_cursor": null,
  "warnings": [],
  "diagnostics": {
    "candidate_count": 42,
    "returned_count": 1,
    "query_ms": 8,
    "index_version": "poi-index/1"
  }
}
```

`items` 始终是数组。每个 item 的 `poi_id`、`name`、`categories`、
`source_names`、`source_refs`、`source_count`、`last_seen_at`、`match_reasons`
与 `field_provenance` 必填。每个 `source_refs` 成员包含非空 `provider_id`、可空
`provider_record_id` 和不透明、有界 `source_observation_id`，不含留存的 provider
文本。`source_count` 统计全部已保留来源观察，可能大于 response-size policy 下返回的
有界 refs 数。`address`、`phone`、`coordinates`、`distance_m`、`rating`、
`reviews_count`、`price_level` 与 `url` 可为 null。非 null `phone` 必须是有界、
规范化 display string 且带来源 provenance，不能从其他 POI 推断。只有带 center 的 query 才可返回
非 null `distance_m`；`rating` 使用共享 0–5 scale；`reviews_count` 为非负整数；
`price_level` 为 null 或冻结 normalization policy 下的 0–4 整数。缺失/未知不能编码成
0。结束时 `next_cursor=null`；否则 cursor 绑定 `snapshot_id`、normalized-filter hash、
最后一个稳定 sort tuple 和 expiry。更换 filter 或过期后返回
`INVALID_CURSOR`/`CURSOR_EXPIRED`，不能静默开启新 snapshot。

同一对象通过 MCP `structuredContent` 返回，并必须通过声明的 `outputSchema`；
可以附带一小段 text content 概述结果数量，但它不是数据真值。工具执行错误使用
`isError=true`，并返回 `INVALID_FILTER`、`DB_UNAVAILABLE`、
`DEADLINE_EXCEEDED` 或 `CURSOR_EXPIRED` 等安全错误码。SQL 细节和存储中的原始
文本不得进入模型上下文。

声明的 output schema 是 success 与 `LocalPOIErrorV1` 的 `oneOf`。错误不得同时返回
部分 success 对象：

```json
{
  "schema_version": "local-poi-error/1.0",
  "error": {
    "code": "DB_UNAVAILABLE",
    "message": "Local POI search is temporarily unavailable.",
    "retryable": true,
    "field": null
  }
}
```

MCP CallToolResult 设置 `isError=true`，把此对象放入 `structuredContent`，text content
最多重复安全 message。错误码为 `INVALID_FILTER`、`INVALID_CURSOR`、
`CURSOR_EXPIRED`、`DB_UNAVAILABLE`、`DEADLINE_EXCEEDED` 或 `INTERNAL_ERROR`；
严禁返回 stack trace、SQL、filesystem path 或存储的 provider 文本。

### 6. MetaRec 接入适配器

一个 MCP client adapter 调用 `search_local_pois`。三个轻量 ToolRegistry facade
spec（`local.restaurant.search`、`local.hotel.search` 和
`local.attraction.search`）共用 `provider_id=local-poi-mcp` 与
`service_id=local-poi-mcp`，并分别固定 domain。其公开 ToolSpec input 是现有 restaurant
planner 与 generic place-parameter path 已产生字段的严格并集：`{query,
max_results?, location?, anchor_lat?, anchor_lng?, radius_meters?}`。`query` 必填；
`max_results` 默认 10；两个 anchor 必须成对且合法；只有存在该坐标对时才接受
`radius_meters`。在通用 `.search` fallback 之前新增专用 `_parameters_for_tool` 分支，
完成 `max_results -> limit`、固定 domain、`anchor_lat/anchor_lng -> center` 和
`radius_meters -> radius_m`。文本 `location` 只能参与有界搜索 query，adapter 不得
将它 geocode 或当作坐标；未知字段直接拒绝，不能转发。

必须新增明确的 `normalize_tool_items` 的 `local.*` 分支，否则当前 generic normalizer
会丢弃整个 MCP envelope。映射为：`poi_id -> id`、facade 固定 domain -> `domain`、
`name -> title`、可空 `address -> subtitle`，以及 coordinates/rating/URL；
`categories -> tags`；排序后的 `source_names -> source` 得到一个有界字符串；
`match_reasons -> why` 得到一个确定性有界字符串。输出采用现有 internal
RecommendationItem fields；MCP diagnostics/provenance 只暂存 `raw`，随后由当前
client-safe projection 移除。现有 string 类型的 `source`/`why` 绝不能接收 array。

上述分支让 `hotel` 与 `attraction` 接入 generic graph。Restaurant 当前是独立路径，
因此项目还必须增加 standalone-only `local_restaurant_projection`：提取成功的
`local.restaurant.search` execution，并在当前 standalone
consistency/ranking/public projection 前融合/去重。Projection 采用以下完整、确定性
映射：

| MCP item 字段 | 现有 `Restaurant` 字段与规则 |
|---|---|
| `poi_id`、`name`、`address` | 分别映射到 `id`、`name`、`address`；可空 address 保持 null |
| `rating`、`reviews_count`、`phone`、`coordinates` | 直接按类型映射，其中 `coordinates -> gps_coordinates` |
| `categories` | 排序、有界的 `highlights`；v1 没有可靠来源，因此 `cuisine`、`type`、`area`、`location` 为 null |
| `price_level` | 不转换成 SGD；`price` 与 `price_per_person_sgd` 为 null，server-side warning 记录被丢弃的 ordinal |
| `distance_m` | 为 null，或在 `distance_or_walk_time` 中确定性显示整数文本如 `120 m away`；不得称为步行时间 |
| `url` | 可空 `reference` |
| `source_refs` | 映射到 `sources: Dict[str,str]`：每个 provider 取字典序第一项的 `provider_record_id`；原生 ID 为空时用不透明 `source_observation_id`；完整 refs 只保留在有界 server metadata |
| `match_reasons` | 通过 allowlist 生成一个有界句子，并同时赋给字符串字段 `why` 与 `reason` |
| v1 无对应字段 | `open_hours_note`、`flavor_match`、`purpose_match` 均为 null，不得编造 |

Local description 或留存 provider 文本不进入 LLM prompt，结果也不能伪装成 Google
Maps/Yelp 数据。Core 中，当 `execution_context=itinerary` 时 WP7 排除全部三个 local
facade；是否让 itinerary 使用由导师在验收后决定。Contract test 必须证明 generic 与
standalone restaurant 输出均通过当前 strict API validator。

三个 facade 都注册进 WP7 health overlay。Probe 在有界 deadline 内检查 MCP transport
handshake、`list_tools` 条目和冻结 schema hash。本地 server/schema 不可用时，WP7 必须
在 LLM 看到工具前移除这些 facade；公网 provider 故障本身不能隐藏健康的本地工具。

写入侧在 WP7 完成 provider batch 规范化后，由 generic/restaurant graph 到 service
的边界调用受 feature flag 控制的异步 `poi_observation_sink`。它不能放在同步
ToolRegistry worker 内，因此不会延长 provider 的物理 timeout 或导致 provider 调用
被重试。Sink 记录成功、空结果和失败 batch（失败 batch 的 observations 为空，
`provider_errors` 非空），以 `batch_id` 保证幂等，并具有有界 queue/deadline。
`best_effort` 模式继续返回推荐并附类型化持久化 warning；仅用于评测的 `required`
模式会显式失败以测试事务语义。任何请求都不得静默丢失。

Sink 只接受 WP7 的外部来源 observation。WP7 必须产生单独的 external-only batch；sink
还要防御性拒绝任何 `provider_id=local-poi-mcp` 或 `tool_name` 以 `local.` 开头的
observation，返回 `SELF_INGEST_FORBIDDEN`，且不得改变 entity/source/recall-membership
行数或 `last_seen_at`。本地 MCP search 是读取已有 POI，不是新的 provider observation。
若开启 access log，只能追加包含 query hash 与返回 `poi_id` 的有界 audit event，绝不能
重新进入 ingestion contract。上述成功、空结果与失败记录要求适用于每次**外部**召回。

此 adapter 由功能开关控制。关闭功能或本地 MCP 服务不可用时，现有在线流程应
保持不变。学生不得修改 itinerary；验收后是否供 itinerary 使用由导师决定。

## 交付物

1. **D1 - 契约包与数据说明书。** JSON Schema、示例、服务提供方字段保留矩阵、
   威胁模型，以及与 WP7 兼容的固定样例生成器。
2. **D2 - 数据库与迁移。** Repository 接口、SQLite WAL 实现、约束、索引、迁移/
   回滚检查、备份恢复与过期清理。
3. **D3 - 身份解析流水线。** 原生 ID/确定性 key 精确匹配，名称/地址/坐标候选
   生成，保守的模糊评分、ambiguity queue 和可逆合并审计。
4. **D4 - 事务型写入器。** 批次校验、幂等 upsert、并发写入、崩溃/重启测试及
   类型化 receipt。
5. **D5 - 本地检索引擎。** 文本、类别、空间和新鲜度过滤，有界排序、cursor
   分页及分数/原因 diagnostics。
6. **D6 - MCP 服务与一致性测试。** 必做工具、声明的输入/输出 schema、内存 client
   测试、stdio 演示、大小/时间限制和安全错误。
7. **D7 - 智能体适配与现场演示。** 功能开关下的 facade ToolSpec、契约映射、
   fallback，以及“先在线写入、再在 provider 故障时本地检索”的演示。
8. **D8 - 可复现评测。** 一条离线命令生成逐例输出、汇总指标、置信区间、时延、
   存储规模和版本元数据。

## Interim Report（必交，项目中期/第一学期期末）

Interim Report 是正式交付物，准备报告所需时间已经计入工作量。报告必须包含：

- 学生自行绘制的现有 POI 召回、规范化和智能体工具调用路径，以及拟采用的准确
  接入点；
- 对无持久化 baseline 的复现和已测得的重复记录样例；
- 冻结的 v1 输入输出 schema、数据库 ER 设计、数据保留决策、威胁模型与评测
  计划；
- 第二学期的分工及风险清单。

中期阶段可以提交初步写入器、MCP 调用或 UI 演示，但这些均为**可选**。只要系统
理解、契约、baseline 证据与实验计划完整，即使尚无生产功能，也可以形成一份
扎实的 Interim Report。

## 评测方案

- 从至少 200 个 POI、600 条观察构建 gold clusters；两名标注者共同标注一个分层
  子集。按 canonical POI 与地理区域切分，禁止随机切分派生 pair。
- 比较原生 ID 精确匹配、规范名称+距离、当前批内 heuristic 和拟议分阶段 resolver。
  接第三个 arm 之前要先知道两件事：所谓"当前批内 heuristic"指的是
  `generic_graph._same_recommendation` + `_merge_recommendation_items`，而它
  **只对酒店和景点存在**——餐厅路径（`restaurant_graph.py`）完全没有去重，
  `gmap.source_matcher` 是个被 allowlist 过滤掉的 `passthrough` 空壳。所以在
  餐厅域，这个 arm 要作为**移植过来的** heuristic 来跑并如实标注；在酒店和景点
  域它才是真正的现任方案。
  报告候选召回、pairwise precision/recall/F1 与 B³ 聚类指标；误合并须独立报告，
  且其代价高于 abstain。
- 在许可保存的 snapshot 上建立 50-80 个固定本地检索 query。汇集所有系统的
  top-20，以盲评方式给出 0/1/2 相关性。报告 NDCG@10、judged-pool Recall@10、
  零结果率、来源覆盖和新鲜度切片；这不是全 catalogue recall。
- 测试重复、乱序及并发批次、commit 前注入崩溃、复制样例上的迁移升降级、过期、
  merge undo、非法 MCP 请求、cursor 篡改、类似提示词的 provider 文本和数据库
  故障。
- 在命名硬件上以 1 万、10 万，以及硬件允许时 100 万条来源观察做性能测试。所有
  验收测试均不得依赖网络。

## 可衡量成果

| | 目标 |
|---|---|
| **验收** | 重复/乱序批次样例的幂等性达到 100%；相同 ID 对应不同内容时必须全部拒绝 |
| **验收** | 同一原生 provider record 出现在两个不同 batch 时，只产生一个 source record/entity，并保留两条带原 rank 的不可变 `poi_recall_observation` |
| **验收** | 崩溃/故障测试中不存在部分提交；重启及备份恢复后的逻辑检索结果等价 |
| **验收** | 实体隔离测试上的 pairwise precision 与 B³ precision 均不低于 0.95，blocker/candidate recall 不低于 0.95；同时完整报告 recall、F1 与 ambiguity rate |
| **验收** | 相较 current-run-only retrieval，locked paired 95% CI 的 NDCG@10 改善下界高于试点后冻结的最小效应；若为零结果，须如实报告且仍满足全部系统指标 |
| **验收** | 在 10 万条观察、`limit=10` 下，声明笔记本上的 `search_local_pois` p95 不超过 100 ms；始终执行返回大小与候选数上限 |
| **验收** | 所有样例的 MCP 输入与 structured output 均通过校验；非法请求以类型化错误结束，且 SQL/secret 泄漏为零 |
| **验收** | Facade test 证明 `max_results -> limit`、固定 domain、成对 `anchor_lat/anchor_lng -> center`、`radius_meters -> radius_m` 以及 text-only `location`；generic hotel/attraction 和 standalone restaurant 结果通过当前 strict API validator，`source`/`why` 为字符串且不虚构 item ID |
| **验收** | `provider_id=local-poi-mcp` health fixture 在 MCP handshake/schema 失败时于 LLM 前隐藏三个 facade，并且只按 WP7 recovery policy 恢复 |
| **验收** | 将 local MCP 输出重放给 sink 时返回 `SELF_INGEST_FORBIDDEN`，entity/source/recall 行数与 `last_seen_at` 均不变 |
| **验收** | 功能关闭时 MetaRec 输出不变；MCP 故障时能够 fallback 且无重试循环；功能开启时 WP7 在每个 itinerary catalog 中排除全部三个 local facade |
| **拓展** | 通过同一一致性测试的 PostgreSQL repository adapter |
| **拓展** | 用于检查模棱两可 merge/split 的人工审核 UI |

质量阈值须在第一学期试点后、锁定测试启封前冻结。未取得检索提升仍可形成有价值
的研究结论，但不能用来免除契约、隐私或正确性要求。

## 工作量计划（3 人，2 个学期）

| 阶段 | 周数 | A：数据/身份 | B：存储/写入 | C：MCP/检索/接入 |
|---|---|---|---|---|
| 理解与冻结 | S1 w1-4 | 来源字段、匹配指南、gold universe 计划 | ER 模型、事务、保留策略 | 智能体/MCP 路径、schema、baseline runner |
| 第一版实现 | S1 w5-9 | normalizer 及精确/候选规则 | migration、repository、批次幂等 | 本地检索与内存 MCP client |
| 中期 | S1 w10-13 | 试点标注与错误切片 | 事务/保留设计；migration 或 crash fixture 可选 | MCP 接入设计/fixture；in-memory demo 可选；共同完成 Interim Report |
| 完整系统 | S2 w1-5 | 模糊评分、ambiguity、undo | 并发、备份恢复、规模索引 | cursor、上限、facade ToolSpec 与 fallback |
| 锁定评测 | S2 w6-10 | 聚类与检索标注 | 正确性/规模 benchmark | MCP/接入/故障 benchmark |
| 交付 | S2 w11-13 | 共同完成复现运行、报告、文档、演示及答辩准备 | | |

## 挑战与风险

- **身份不等于字符串相同。** 连锁分店、同址商户、迁址及双语别名都需要书面身份
  定义。
- **服务条款优先于“希望缓存”。** 无权保留的字段必须跳过或到期清理；hash 不是
  原数据副本，也无法恢复原内容。
- **没有来源信息就难以撤销误合并。** 每次合并均需保存来源成员与审计记录；只存
  canonical 值远远不够。
- **MCP 是攻击边界。** 必须使用有界 schema/结果大小、参数化 SQL、只读工具、
  默认本地 transport 和恶意文本样例。
- **benchmark 泄漏。** 只在 development POI 上调整阈值，locked 实体与 query
  仅启封一次。

## 编码智能体与独立思考

编码智能体可以辅助搭建 SQLAlchemy model、migration、Pydantic schema、索引和
MCP handler。答辩将重点考查脚手架无法替学生证明的内容：POI 身份定义、数据
保留政策、事务与幂等语义、实验抽样、阈值选择，以及对误合并和检索失败的分析。

## 边界

学生可以新增独立的本地 POI package、MCP server/client、fixture adapter 与受
功能开关控制的 ToolRegistry facade。不得编辑 itinerary 模块、求解器或检索逻辑，
也不得在未经审核的情况下把本地数据库作为生产推荐的权威来源。不得提交凭证、
原始私密 query 或未获许可的 provider catalogue。参见[全项目规则](../README-zh.md)。

## 阅读材料

| 资料 | 阅读目的 |
|---|---|
| [Model Context Protocol 当前规范](https://modelcontextprotocol.io/specification/latest) | 工具发现/调用、JSON Schema、structured result 与错误契约；须锁定实际使用的 revision |
| [官方 MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) | 类型化 server/client 实现与内存一致性测试；须锁定受支持版本 |
| Konda 等，**Magellan: Toward Building Entity Matching Management Systems**，VLDB 2016（[论文](https://www.vldb.org/pvldb/vol9/p1197-pkonda.pdf)） | 抽样、标注、blocking 与 matching 的端到端流程 |
| Bagga 与 Baldwin，**Entity-Based Cross-Document Coreferencing Using the Vector Space Model**，1998（[ACL](https://aclanthology.org/P98-1012/)） | B³ 聚类指标，以及为何 pair accuracy 不足以代表聚类质量 |
| SQLite [transaction](https://www.sqlite.org/lang_transaction.html) 与 [WAL](https://www.sqlite.org/wal.html) 文档 | 崩溃、读写并发和持久化语义；仍须以故障测试验证 |

# WP0 · 将播客推荐作为 MetaRec 新领域

**简体中文** | [English](README.md)

> 遇到不熟悉的术语，请查阅[统一术语表](../README-zh.md#术语表)。

| | |
|---|---|
| **人数** | 1 人 |
| **难度** | 中等（●●●○○） |
| **学生能力提升** | 推荐系统设计、API 集成、实体身份、可复现实验、端到端交付 |
| **核心成果** | 一个受 feature flag 控制、能进入现有 generic 结果/API/UI 链路的播客领域 |
| **核心指标** | NDCG@10、约束满足率、重复率、provider 覆盖、p95 延迟和回归安全 |

## 背景与选择本项目的理由

播客发现浓缩了许多真实推荐问题：目录有不完整的重叠，节目标题和
feed 会变化，流行度信号在 provider 之间不可直接比较，而且结果还要
满足语言、主题和内容安全偏好。只调用一个搜索接口并不能解决这些问题。

本题适合希望独立负责一个可见功能的学生。学生会亲历候选召回、实体匹配、
可解释排序、故障处理和公平的离线评测，并学习如何在不破坏既有领域的前提下
扩展强类型 Agent 系统。最终功能便于演示；即使复杂排序器没有击败调优后的
简单 baseline，严谨的负结果和误差分析仍可形成优秀报告。

MetaRec 目前有七个可执行领域。播客是新增的非 POI 领域，必须复用 general
推荐链路，绝不能进入餐厅、酒店和景点的 itinerary 规划。

## 问题定义

把节目级播客推荐作为 MetaRec 第八个领域。初始设计使用两个获批目录/搜索 provider
contract 与冻结 snapshot（Podcast Index 与 Apple Search），把结果规范化为保留来源的统一候选，
保守去重，应用查询和用户约束，排序后返回现有 MetaRec 推荐条目契约。

核心范围只包含播客节目/feed，不包含单集推荐、转录、音频下载、播放、订阅导入
或新聊天 UI。如果 provider 条款或访问方式已变化，只能在第 1 周经导师批准后替换。
Core 要求一个端到端 live adapter，以及两个 provider 的 fixture/replay adapter 来做
fusion 研究；只有开题时已提供凭证和现行条款时，第二个 live provider 才是必做，否则
属于 stretch。冻结 fixtures 始终必交，因此外部访问不能阻塞验收。

## 研究问题

1. 相比任一单 provider，双 provider 候选融合能否提升有标注的 top-10 相关性和
   覆盖，同时把重复率控制在可接受范围？
2. 怎样的身份规则能安全链接跨 provider 的同一节目，又避免误合并同名节目？
3. 小型、可解释、约束感知的排序器能否击败 provider 原始顺序/流行度 baseline，
   并在单 provider 故障时保持可复现行为？

## 范围与系统边界

- 只在必要位置扩展 routing/domain lock、偏好定义、profile slice、工具注册、generic
  候选规范化/排序、严格 API 类型和现有通用卡片。
- 针对合规、最小化 fixture 实现两个有界且强类型的 provider adapter，并至少启用一个
  live feature。凭证只来自环境变量；超时、限流、`Retry-After` 和类型化部分失败不得
  泄露 secret。Fixture-only 的第二 adapter 绝不能被标为 live。
- 复用 generic graph；不得建立播客专属 orchestration graph、修改 itinerary 模块
  或重做全局 router。
- Provider 的描述、URL 和图片均是不可信数据：显示时转义，绝不进入 system/developer
  prompt。
- 新领域受 feature flag 控制；关闭时，原有所有领域在版本化公开响应边界上保持不变。

## 完整输入输出契约

以下均为规范性的 v1 形状。JSON Schema 在每一层都设置
`additionalProperties: false`。明确命名的 `extensions` 也是版本化、可判别的
强类型 schema，并非自由 map。时间使用 UTC；未知值为 `null`，不得臆造默认值。

### 1. 领域输入：`PodcastRecommendationRequestV1`

```json
{
  "schema_version": "podcast-request/1.0",
  "request_id": "opaque-id",
  "query": "适合初学者的新加坡科技播客",
  "preferences": {
    "topics": ["technology"],
    "creator": null,
    "languages": ["zh", "en"],
    "explicit_content": "exclude",
    "region": "SG"
  },
  "use_online_agent": true,
  "top_k": 10,
  "seed": 42,
  "context": {
    "conversation_id": "optional",
    "task_id": "optional"
  }
}
```

`query` 是非空且有长度上限的字符串，`top_k` 为 1–20。
`explicit_content` 只能是 `allow`、`exclude` 或
`strict_unknown_excluded`；`languages` 使用 BCP-47，`region` 使用 ISO
国家代码。认证用户 ID 由服务端注入，不接受客户端声明。当前请求字段优先于 profile。

外部入口仍是既有 MetaRec `/api/process`。此对象是 routing 与偏好融合后产生的
强类型领域请求，使项目无需运行聊天模型也能单测。

### 2. Provider adapter 输入输出

Planner 不直接构造该对象。每个不可变 registered `ToolSpec` 固定一个
`provider_id`（初始映射为 `podcastindex.podcast.search` → `podcastindex`、
`apple.podcast.search` → `apple`）。Planner 可见的 input schema 只包含
`query`、`max_results`、`region`、`languages` 与 `explicit_content`，不含
`provider_id`、credential、endpoint、timeout、health 字段或内部 `limit`。所选
工具通过 catalog membership 与 dispatch 检查后，server/tool adapter 才构造
`PodcastProviderSearchV1`，执行 `max_results -> limit`，从所选
`ToolSpec.provider_id` 注入 provider，并注入请求剩余 deadline。Planner/model 参数
若声明 `provider_id`，会作为未知字段被拒绝，绝不能借此把一个工具重定向到另一个
provider。

这项转换有明确的 generic-graph bridge。为 `GenericRuntimeState` 和
`run_generic_domain_graph` 增加有界、可选 `top_k` 参数，默认值为 10，因此所有现有
caller 保持不变。在通用 `.search` fallback 前，对两个 dotted podcast tool name 增加
专用分支，从已校验的当前 query 与 fused podcast preferences 生成 `{query,
max_results: top_k, region, languages, explicit_content}`。ToolSpec 先验证该对象，之后
只有 server adapter 能构造下方 internal request。本次请求偏好保持现有最高优先级，
超出范围的值截断（clamp）到 v1 的 1–20 范围；planner 不能选择 provider 或增加剩余 deadline。

因此每个 provider adapter 接收同一个**内部** `PodcastProviderSearchV1`：

```json
{
  "schema_version": "podcast-provider-search/1.0",
  "provider_id": "podcastindex",
  "query": "适合初学者的新加坡科技播客",
  "region": "SG",
  "languages": ["zh", "en"],
  "explicit_content": "exclude",
  "limit": 20,
  "deadline_ms": 5000
}
```

每次执行（包括失败）都返回类型化 envelope：

```json
{
  "schema_version": "podcast-provider-result/1.0",
  "provider_id": "podcastindex",
  "status": "success",
  "retrieved_at": "2026-08-20T10:00:00Z",
  "items": [],
  "latency_ms": 240,
  "error": null,
  "rate_limit": {"retry_after_ms": null},
  "fixture_or_live": "fixture"
}
```

`status` 为 `success`、`partial`、`timeout`、`rate_limited`、
`unavailable` 或 `invalid_response`。一个来源的部分/完全失败不能清除另一来源已取得的候选。
上例全部 top-level field 必填。成功时 `error=null`；否则为
`{code, message, retryable, http_status}`，其中 message 安全且有界、HTTP status 可为
null integer；`rate_limit.retry_after_ms` 可为 null/non-negative。`items` 始终为
数组，并通过下面固定的 record schema。Envelope `provider_id`、每条 record 的
`provider_id` 与不可变 `ToolSpec.provider_id` 必须完全相同；不一致时该 execution
为 `invalid_response`，其中 items 不得进入 normalization。

#### `PodcastProviderRecordV1`

Record 的每个字段都必须出现。“可空”表示 JSON value 可以为 `null`，不表示
可以省略该 key。

```json
{
  "schema_version": "podcast-provider-record/1.0",
  "provider_id": "podcastindex",
  "native_id": "123",
  "podcastindex_id": "123",
  "apple_collection_id": null,
  "title": "Example Show",
  "creator": "Example Studio",
  "description": "Provider supplied text",
  "language": "en",
  "categories": ["technology"],
  "explicit": false,
  "image_url": "https://example.invalid/image.jpg",
  "destination_url": "https://example.invalid/show",
  "feed_url": "https://example.invalid/feed.xml",
  "podcast_guid": null,
  "episode_count": 120,
  "latest_release_at": "2026-08-18T00:00:00Z",
  "provider_popularity": null,
  "extensions": {
    "schema_version": "podcast-provider-extensions/1.0",
    "podcastindex": {
      "itunes_id": "456",
      "medium": "podcast",
      "locked": false,
      "dead": false,
      "last_http_status": 200,
      "original_feed_url": null
    },
    "apple": null
  }
}
```

| 字段 | 必填 | 可空 | 类型与规则 |
|---|:---:|:---:|---|
| `schema_version` | 是 | 否 | 固定为 `podcast-provider-record/1.0` |
| `provider_id` | 是 | 否 | `podcastindex` 或 `apple`；必须匹配 ToolSpec 与 result envelope |
| `native_id` | 是 | 否 | provider native ID 的有界 canonical string |
| `podcastindex_id` | 是 | 是 | Podcast Index 时非空且与 `native_id` 完全相同；Apple 时为 null |
| `apple_collection_id` | 是 | 是 | Apple 时非空且与 `native_id` 完全相同；Podcast Index 时为 null |
| `title` | 是 | 否 | 非空且有界的展示标题 |
| `creator`, `description` | 是 | 是 | 有界的 provider-supplied string |
| `language` | 是 | 是 | 一个已验证的 BCP-47-style tag |
| `categories` | 是 | 否 | 去重且有界的 string array；无数据时为空数组 |
| `explicit` | 是 | 是 | Boolean；null 表示 unknown，不能当作 false |
| `image_url`, `destination_url`, `feed_url` | 是 | 是 | 经解析和大小检查的 absolute allowed-scheme URL |
| `podcast_guid` | 是 | 是 | 有界的 documented GUID；不能从其他字段推测 |
| `episode_count` | 是 | 是 | 非负整数 |
| `latest_release_at` | 是 | 是 | RFC 3339 UTC timestamp |
| `provider_popularity` | 是 | 是 | `{value, scale_id, higher_is_better}`，value 为有限数值、scale 是文档化 provider-local 定义；未经冻结校准不能跨 provider 比较 |
| `extensions` | 是 | 否 | 严格为下述一个 typed `PodcastProviderExtensionsV1` |

Schema bounds 是固定契约而非实现建议：ID 为 1–128 字符，title 1–500，creator
最多 500，description 最多 4,000，GUID 最多 512，每个 URL 最多 2,048。
Categories 最多 32 项，每项 1–100 字符。Image/destination URL 只允许 `https`；
feed URL 允许 `http` 或 `https`，均禁止 userinfo。非空 `provider_popularity`
只能有上表三个 key；`scale_id` 是该 record schema 允许的、1–64 字符的 adapter
registry ID；所有 numeric value 必须有限。

`PodcastProviderExtensionsV1` 的 `schema_version`、`podcastindex` 与 `apple`
三个 key 均必填。Podcast Index record 中 `podcastindex` 非空、`apple=null`；
Apple record 反之。`PodcastIndexExtensionsV1` 的六个 key 全部必填且 value 均
可空；非空值分别校验为：`itunes_id` canonical string、`medium="podcast"`、
`locked`/`dead` boolean、`last_http_status` 100–599 integer、
`original_feed_url` 已验证 URL。`ApplePodcastExtensionsV1` 的五个 key 全部
必填：`artist_id` canonical string、`primary_genre_name` 有界 string、
`track_count` 非负整数、`country` ISO code 可空；`genre_ids` 为必填非空值的
有界 string array，未知时使用空数组。所有可空 extension key 仍必须出现，所有
extension schema 均设置 `additionalProperties:false`；allow-list 外的 provider
field 直接丢弃，不得保留。

V1 中，identifier extension 为 1–128 字符；`medium` 只能是 `podcast` 或 null；
genre name 最多 200 字符；`genre_ids` 最多 32 项，每项 1–64 字符；`country`
是 ISO 3166-1 alpha-2 code。这些 limit 与 enum 只有提升 schema version 才能改变。

Credential、request/response header、cookie、request signature、任意 provider
JSON 和完整 raw HTTP request/response body 均禁止进入 record、extensions、
fixtures、logs 或 candidate pipeline。

#### WP7 health、probe 与 LLM 前 scoping

Podcast tools 是 WP7 provider/tool policy registry 中的普通条目；本项目消费
[WP7 health/scoping contract](../WP7-entity-resolution/README-zh.md)，不另建第二套
health system。每个 ToolSpec 声明不可变
`provider_id`、configuration requirements、probe policy 与 domain/tags。WP7
把 configuration readiness、provider 条款允许时有预算且缓存的 active probe，
以及真实 dispatch 的被动 typed observation 合并为 `HealthSnapshotV1`。正常请求
只读缓存 snapshot，绝不能每个 user query 都发起新 probe。

在 generic seed pass、gather reasoner 或任何 LLM 看到工具名之前，服务端必须为
`domain=podcast` 解析一个 WP7 `ScopedToolCatalogV1`。展示给 LLM 的文字工具列表与
SDK tool definitions 必须从同一 catalog 投影。`down` 和 `misconfigured` 完全
隐藏；`recovering` 在 WP7 half-open success rule 通过前保持隐藏；`degraded` 和
stale/`unknown` 遵守冻结的显式 request policy。Fixture-only 或缺 credential 的
adapter 也被排除，绝不能被宣传为 live。WP5 只能保持或缩小该集合，不能重新加入工具。

Dispatch 再执行一次 catalog membership 与当前 health 检查。Provider 若在
planning 后变为 unavailable，应在原 deadline 内返回 typed `unavailable`
execution，其他 provider 的候选仍保留。若没有 eligible podcast tool，LLM 不会
收到任何 podcast tool definition，系统直接返回 typed `no_eligible_tools`
degraded result，且不产生无效 provider call。Execution/debug metadata 只记录
`catalog_id`、`health_snapshot_id`、tool name、固定 provider ID 与安全 outcome；
绝不包含 probe body、credential 或 account/quota detail。

### 3. 内部统一候选：`PodcastCandidateV1`

```json
{
  "schema_version": "podcast-candidate/1.0",
  "candidate_id": "podcast:feed-sha256:...",
  "title": "Example Show",
  "creator": "Example Studio",
  "description": "Provider supplied text",
  "language": "en",
  "categories": ["technology"],
  "explicit": false,
  "image_url": "https://example.invalid/image.jpg",
  "destination_url": "https://example.invalid/show",
  "feed_url": "https://example.invalid/feed.xml",
  "episode_count": 120,
  "latest_release_at": "2026-08-18T00:00:00Z",
  "identity_keys": {
    "podcast_guid": null,
    "normalized_feed_url": "https://example.invalid/feed.xml",
    "podcastindex_id": "123",
    "apple_collection_id": "456"
  },
  "provider_refs": [
    {"provider_id": "podcastindex", "native_id": "123", "retrieved_at": "2026-08-20T10:00:00Z"}
  ],
  "field_sources": {"title": ["podcastindex"], "language": ["podcastindex"]},
  "extensions": {
    "schema_version": "podcast-candidate-extensions/1.0",
    "provider_records": [],
    "merge_warnings": []
  }
}
```

`candidate_id` 不受 provider 或返回顺序影响。身份解析按冻结顺序执行：文档明确的
跨来源 ID、精确 GUID、规范化 feed URL，最后才把“标题+创作者”作为候选对。
模糊候选只在阈值经开发集调优并冻结后才能合并；不确定时保留两项并生成内部 warning。
冲突字段及来源保存在 typed `extensions.provider_records`/`field_sources`，公开展示值
遵循可复现的固定优先级。`PodcastCandidateExtensionsV1` 只能有例子中的三个字段：
固定 `schema_version`、有界且已通过验证的 `PodcastProviderRecordV1` 数组，以及
有界 `merge_warnings` 数组。每个 warning 是从版本化 enum/ID array 得到的
`{code, provider_refs, fields}`。这里没有自由 provider map，并设置
`additionalProperties:false`。

### 4. 排序输入输出

规范化和去重后，generic graph 调用 `PodcastRankerV1`：

```json
{
  "schema_version": "podcast-ranker-request/1.0",
  "request_id": "opaque-id",
  "query": "适合初学者的新加坡科技播客",
  "preferences": {
    "topics": ["technology"],
    "creator": null,
    "languages": ["zh", "en"],
    "explicit_content": "exclude",
    "region": "SG"
  },
  "candidates": [],
  "top_k": 10,
  "seed": 42
}
```

```json
{
  "schema_version": "podcast-ranker-result/1.0",
  "ranked": [
    {
      "candidate_id": "podcast:feed-sha256:...",
      "rank": 1,
      "score": 0.82,
      "score_components": {
        "query_match": 0.9,
        "topic_match": 1.0,
        "language_match": 1.0,
        "freshness": 0.5,
        "provider_evidence": 0.7
      },
      "reason_codes": ["topic_match", "language_match"]
    }
  ],
  "excluded": [
    {"candidate_id": "podcast:...", "reason_code": "explicit_or_unknown_in_strict_mode"}
  ],
  "ranker_name": "podcast_weighted_v1",
  "ranker_version": "1.0",
  "warnings": [],
  "latency_ms": 3
}
```

硬性当前请求约束先于打分，绝不能被流行度或历史 profile 覆盖。排序器只能重排或排除
输入候选，不能虚构节目。小型加权可解释排序器为核心；只有在获得合法 interaction
数据和无泄漏切分后，学习式 hybrid 才是 stretch。

### 5. 系统输出及公开投影

内部领域结果为：

```json
{
  "schema_version": "generic-domain-result/1.0",
  "domain": "podcast",
  "items": [
    {
      "id": "podcast:feed-sha256:...",
      "domain": "podcast",
      "title": "Example Show",
      "subtitle": "Example Studio",
      "description": "Provider supplied text",
      "image_url": "https://example.invalid/image.jpg",
      "url": "https://example.invalid/show",
      "rating": null,
      "reviews_count": null,
      "source": "podcastindex+apple",
      "tags": ["technology", "en"],
      "why": "Matches requested topic and language.",
      "gps_coordinates": null,
      "raw": {
        "schema_version": "podcast-internal-raw/1.0",
        "candidate_id": "podcast:feed-sha256:...",
        "candidate_extensions": {
          "schema_version": "podcast-candidate-extensions/1.0",
          "provider_records": [],
          "merge_warnings": []
        }
      }
    }
  ],
  "executions": [],
  "metadata": {"candidate_count": 30, "provider_count": 2, "ranker_version": "1.0"},
  "errors": []
}
```

Generic internal `raw` 是一个**临时且受限的兼容容器**，绝不表示可以保存
provider payload。Podcast 的 `raw` 必须通过 `PodcastInternalRawV1`，并且只能有
例子中的三个字段：`schema_version`、一致的 `candidate_id`，以及 typed
`PodcastCandidateExtensionsV1`。因此它只能含已验证、最小化的
`PodcastProviderRecordV1` projection 和 typed merge warning。未知 key、任意嵌套
JSON、完整 HTTP object、header、credential、request/response body 均在 adapter
边界拒绝并丢弃，不能换一个名称塞入 `raw`。

该容器、provider execution、score detail、feed URL 与内部 warning 只能按现有
debug/retention policy 保留在服务端。Client-safe serializer 在验证
`RecommendationResult` / `RecommendationItemAPI` 前删除整个 `raw` 字段；frontend
type 和网络响应绝不会收到它。`why` 由 reason code 确定性生成一个有界字符串，
不允许 LLM 虚构简介或推荐理由。

## 接入顺序

1. 冻结源代码 commit，把 `podcast` 加入可执行领域枚举、双语 routing alias 和
   domain-lock selector，但绝不加入 itinerary enum。你要扩展的双语 alias 就是
   `langgraph_metarec/nodes/domain.py` 里的 `DOMAIN_KEYWORDS`，目前正好七个领域
   （`restaurant`、`hotel`、`attraction`、`music`、`movie`、`book`、`product`），
   每个都有一份英文和一份中文关键词表。加之前先搞清匹配规则：英文条目按完整
   词/短语匹配，中文条目按子串匹配——像 `播` 这样随手加的关键词会在无关 query 上
   误命中。
2. 在 `preference_specs.py` 里添加播客偏好字段（`topics`、`creator`、`languages`、`explicit_content`、`region`），并验证"当前请求 > profile"的
   优先级。UI 的分领域偏好表单就是由那里的 `supported_domains()` 和
   `build_domain_form()` 生成的，所以一个能被路由到、却没进这张表的新领域，会
   得到一个没有表单的确认步骤。字段类型只能取现有的 `FIELD_TYPES` 集合
   （`select`、`multiselect`、`text`、`range`、`date`、`time`、`number`），
   v1 不要引入新的控件类型。
3. 为每个 live-ready dotted ToolSpec 注册不可变 provider ID、WP7 health/probe policy
   和严格的 planner-visible `{query,max_results,...}` schema；增加 generic 专用
   parameter bridge 与 server-side `max_results -> limit` 映射。两个 fixture adapter
   单独注册；未获批访问的 provider 保持 disabled，并且不进入 live registry。
4. 构造任何 generic-reasoner/LLM 工具文字或 SDK definition 前，先解析一个 WP7
   `HealthSnapshotV1`/`ScopedToolCatalogV1`；只有 catalog membership 成功后，才由
   服务端注入 provider ID 与 deadline。
5. 在现有 generic 候选召回后，以 `METAREC_PODCAST_DOMAIN` 控制规范化、链接和排序。
6. 映射到现有 service 和通用卡片；重新生成/检查前后端类型，不向公开响应塞入 raw。
7. 开启前先通过七个原领域的 feature-off regression 以及 route/itinerary 不变量测试。

## 交付物

1. 版本化 JSON Schema、data sheet、身份策略和扩展点检查表。
2. 两个通过 fixture conformance 的强类型 provider adapter，含限额/错误分类；另有至少
   一个带不可变 provider ID、WP7 health/probe registration、scoped-catalog fixtures、
   credential gate 与 smoke 命令的 live ToolSpec。
3. 候选规范化器、保守跨来源解析器和 merge audit fixture。
4. 可解释、约束感知的排序器、baseline 和确定性 reason。
5. 受 feature flag 控制的 routing、偏好、profile、service contract 和通用 UI 接入。
6. 一条命令离线评测、provider outage 演示、回归套件和可复现交付包。

## Interim Report（项目中期/第一学期期末，必修）

Interim Report 是计分的项目交付物，其准备工作计入总 workload。必须包含：

- 学生独立绘制从 domain routing、偏好、WP7 cached health/probe evidence、
  `ScopedToolCatalogV1`、LLM 前工具隐藏、generic 规范化/排序、service 投影到 UI
  的完整 trace，并明确解释播客为何不能进入 itinerary；
- 使用冻结 fixture 复现既有领域 baseline 和单 provider 播客 baseline；
- 冻结 v1 request、provider-search/result/record/extensions、candidate、
  internal-raw、ranker 与 public-result schema；
- provider 访问/条款核查、身份和安全策略、实验切分、leakage audit、风险表及第二学期计划。

此时可以提供 fixture adapter、初始 normalizer、ranker baseline 或 UI mock，但这些
**均为可选**。必修成果是系统理解、契约决策和 baseline 证据。

## 评测与验收

下表每行是一道验收
门槛的摘要；表后的条目是同一批要求的详细规范版本——两者都要读。

| | 目标 |
|---|---|
| **Accept** | 50–80 条冻结分层查询，pooled 盲标 0/1/2；相对 provider-only 与 popularity/order 两个 baseline 报告 NDCG@10 和 judged-pool Recall@10，阈值在开锁定集之前 pilot 冻结 |
| **Accept** | 硬性 explicit/语言约束零已知违反；explicit 状态未知时 strict 模式下排除 |
| **Accept** | provider 顺序永不改变稳定 item ID；重复/过度合并率随产生它的 identity 策略一并报告 |
| **Accept** | 单 provider 故障返回类型化 partial 结果；replay fixtures 无需网络即覆盖双 provider 融合与故障 |
| **Accept** | feature flag 关闭时全部原有领域与 itinerary fixtures 通过；flag-off 输出与冻结的 generic baseline 逐字节一致 |
| **Accept** | provider 记录契约测试在 normalization 之前拒绝每一种缺键、错误类型/可空性、多余 extension 键和 provider 不匹配 |
| **Accept** | 对 WP7 每一种 health 状态，文字工具列表、SDK 定义和 dispatch allowlist 三者一致；被隐藏的工具产生零 provider 调用和类型化 `no_eligible_tools` 结果 |
| **Accept** | 任何 secret、feed 内容或原始 provider 对象都不进入 public response、生成的前端类型或 LLM prompt |
| **Accept** | 若以上契约、安全、identity、可复现与集成各行全部满足，一个站得住的相关性 null 结果同样通过 |

- 制作 50–80 条冻结播客查询，按主题、语言、创作者、explicit policy 和 head/tail
  分层。汇集 provider-only、流行度/原顺序和 proposed system 的 top-20，以盲评方式
  标 0/1/2 相关性。
- 报告 NDCG@10、judged-pool Recall@10、零结果率、provider 覆盖、重复/误合并率、
  约束违规、目录/来源覆盖、p50/p95 延迟和响应大小；不得把 non-empty rate 称为 recall。
- 身份及排序阈值只在开发集调优；锁定 test 只打开一次。必须包含单 provider 与
  确定性 popularity/order baseline。
- 冻结回放是验收主路径，并覆盖双 provider fusion/outage。对可用 provider 的可选有界
  live run 必须记录 provider、时间、查询、响应 hash 和失败，但不得据此声称可复现提升。
- 必须满足的不变量：已知 explicit/language 硬约束零违规；strict 模式排除 explicit
  状态未知项；provider 顺序不改变稳定 ID；单来源故障返回类型化 partial；flag 关闭时
  原领域与 itinerary fixtures 全部通过；secret、feed 内容和 raw provider 对象不进入
  公开响应或 LLM prompt。
- Provider-record contract tests 覆盖两个 discriminated provider variant，并在
  normalization 前拒绝任何缺少 required key、nullability/type 错误、额外 extension
  key、`native_id`/provider-specific ID 不匹配，以及 ToolSpec/envelope/record provider
  不一致的输入。
- 含 `provider_id`、endpoint、credential 或 deadline 的恶意 planner payload 必须被
  拒绝。对 WP7 每个 health state，都要比较文字工具列表、SDK definitions 与 dispatch
  allowlist：`down`、`misconfigured` 和尚未恢复的 tool 在三处都不出现。全部隐藏时，
  provider call 为零并返回 typed `no_eligible_tools`。正常 request burst 还必须遵守
  WP7 cached-probe TTL/budget，而不是逐 query probe。
- Parameter-bridge test 证明 request `top_k -> max_results -> limit`、精确的固定 provider
  注入和本次请求偏好优先级；相同 fixtures 证明所有旧 caller 仍默认 10，且 feature-off
  输出与冻结 generic baseline byte-equivalent。
- Public-serialization snapshot 要注入任意 provider JSON、HTTP body/header、secret-like
  key 与 typed internal extensions。非法 internal value 应验证失败；合法
  `PodcastInternalRawV1` 只能留在服务端，client-safe JSON 与生成的 frontend type 中
  完全没有 `raw` 字段。
- 提升阈值在 pilot 后、锁定测试前冻结。若相关性提升为零，只要契约、安全、身份、
  可复现和接入标准全部达成，仍可形成可信研究结论。

## 工作量计划（1 人，2 学期）

| 阶段 | 工作 |
|---|---|
| 第一学期第 1–4 周 | 理解完整 generic 链路；完成 provider/条款 spike；冻结 schema、fixture、item identity 和评测协议 |
| 第一学期第 5–9 周 | 完成 adapter、normalizer、单 provider/原顺序 baseline 与首批标注 |
| 第一学期第 10–13 周 | Interim Report、契约评审及可选的首个集成切片 |
| 第二学期第 1–5 周 | 跨 provider 解析、约束排序和 feature-flagged 端到端接入 |
| 第二学期第 6–10 周 | 锁定 retrieval、outage、延迟、安全及七领域 regression 评测 |
| 第二学期第 11–13 周 | 误差分析、可复现交接、报告、demo 和答辩准备 |

## 风险与控制

- **Provider 变化或失去访问：** 第 1 周核查；保留合规、最小化 fixtures，并允许一个
  经导师批准的替代项而不改变 v1。
- **跨来源误合并：** 原生 ID/feed URL 优先；模糊规则可 abstain，误合并作为关键错误单列。
- **流行度不可比较：** 不混合文档未定义的数字；使用 query/constraint/evidence 特征及
  provider 内部规范化。
- **范围过载：** 单集、音频、订阅、学习式 routing 和新 renderer 均为 stretch 或排除。
- **实验泄漏：** 查询、标签、阈值和 test 均版本化；LLM judge 不能是唯一主要评审者。

## Coding Agent 与独立思考

Coding Agent 可以搭建 adapter、schema、fixture 和 UI 类型。考核重点是学生必须能解释的
决策：provider 与身份语义、unknown/explicit 政策、排序信号、切分与 judging 设计、
失败分析，以及证明扩展没有改变 itinerary 行为。

## 推荐阅读

| 文献 | 阅读目的 |
|---|---|
| Covington 等，[Deep Neural Networks for YouTube Recommendations（2016）](https://research.google/pubs/deep-neural-networks-for-youtube-recommendations/) | 理解 candidate generation 与 ranking 分层 |
| Rendle 等，[Bayesian Personalized Ranking（2009）](https://www.cs.mcgill.ca/~uai2009/papers/UAI2009_0139_48141db02b9f0b02bc7158819ebfa2c7.pdf) | 从 implicit action 学 pairwise ranking；仅作背景/stretch，不假设 MetaRec 已有 item event |
| Steck，[Embarrassingly Shallow Autoencoders for Sparse Data（2019）](https://arxiv.org/abs/1905.03375) | 获得合法 interaction 后的强简单 baseline |
| Dacrema 等，[Are We Really Making Much Progress?（2019）](https://arxiv.org/abs/1907.06902) | 可复现切分和调优简单 baseline 的重要性 |
| Podcast Index，[API 文档](https://podcastindex-org.github.io/docs-api/) | Provider 鉴权、请求和字段契约；固定所核查版本 |
| Apple，[iTunes Search API 文档](https://developer.apple.com/library/archive/documentation/AudioVideo/Conceptual/iTuneSearchAPI/index.html) | Search/storefront 参数及公开使用约束；实现前重查 |

## 边界

学生可在 feature flag 后修改播客专属 routing 词汇、preference/profile、
ToolSpec/adapter、generic domain 分支、严格 API 类型和通用 UI 支持。不得修改
itinerary planning、替换全局 router、服务端抓取 feed、在无单独获批契约时存储收听历史，
或改变其他领域输出。参见[合集统一规则](../README-zh.md)。

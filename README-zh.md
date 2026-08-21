# MetaRec · 毕业设计题目（AY 2026/27）

**简体中文** | [English](README.md)

本合集包含 10 个围绕 MetaRec 的工程研究型 FYP。此次修订合并了重复的运行时工作，
只保留拥有清晰系统接缝的题目，并把每个非 POI 推荐领域拆成可独立考核的一人项目。

这些题目不只是给 MetaRec 增加功能，也希望吸引学生学习可靠 AI 系统、数据工程、
可观测性、记忆、信息检索或推荐系统评测，并最终获得可演示的完整组件，而非孤立 notebook。

## 题目总览

| ID | 题目 | 人数 | 主要能力提升 |
|---|---|:---:|---|
| [P1](P1-llm-service-management/README-zh.md) | 多来源 LLM 服务管理层 | 2 | provider 适配、预算、结构化输出验证、有界重试和 usage 记账 |
| [P3](P3-local-poi-mcp/README-zh.md) | 本地 POI 记忆与 MCP 检索服务 | 3 | 数据库设计、跨召回身份、事务写入、MCP 和本地检索 |
| [P4](P4-entity-resolution/README-zh.md) | 感知可用性的 POI 召回与实体解析 | 2 | provider 测活、LLM 调用前工具 scoping、单次规范化和真实 API 评测 |
| [P6](P6-preference-memory/README-zh.md) | 经确认、具时间语义的偏好记忆 | 3 | 事实生命周期、冲突/遗忘、query-aware retrieval 和推荐评测 |
| [P8](P8-langgraph-debug-arena/README-zh.md) | Debug Arena 中的 LangGraph 推荐链路可视化 | 2 | 事件埋点、嵌套 graph trace、脱敏和交互调试 |
| [P9](P9-podcast-recommendation/README-zh.md) | 将播客推荐作为新领域 | 1 | 端到端领域扩展、provider 融合、身份与排序 |
| [D1](D1-music-recommendation/README-zh.md) | 会话感知的音乐推荐 | 1 | 顺序推荐及短期/长期兴趣融合 |
| [D2](D2-movie-recommendation/README-zh.md) | 面向冷启动的混合电影/电视剧推荐 | 1 | 协同/内容混合排序和冷启动评测 |
| [D3](D3-book-recommendation/README-zh.md) | 冷启动与多样性图书推荐 | 1 | 身份、混合排序及准确率—多样性权衡 |
| [D4](D4-product-recommendation/README-zh.md) | 约束感知的商品推荐 | 1 | 复杂查询排序、硬约束和可解释性 |

**计划总容量：17 人。** 每个目录均包含一份独立英文 proposal 和一份独立简体中文版。

## 本次调整

- 原 P1、P10 及 P2 中可复用的 fixture/replay 部分合并为一个两人 LLM 管理项目；
  原通用 quality harness 不再作为独立学生依赖。
- P4 现在负责在线 POI provider 测活、动态工具可见性以及单次召回内的规范化/实体解析，
  不拥有持久数据库。
- P3 是新的三人项目，独占获准数据的跨召回 POI 持久化、去重、provenance 和本地
  MCP 检索服务。
- P6 仍为三人项目，但明确三篇论文角色：LaMP 提供检索思路，MemGPT 只提供有界记忆
  架构启发，LoCoMo 提供评测/数据构造启发；不再声称三者都是可以直接部署的方法。
- P8 改为在现有 Debug Arena 中采集和展示真正的 LangGraph 推荐链路事件，不再做
  泛化 trace viewer。
- 播客保留为额外新领域；已经可执行的四个非 POI 领域——音乐、电影/电视剧、图书和
  商品——各自成为一人推荐系统项目。
- 原 P3、P5、P7 题目退役；保留有用论文后删除所有被取代目录。

## 共享接缝与所有权

```text
在线 POI 工具 -> P4 测活/scoping + batch 规范化
                                      |
                                      v  POIObservationBatchV1
                          P3 持久 POI 库 -> MCP 本地 POI 检索

全部 LLM 调用点 -> P1 request/result manager -> P8 仅观察脱敏事件

generic domain tools -> 现有 normalize/dedup baseline -> D1/D2/D3/D4 ranker 接缝

用户确认的事实 -> P6 retrieval -> 结构化 preference patch + rendered context
```

这些箭头是版本化接口，不是跨团队进度依赖。每个 consumer 必须同时提供 fixture
producer 或 adapter，确保能独立开发和验收。

- **P1 负责：** LLM provider/model 路由、attempt budget、成本决策、结构化响应验证和
  exactly-once usage record。P1 接收 P4 的完整基础 catalog，只拥有按 LLM provider
  capability 单调缩小的 `LLMToolProjectionV1`；该 projection 才是发送给 LLM 并在
  dispatch 再检查的精确集合。
- **P4 负责：** provider health overlay 和 LLM-specific capability projection 之前的
  最大 eligible tool catalog。P1 不得恢复 P4 排除的工具。`POIObservationBatchV1`
  是无状态输出；P4 不生成跨召回 canonical ID。
- **P3 负责：** 跨召回 POI upsert、稳定本地身份、来源保留、merge audit 和 MCP 检索。
  P4 给出的链接只是 hint，不是数据库事实。
- **P8 负责：** 仅观察与呈现。埋点不能使 graph、工具或 LLM 调用执行两次，也不能
  改变推荐输出。
- **P6 负责：** 偏好事实确认、更新/删除审计和 retrieval。当前请求约束始终覆盖记忆。
- **D1–D4 负责：** 各自领域的 ranker、数据和 evaluator。共享 ranker hook 位于现有
  normalize/dedup 之后、top-k 之前；关闭 feature flag 时当前 generic 输出即 baseline，
  且保持不变。

## 先看这里：这些接缝到底在代码的哪儿

你不需要先把整个后端逆向一遍才能开工。proposal 里提到的每一条接缝，下表都给出了
对应的文件和符号名。除特别说明外，路径都相对于 `MetaRec-backend/`。先 pin 住你的
commit，然后自己逐行确认一遍——行号会漂移，符号名基本不会，而且**确认这件事本身
就是 Interim Report 的一部分**。

| 你要找的东西 | 在哪里 |
|---|---|
| 产品实际发出的全部 LLM 调用 | 一共 16 处调用表达式：`llm_service.py`（11 处，分布在 9 个函数里）、`internal/debug/router.py`（2 处）、`main.py` 的 `_debug_sdk_chat`（1 处）、`agent/agent_plan.py`（1 处）、`agent/agent_summary.py`（1 处）。自己数一遍，这是第一件该做的事。 |
| Provider 客户端 | `client.py` — `create_sync_client`、`create_async_client`、`create_agent_sync_client`、`create_sync_azure_client` |
| 参数兼容性重试与工具名净化 | `llm_compat.py` — `create_chat_completion`、`create_chat_completion_async` |
| Token/成本账本 | `llm_usage.py` — `record_response_usage`；作用域由 `service.py` 的 `_usage_scope` 打开 |
| 滚动会话摘要 | `conversation_context.py` — `compute_summary_update` 返回 `SummaryUpdate`；由 `service.py` 的 `_apply_conversation_summary` → `llm_service.summarize_conversation` 消费 |
| 确认消息 + quick actions | `llm_service.generate_confirmation_payload`，由 `service.py` 调用 |
| 工具目录 | `langgraph_metarec/tool_registry.py` — `ToolSpec`、`ToolRegistry.resolve/dispatch`、`build_default_tool_registry()`（共 18 个工具） |
| 餐厅工具规划 | `agent/agent_plan.py`（`SYSTEM_PROMPT` + `TOOLS`），由 `graphs/restaurant_graph.py` 调用；规划后的 allowlist 是 `_allowed_tools` |
| 通用候选召回 | `graphs/generic_graph.py` — `build_generic_domain_graph`、`run_generic_domain_graph`，adapter 注入点在 `GenericGraphAdapters` |
| Provider 记录 → 内部 item | `graphs/generic_graph.py` — `normalize_tool_items`、`_item` |
| 去重 / 合并 / 排序（D1–D4 的接缝） | `graphs/generic_graph.py` — `_same_recommendation`、`_merge_recommendation_items`、`_rank_items`；落地形式是 `state["items"] = _rank_items(items)[:10]` |
| 工具调用参数 | `graphs/generic_graph.py` — `_parameters_for_tool` |
| Graph 入口 | `graphs/request_orchestrator.py`、`routing_graph.py`、`task_graph.py`、`generic_graph.py`、`restaurant_graph.py`——全部通过 `await graph.ainvoke(...)` 执行 |
| Debug Arena | 后端 `internal/debug/router.py`；前端 `MetaRec-ui/src/ui/DebugArena.tsx` |
| 画像与旧版记忆 | `profile_model.py` — `normalize_profile`、`taste_persona_of`、`profile_memory_entries_from_preferences`、`merge_profile_memory_entries`、`summarize_profile_memory`、`apply_profile_memory_from_preferences`、`build_recommender_profile_block` |
| 各领域偏好表单 | `preference_specs.py` — `supported_domains()`、`build_domain_form()` |
| 领域识别关键词 | `langgraph_metarec/nodes/domain.py` — `DOMAIN_KEYWORDS`（7 个领域） |
| 对外响应模型 | `main.py` — `RecommendationItemAPI`、`RestaurantAPI`（均为 `extra="forbid"`）；内部形状是 `service.py` 的 `RecommendationItem` 和 `Restaurant` |
| 结果反馈（没有 item id） | `internal/feedback/router.py` — `FeedbackCreateAPI` |
| **Item 级交互（D1–D4 的历史接缝）** | `internal/item_interactions/router.py`；存储 `business_repositories.PostgresItemInteractionRepository`（`list_for_user` 是你的读取路径）；投影 `business_models.to_interaction_v1`；UI `MetaRec-ui/src/ui/ItemInteractionControls.tsx`；测试 `tests/test_item_interactions_*.py` |

### 五个容易踩坑的现状事实

动手设计之前先读完这五条，每一条都已经坑过人了。

1. **原生 function calling 只存在于一个地方。** 只有餐厅 planner
   （`agent/agent_plan.py`）真的往 Chat Completions API 传了 `tools=` 参数。
   通用路径**不是**这样：`propose_gather_action` 把可用工具名以 JSON 形式塞进
   prompt，再拿模型的回答去和一个 Python 列表比对。任何"到处都是 function
   calling"的假设，都需要为 prompt 内嵌的这条路径准备第二种形态。
2. **Google Maps 和 Yelp 是同一个上游账号。** 两者都走 SerpAPI、共用同一个
   `SERPAPI_KEY`（`agent/agent_mcp/agent_google_map.py`、
   `agent/agent_mcp/agent_yelp.py`）。它们是两个 **engine**，不是两个厂商，
   一次配额耗尽或宕机会同时干掉两边。小红书才是真正独立的（TikHub）。
3. **`gmap.source_matcher` 什么都不做。** 它的 adapter 直接返回
   `{"matches": [], "status": "passthrough"}`，而且 `restaurant_graph._allowed_tools`
   明确把它过滤掉了。也就是说**餐厅域目前完全没有去重**。真正的合并逻辑
   （`_same_recommendation`、`_merge_recommendation_items`）在 `generic_graph.py`，
   因此只会对酒店、景点、电影、音乐、图书、商品生效。
4. **三个餐厅工具从不上报凭据缺失。** `gmap.search`、`xhs.search`、`yelp.search`
   注册时没有带 `status=_credential_status(...)`，所以即使没有 API key 也仍然是
   `"active"`。另外 15 个工具则声明了。此外 `DEFAULT_TOOL_REGISTRY` 在 import 时
   只构建一次，凭据状态在进程启动那一刻就被冻结，且 `ToolSpec` 是 `frozen=True`。
5. **SDK 已经在你背后重试了。** `client.py` 从 `LLM_SDK_MAX_RETRIES` 读取
   `max_retries`，默认值是 **2**。所以一次逻辑调用最多可能是三次计费的 HTTP
   尝试，而 `record_response_usage` 只看得到最后一次。

## 现有领域 baseline 决策

现有 music、movie、book、product 实现保留为冻结的 **B0 候选召回/规范化 baseline**。
如果在项目开始前删除，四位学生会把大部分时间用于重建 routing、provider 和 UI plumbing，
而非研究推荐。新 ranker 只能在领域 feature flag 后合入；完成锁定对比和验收评审后，
才可以删除重复的旧 ranking 逻辑。

结果级的 thumbs feedback 不包含 item ID，因此不得冒充 user-item 协同数据。ranker 需要的
item 级信号是一条 **MetaRec 里已经落地的共享接缝**（commit `f9276a9`，`/api/item-interactions`，
表 `item_interactions`）：一套存储、一个 UI 控件、一种 `ItemInteractionV1` 投影，D1–D4 以完全相同的
方式消费。学生通过 `item_interaction_repository.list_for_user(...)` 读取它，**不要**再做一份各领域
自己的副本。这张表第一天是空的，所以在真实事件积累起来之前，核心评测依然立足于公开/冻结数据
加 query/profile content fallback——这条接缝是给在线集成和"带真实历史"的那一个诚实切片用的，
不是公开数据集的替代品。

## 哪些东西需要导师给，什么时候要

这些题目大部分是自足的，但确实有几项东西只有导师能给，没有就开不了工。**早点问**
——第一学期第 1–2 周就问，不要等到真的要用的那周——并把答复记进 Interim Report。
如果申请还没批下来，就如实写明，同时继续走 fixture 那条路：每个题目在设计上都
保证了"不会因为等一个凭据而卡死"。

| 题目 | 只有导师能提供的东西 | 最晚何时问 |
|---|---|---|
| P1 | 至少两个获批 live LLM 来源的凭据和一份书面价格表，外加消费上限。哪些 call site 允许走 cheap route 的批准，以及冻结的 non-inferiority margin。 | S1 第 2 周 |
| P3 | 缓存 provider 字段的保留/授权立场确认——它直接决定你整张 retention matrix。以及在把本地 facade 用于 itinerary 请求之前的批准（v1 的答案是：不行）。 | S1 第 3 周 |
| P4 | SerpAPI 和 TikHub 凭据，以及 live capture 的明确调用/成本预算。开锁定集之前对 pooled judging 方案的签字。 | S1 第 2 周 |
| P6 | 如果你想用合成人设以外的任何数据，需要伦理审查结论；参与者数据的留存方案；锁定测试前冻结的最小效应量。 | S1 第 3 周 |
| P8 | 存储 debug event 时可接受哪份脱敏策略的确认，以及 Debug Arena 的管理员权限。 | S1 第 4 周 |
| P9 | 每个播客 provider 在上线前对其条款的批准；只用 fixture 的 adapter 不需要任何批准。 | S1 第 4 周 |
| D1–D4 | 没有阻塞项：item 级交互接缝已经合入（`f9276a9`）。只有当你认为 `ItemInteractionV1` 需要一个无法从 `payload.item`、`result_id` 或 `task_id` 推出的字段时才来问——而且除非四个领域都需要，否则答案多半是"不加"。 | — |

有两件事导师不会替你做，请据此排期：

- **不会有人给你一份干净的 item 级交互数据集。** 接缝是有的（`/api/item-interactions`），
  但在真实用户点过 Save / Not interested / Played 之前，那张表是空的——而现有的
  `/api/feedback` 补不上这个缺口：看一眼 `FeedbackCreateAPI` 就会发现里面是 `result_id`、
  `task_id`、`branch_id`、`conversation_id`、`message_id`，**完全没有 item ID**。
  任何"MetaRec 已经有用户—物品协同数据"的说法都是错的。你的锁定评测立足于公开数据；
  真实历史是单独报告的一个切片，绝不是主要证据。
- **itinerary 路径是禁区，而且会一直是禁区。** 那是导师正在进行的研究。你可以读它、
  通过获批的接缝观察它、并证明你没有让它退化；但你不能改 solver 目标函数、
  检索循环、ETA/sanity 逻辑或 itinerary task pipeline。请从第一天就把
  "itinerary 请求"设计成 feature flag 里的一等关闭开关，而不是事后再补。

## 所有题目的 Interim Report 规则

Interim Report 是必修、计分的交付物，**系统理解本身计入 workload**。每组必须：

1. 在冻结的 MetaRec commit 上追踪相关链路，确定精确接入点与受保护边界；
2. 使用冻结、无网络 fixture 复现现有或 cold baseline；
3. 冻结版本化输入输出 schema、实验切分/指标、失败用例、数据/伦理决策和第二学期风险计划；
4. 用学生独立完成的图或例子解释设计选择。

初步实现（如一个 adapter、migration、baseline、event collector 或 UI mock）值得鼓励，
但在 Interim 阶段为**可选**，不能替代系统分析。中期没有生产功能不等于报告不完整。

## 全部项目的统一规则

### 受保护范围

Itinerary planner 是导师的在研链路。学生 PR 不得修改 itinerary solver objective、
retrieval loop、ETA/sanity 逻辑或 itinerary task pipeline。Proposal 可以观察共享的
execution-context 接缝或验证 itinerary 无回归，但不得通过修改受保护 pipeline 来实现该接缝。

### 必须提交的工程证据

每个项目都要提交：

1. 版本化 schema 与确定性、无网络 contract test；
2. 一条命令运行的 offline evaluator，包含逐 case 输出、聚合指标、版本、延迟/成本及环境说明；
3. 共享运行时变更的 feature flag 与 rollback 路径；
4. 涉及真实服务时，一个 opt-in、有调用上限的 live smoke test；
5. Data sheet：来源/licence、consent 或 ethics determination、最小化、权限、retention、
   deletion 和 locked-test 保管。

Provider 波动不能成为 CI 依赖。没有 judged relevant set 的 live retrieval 只能报告 completion、
schema-valid 和 non-empty rate，不能把这些指标称为“召回率”。LLM judging 只能作为辅助分析，
不能是唯一主要 ground truth。

### 合并与评测纪律

- 共享变更使用指定接缝、additive/versioned migration 和记录在案的 feature-flag matrix。
  正式实验先逐项启用 intervention，再做组合 ablation。
- 数字提升阈值在第一学期 pilot 后、打开锁定测试前冻结。证据充分的 null result 可以接受；
  不安全契约、leakage 或无法复现实验不可接受。
- Coding Agent 可以辅助实现。答辩考查学生对契约、model/baseline、数据、实验设计、风险和
  失败分析的理解，而非代码行数。

**工作量假设：** 两个 13 周学期，每位学生每周约 10 小时专注工作。每份 proposal
均给出与人数匹配的工作量计划。

# MetaRec · 毕业设计题目（AY 2026/27）

**简体中文** | [English](README.md)

本合集包含 10 个围绕 MetaRec 的工程研究型 FYP。每个题目都在现有系统中有清晰的接入点，
每个非 POI 推荐领域都是可独立考核的一人项目。

这些题目不只是给 MetaRec 增加功能，也希望吸引学生学习可靠 AI 系统、数据工程、
可观测性、记忆、信息检索或推荐系统评测，并最终获得可演示的完整组件，而非孤立 notebook。

## 题目总览

| ID | 题目 | 人数 | 主要能力提升 |
|---|---|:---:|---|
| [WP0](WP0-podcast-recommendation/README-zh.md) | 将播客推荐作为新领域 | 1 | 端到端领域扩展、provider 融合、身份与排序 |
| [WP1](%5Btaken%5D%20WP1-music-recommendation/README-zh.md) | 会话感知的音乐推荐 | 1 | 顺序推荐及短期/长期兴趣融合 |
| [WP2](%5Btaken%5D%20WP2-movie-recommendation/README-zh.md) | 面向冷启动的混合电影/电视剧推荐 | 1 | 协同/内容混合排序和冷启动评测 |
| [WP3](%5Btaken%5D%20WP3-book-recommendation/README-zh.md) | 冷启动与多样性图书推荐 | 1 | 身份、混合排序及准确率—多样性权衡 |
| [WP4](%5Btaken%5D%20WP4-product-recommendation/README-zh.md) | 约束感知的商品推荐 | 1 | 复杂查询排序、硬约束和可解释性 |
| [WP5](%5Btaken%5D%20WP5-llm-service-management/README-zh.md) | 多来源 LLM 服务管理层 | 2 | provider 适配、预算、结构化输出验证、有界重试和 usage 记账 |
| [WP6](%5Btaken%5D%20WP6-local-poi-mcp/README-zh.md) | 本地 POI 记忆与 MCP 检索服务 | 2 | 数据库设计、跨运行身份、事务写入、MCP 和本地检索 |
| [WP7](WP7-entity-resolution/README-zh.md) | 感知可用性的 POI 召回与实体解析 | 2 | provider 健康检查、LLM 调用前工具 scoping、单次规范化和真实 API 评测 |
| [WP8](%5Btaken%5D%20WP8-langgraph-debug-arena/README-zh.md) | Debug Arena 中的 LangGraph 推荐链路可视化 | 2 | 事件埋点、嵌套 graph trace、脱敏和交互调试 |
| [WP9](WP9-preference-memory/README-zh.md) | 经确认、具时间语义的偏好记忆 | 3 | 事实生命周期、冲突/遗忘、query-aware retrieval 和推荐评测 |

**计划总容量：16 人。** 每个目录均包含一份独立英文 proposal 和一份独立简体中文版。目录名以 `[taken]`
开头的题目已经有学生选定。各份 proposal 共用的术语见文末[术语表](#术语表)。

## 共享接缝与所有权

```text
在线 POI 工具 -> WP7 健康检查/scoping + batch 规范化
                                      |
                                      v  POIObservationBatchV1
                          WP6 持久 POI 库 -> MCP 本地 POI 检索

全部 LLM 调用点 -> WP5 request/result manager -> WP8 仅观察脱敏事件

generic domain tools -> 现有 normalize/dedup baseline -> WP1/WP2/WP3/WP4 ranker 接缝

用户确认的事实 -> WP9 retrieval -> 结构化 preference patch + rendered context
```

这些箭头是版本化接口，不是跨团队进度依赖。每个 consumer 必须同时提供 fixture
producer 或 adapter，确保能独立开发和验收。

- **WP5 负责：** LLM provider/model 路由、attempt budget、成本决策、结构化响应验证和
  exactly-once usage record。WP5 接收 WP7 的完整基础 catalog，只拥有按 LLM provider
  capability 单调缩小的 `LLMToolProjectionV1`；该 projection 才是发送给 LLM 并在
  dispatch 再检查的精确集合。
- **WP7 负责：** provider health overlay 和 LLM-specific capability projection 之前的
  最大 eligible tool catalog。WP5 不得恢复 WP7 排除的工具。`POIObservationBatchV1`
  是无状态输出；WP7 不生成跨运行 canonical ID。
- **WP6 负责：** 跨运行 POI upsert、稳定本地身份、来源保留、merge audit 和 MCP 检索。
  WP7 给出的链接只是 hint，不是数据库事实。
- **WP8 负责：** 仅观察与呈现。埋点不能使 graph、工具或 LLM 调用执行两次，也不能
  改变推荐输出。
- **WP9 负责：** 偏好事实确认、更新/删除审计和 retrieval。当前请求约束始终覆盖记忆。
- **WP1–WP4 负责：** 各自领域的 ranker、数据和 evaluator。共享 ranker hook 位于现有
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
| 去重 / 合并 / 排序（WP1–WP4 的接缝） | `graphs/generic_graph.py` — `_same_recommendation`、`_merge_recommendation_items`、`_rank_items`；落地形式是 `state["items"] = _rank_items(items)[:10]` |
| 工具调用参数 | `graphs/generic_graph.py` — `_parameters_for_tool` |
| Graph 入口 | `graphs/request_orchestrator.py`、`routing_graph.py`、`task_graph.py`、`generic_graph.py`、`restaurant_graph.py`——全部通过 `await graph.ainvoke(...)` 执行 |
| Debug Arena | 后端 `internal/debug/router.py`；前端 `MetaRec-ui/src/ui/DebugArena.tsx` |
| 画像与旧版记忆 | `profile_model.py` — `normalize_profile`、`taste_persona_of`、`profile_memory_entries_from_preferences`、`merge_profile_memory_entries`、`summarize_profile_memory`、`apply_profile_memory_from_preferences`、`build_recommender_profile_block` |
| 各领域偏好表单 | `preference_specs.py` — `supported_domains()`、`build_domain_form()` |
| 领域识别关键词 | `langgraph_metarec/nodes/domain.py` — `DOMAIN_KEYWORDS`（7 个领域） |
| 对外响应模型 | `main.py` — `RecommendationItemAPI`、`RestaurantAPI`（均为 `extra="forbid"`）；内部形状是 `service.py` 的 `RecommendationItem` 和 `Restaurant` |
| 结果反馈（没有 item id） | `internal/feedback/router.py` — `FeedbackCreateAPI` |
| **Item 级交互（WP1–WP4 的历史接缝）** | `internal/item_interactions/router.py`；存储 `business_repositories.PostgresItemInteractionRepository`（`list_for_user` 是你的读取路径）；投影 `business_models.to_interaction_v1`；UI `MetaRec-ui/src/ui/ItemInteractionControls.tsx`；测试 `tests/test_item_interactions_*.py` |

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

## 标准作业流程（SOP）：你的前两周

各 proposal 里的 workload 表回答的是"哪个阶段交付什么"，这一节回答"第一步到底
先做什么、按什么顺序"。所有队伍走同样的步骤，只有第 6 步因项目而异。
节奏参考：第 1 周完成第 1–4 步，第 2 周结束前完成第 5–7 步。

### 第 1 步 — Pin 住你的 commit（第 1 天）

Clone `Meta-Recommendation`，取导师指定的 commit，把哈希写进你的项目日志。
Interim Report 里每一句"代码是这样做的"都引用这个 commit。rebase 要主动、
按自己的计划做——绝不悄悄进行。

### 第 2 步 — 把工具链跑起来（第 1–2 天）

```bash
cd MetaRec-backend
py -3.10 -m venv .venv                     # 3.10 对齐 python:3.10-slim 部署镜像
.venv/Scripts/python -m pip install -r requirements.txt -r requirements-dev.txt
cd ../MetaRec-ui && npm install
```

规则：凡是要和 CI 对比的结果，一律用 Python 3.10 跑。Windows 上不同 Python 版本的
计时精度不同，依赖计时的 bug 可能只在其中一个版本上复现。

### 第 3 步 — 改任何东西之前，先证明测试是绿的（第 2 天）

```bash
cd MetaRec-backend && .venv/Scripts/python -m pytest -q -m backend_unit   # 不需要数据库和网络
cd ../MetaRec-ui && npm test
```

在你 pin 的 commit 上两套测试全绿，就是你的 baseline 证据。如果不绿，停下来
上报——不要在坏的地基上盖楼。`runtime_contract` 套件需要 `DATABASE_URL`
（Postgres）；除非你的项目涉及持久化（WP6、WP9、WP1–WP4 的交互记录），交给 CI 跑即可。

### 第 4 步 — 把产品完整跑一遍（第 2–3 天）

`docker compose up --build`，打开 `http://localhost:5173`，在你项目涉及的领域
发一次请求。没见过完整流程的人设计不出接缝。还没有 provider key？请求会降级
——观察它*如何*降级本身就很有价值。现在就去申请凭据（见下文导师依赖表），
不要等到要用的那周。

### 第 5 步 — 追踪你的链路并写下来（第 1–2 周）

拿上面代码地图里你项目那一行，按执行顺序把每个文件读一遍，用 `file:line`
做笔记。这份文档就是你 Interim Report 的 system-map 章节，不是一次性工作。
完成标准：队友（或导师）不打开代码、只看你的笔记，就能预测每一跳代码在做什么。

### 第 6 步 — 用一条命令复现你的 baseline（第 2 周）

每份 proposal 都点名了自己的 baseline（B0、cold arm、现有 Debug Arena、现有
client 行为）。把"复现它"压缩成一个可以反复执行的脚本：固定输入进、捕获输出
存到 `eval/fixtures/` 或你项目的等价位置。各项目的第一个动作：

| 项目 | 你的第一条 baseline 命令做什么 |
|---|---|
| WP5 | 对一条脚本化请求，数物理 HTTP 尝试数 vs `record_response_usage` 调用数（`LLM_SDK_MAX_RETRIES` 差值） |
| WP6 | 摄入你们自建 fixture producer 产出的 batch，diff 两次相同运行（幂等性） |
| WP7 | 对 fixtures 跑一次 `capture` 式采集；记录哪些工具被 advertise、哪些被 dispatch |
| WP9 | 同一条冻结请求分别过 B0（无记忆）和 B1（旧版 profile），diff 两份 prompt |
| WP8 | 轮询一个 Debug Arena run 并存下原始记录；那份 JSON 就是你不许退化的东西 |
| WP0 | 在 fixtures 上端到端跑一个现有领域；你的播客链路必须产出同样形状的记录 |
| WP1–WP4 | 冻结一条 query 的候选列表，在离线环境复现 `_rank_items` 的精确顺序 |

### 第 7 步 — 第一个集成 PR，刻意做小（第 2 周末）

在你的 feature flag 后面做一个增量改动——一个 schema 文件、一个 fixture
producer、一个 no-op adapter——带一条契约测试。目的是在改动还小到随手可回滚
的时候，证明你的写权限、flag 接线和 review 流程全部通畅。

### 工作约定（所有队伍、整个学年）

- **分支：** `fyp/<项目号>/<主题>`，例如 `fyp/wp6/ingest-idempotency`。
  绝不直接 commit 到你的来源分支。
- **Feature flag：** 按 proposal 规定的 `METAREC_*` 命名；缺省即 legacy/关闭；
  非法值在启动时失败，绝不静默放行。
- **API 改动：** 任何路由/schema 变化，提 PR 前先重新生成契约：
  `python scripts/export_openapi.py`，然后在 `MetaRec-ui` 里
  `npm run contract:gen && npm run contract:check`。
- **迁移：** 只做增量，一个 PR 一个 revision，`upgrade` 和 `downgrade` 都要
  实现，并在临时库上用 `alembic upgrade head` 验证。
- **Fixtures：** 确定性、无网络，和消费它的测试放在一起提交。打真实 provider
  的测试不予合入。
- **PR：** 一个 PR 一条接缝；描述里写明服务于 proposal 的哪个交付物、由哪些
  测试证明。后端每条测试必须带 `backend_unit` 或 `runtime_contract` 标记，
  否则 collection 直接失败。
- **节奏：** 每次双周 standup 带三样东西：合入了什么、卡在哪（附确切报错）、
  下一个双周唯一最重要的目标。唯一不可接受的状态是"上次就卡着、但没有写下
  任何报错"。

### 你的工作如何被评（回顾）

评估阶梯处处相同：(1) Interim Report——系统理解、复现的 baseline、冻结的契约
与评测计划；(2) 你 proposal 里的 Accept 表——每一行都可核查、也都会被核查；
(3) viva——答辩的是你的决策，不是代码行数。阈值在第一学期 pilot、锁定测试
开启前冻结；有据可依的 null 结果可以通过，泄漏或事后改阈值不行。

## 现有领域 baseline 决策

现有 music、movie、book、product 实现保留为冻结的 **B0 候选召回/规范化 baseline**。
如果在项目开始前删除，四位学生会把大部分时间用于重建 routing、provider 和 UI plumbing，
而非研究推荐。新 ranker 只能在领域 feature flag 后合入；完成锁定对比和验收评审后，
才可以删除重复的旧 ranking 逻辑。

结果级的 thumbs feedback 不包含 item ID，因此不得冒充 user-item 协同数据。ranker 需要的
item 级信号是一条 **MetaRec 里已经落地的共享接缝**（`/api/item-interactions`，
表 `item_interactions`）：一套存储、一个 UI 控件、一种 `ItemInteractionV1` 投影，WP1–WP4 以完全相同的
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
| WP5 | 至少两个获批 live LLM 来源的凭据和一份书面价格表，外加消费上限。哪些 call site 允许走 cheap route 的批准，以及冻结的 non-inferiority margin。 | S1 第 2 周 |
| WP6 | 缓存 provider 字段的保留/授权立场确认——它直接决定你整张 retention matrix。以及在把本地 facade 用于 itinerary 请求之前的批准（v1 的答案是：不行）。 | S1 第 3 周 |
| WP7 | SerpAPI 和 TikHub 凭据，以及 live capture 的明确调用/成本预算。开锁定集之前对 pooled judging 方案的签字。 | S1 第 2 周 |
| WP9 | 如果你想用合成人设以外的任何数据，需要伦理审查结论；参与者数据的留存方案；锁定测试前冻结的最小效应量。 | S1 第 3 周 |
| WP8 | 存储 debug event 时可接受哪份脱敏策略的确认，以及 Debug Arena 的管理员权限。 | S1 第 4 周 |
| WP0 | 每个播客 provider 在上线前对其条款的批准；只用 fixture 的 adapter 不需要任何批准。 | S1 第 4 周 |
| WP1–WP4 | 没有阻塞项：item 级交互接缝已经在你 pin 的 commit 里。只有当你认为 `ItemInteractionV1` 需要一个无法从 `payload.item`、`result_id` 或 `task_id` 推出的字段时才来问——而且除非四个领域都需要，否则答案多半是"不加"。 | — |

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

## 术语表

各份 proposal 都直接使用下列术语，不再重复解释。如果你遇到的术语既不在这里，
也没有在自己的 proposal 里定义，请在下一次 standup 提出，我们会补进来。

### 项目流程与实验设计

| 术语 | 在本合集中的含义 |
|---|---|
| 接缝（seam） | MetaRec 中已有的接入点（一次函数调用、一个 adapter 字段、一张表），你的组件从这里接入，而不必重写周围代码。 |
| Feature flag | 一个 `METAREC_*` 环境变量，用来开启你的代码。关闭或缺省时行为与原来逐字节一致。 |
| Fixture / replay | 只采集一次、冻结成文件、反复复用的输入，保证测试不联网。replay 指在这些冻结输入上重新运行系统。 |
| Pin commit | 记下你研究的那个 MetaRec commit hash，让每一句"代码做了 X"之后都能核对。 |
| 实验臂（arm） | 对比实验中的一种系统配置，即一个对比组。 |
| B0、B1、M2 | 实验臂编号。**B** 表示 baseline，**M** 表示你提出的方法。编号在整张表里连续计数，所以没有 M1，因为 1 号已经是 B1。B0 永远是未改动的现有系统。 |
| 开发集 / 锁定测试集（locked test） | 所有调参都在开发集上做。锁定测试集提前冻结、保持不打开，只在最后评测一次。 |
| 泄漏（leakage） | 锁定测试集的信息（或按时间切分时"未来"的信息）以任何方式进入训练或调参。一旦发生，结果无效。 |
| 试点后冻结的阈值 / 最小效应 | S1 先做小规模试点并提出数值目标，导师在打开锁定测试集之前书面确定，看到结果后不能再改门槛。 |
| 方向性目标（directional target） | 你争取达到的提升幅度，没达到本身不算不通过。 |
| 非劣效边界（non-inferiority margin） | 事先确定的、相对 baseline 允许的最大下降幅度，在此范围内仍算"不比原来差"。用于目标是更便宜、更快或更安全而不是更好的场景。 |
| 零效应结果（null result） | 你的方法没有按冻结的幅度超过 baseline。只要实验严谨、如实报告，就可以通过。 |
| 消融实验（ablation） | 每次去掉或关闭一个组件，衡量它的贡献。 |
| Bootstrap 置信区间 | 对评测单位有放回地重复抽样，观察指标的分布范围。"按用户 bootstrap"（或按 persona、query）表示整名用户一起抽样，因为同一用户的多行数据不相互独立。 |
| CI | 有两种含义。紧跟在指标或统计量旁边时指置信区间；在测试和 PR 的语境中指持续集成，即每个 PR 自动运行的测试。 |
| 拓展项（stretch） | 核心范围之外的可选工作，不做也能通过。 |
| 数据说明书（data sheet） | 说明数据来源、许可、知情同意、留存和删除的简短文档（参考 Gebru 等人的 *Datasheets for Datasets*）。 |
| Interim Report、viva | S1 末的中期报告（计分），以及最终答辩。 |

### 排序与检索指标

| 术语 | 含义 |
|---|---|
| Recall@K、Precision@K | 相关条目中出现在前 K 名的比例；前 K 名中相关条目的比例。 |
| NDCG@K | 归一化折损累计增益。相关条目排得越靠前得分越高，支持分级标签（0/1/2），1.0 表示完美排序。 |
| MRR@K | 平均倒数排名：第一个相关条目排名的倒数的平均值。 |
| Pooled judging / judged pool | 无法给整个 catalogue 打标，所以把所有对比系统的前若干名合并成一个池，只标注池内条目。此时的 recall 是相对这个池计算的，不是相对真实世界。 |
| 盲评 0/1/2 标签 | 标注者在不知道条目来自哪个系统的情况下给池内条目打分：0 不相关，1 部分相关，2 相关。 |
| Qrels | "查询相关性判断"，即存放上述标签的文件。 |
| Unjudged rate | 系统前 K 名中在池里没有标签的比例。 |
| 分层（stratified） | 查询集按固定比例覆盖每个重要切片（主题、语言、热门/冷门等）。 |
| Head / tail | 热门条目与长尾中很少被消费的条目。 |
| 覆盖率、新颖度、列表内多样性 | 被推荐过的条目占整个 catalogue 的比例；推荐条目有多冷门、出人意料；同一列表内各条目彼此差异有多大。 |
| Macro-F1 | 先按类别分别算 F1 再取平均，稀有类别与常见类别权重相同。 |
| p50 / p95 延迟 | 响应时间的中位数和第 95 百分位数。 |

### 推荐方法

| 术语 | 含义 |
|---|---|
| 候选召回与排序 | 先低成本地取一批较宽的候选，再仔细排序。WP1–WP4 的 ranker 接缝就是第二阶段。 |
| 冷启动（cold start） | 几乎没有交互历史的用户或条目。 |
| 隐式反馈（implicit feedback） | 收藏、播放等行为信号，区别于显式评分。 |
| BM25 | 搜索引擎常用的经典关键词匹配相关性分数。 |
| MostPopular | 给所有人推荐交互最多的条目，是出人意料地强的 baseline。 |
| ItemKNN | 推荐与用户交互过的条目相似的条目，相似度来自共同交互。 |
| EASE | Steck 提出的 "Embarrassingly Shallow Autoencoder"：有闭式解的线性 item-item 模型，是稀疏数据上很强的 baseline。 |
| BPR | Bayesian Personalized Ranking：让已交互条目排在未交互条目之前，从隐式反馈中学习。 |
| SASRec、LightGCN | 基于自注意力的下一条目预测模型，以及基于图的协同过滤模型，相关阅读清单中有原文。 |
| MMR、xQuAD | 在相关性和多样性之间权衡的重排方法，会惩罚与已选条目过于相似的条目。 |
| 校准后的流行度（calibrated popularity） | 经过缩放（例如取 log 后在开发集上做 min-max）的流行度分数，使它能与其他分数分量相加。 |
| Fold-in | 在不重新训练的前提下，用新用户的交互在已训练模型上计算其向量。 |
| Leave-last-out | 把每个用户最后一次（或最后两次）交互留作测试目标。 |

### 实体解析

| 术语 | 含义 |
|---|---|
| 实体解析（entity resolution） | 判断不同来源的记录是否描述同一个真实对象。 |
| Blocking、blocker recall | 先用低成本规则挑出值得比较的记录对；真实匹配中通过这一步的比例。 |
| Pairwise precision / recall / F1 | 在"预测为匹配的记录对"上计算的指标。 |
| B³（B-cubed） | 逐条记录计算的簇级 precision/recall，能暴露 pairwise 指标看不出的误合并。 |
| 误合并 / 漏合并 | 把两个不同的真实实体并成一个；没有把同一实体的两条记录并起来。 |
| 按实体互不重叠切分 | 任何真实实体的记录都不会同时出现在开发集和测试集中。 |
| Canonical record、provenance | 同一实体合并后的记录；记录每个字段来自哪个来源的溯源信息。 |

### 可靠性与系统

| 术语 | 含义 |
|---|---|
| POI | Point of interest，兴趣点，例如餐厅、酒店、景点。 |
| MCP | Model Context Protocol，一种向 LLM 客户端暴露工具和数据的开放协议。 |
| Provider | 提供数据的外部 API（SerpAPI、TikHub、TMDB 等）或 LLM 厂商。 |
| Advertise、dispatch | 把工具作为可用工具展示给 LLM；真正执行一次工具调用。 |
| Allowlist | 明确列出允许的内容，不在列表上的一律拒绝。 |
| Fail closed | 出错或不确定时退回安全默认（拒绝，或使用 baseline），而不是继续执行。 |
| 健康探测（active / passive probe） | 主动发起的低成本就绪检查，以及从真实调用中得到的被动证据。 |
| TTL | Time to live，缓存值可信的时长。 |
| 熔断器（circuit breaker）、half-open | 停止调用故障服务的模式。暂停一段时间后放少量试探调用通过（half-open），成功后才恢复流量。 |
| 迟滞（hysteresis）、抖动切换（flapping） | 要求连续多次结果一致才切换状态，避免状态因噪声来回翻转。 |
| Jitter、惊群（thundering herd） | 把刷新时间随机错开，避免大量客户端同一时刻打到同一个服务。 |
| 爆炸半径（blast radius）、kill switch | 一处失败会波及多大范围；能立即关闭某功能的开关。 |
| 幂等键（idempotency key） | 客户端生成的 ID，同一请求重复发送时返回第一次的结果，而不会执行两次。 |
| 乐观锁（optimistic locking） | 每次更新带上读取时的版本号，若期间已被他人修改则拒绝更新。 |
| Tombstone（删除标记） | 删除后保留的最小标记，防止重放旧事件时让已删除的数据复活。 |
| 部分唯一索引（partial unique index） | 只对满足条件的行（例如 active 行）生效的唯一性约束。 |
| 单调时钟（monotonic clock） | 不会倒退的时钟（`time.perf_counter`、`time.monotonic`），用于计时长，不用于表示真实时间。 |
| ULID | 可排序的唯一 ID，proposal 示例中以 `01J` 开头的值就是 ULID。 |
| WAL | SQLite 的预写日志模式，允许一个写者提交时多个读者并发读取。 |
| Facade | 用另一个系统的接口包装一个系统的薄适配层，例如看起来和普通 MetaRec 工具一样的 `local.*` 工具。 |
| Fake clock、spy | 测试替身：由测试控制的时钟，以及记录调用、供测试断言的包装器。 |
| PII | 个人身份信息。 |
| RFC 3339、BCP-47 | 标准时间戳格式（`2026-08-20T10:00:00Z`）与标准语言标签格式（`en`、`zh-Hans`）。 |

### MetaRec 内部名称

| 术语 | 含义 |
|---|---|
| Generic graph | `generic_graph.py`，酒店、景点、电影、音乐、图书、商品共用的 LangGraph 流程。餐厅有自己独立的 graph。 |
| Seed pass | generic graph 的第一轮采集，调用该领域所有可用工具。 |
| Gather reasoner | 可选的 LLM 步骤，只在 seed pass 候选太少时运行，并建议再调用一个工具。 |
| Domain lock | orchestrator 中把一次对话锁定在某个领域的字段。 |
| Fused preferences | 把已存画像中该领域的部分合并进本次请求后的偏好，本次请求始终优先。 |
| Health overlay | WP7 按请求生成的 provider 健康视图，叠加在固定的工具注册表之上，不修改注册表本身。 |
| Debug Arena | MetaRec 内部用来创建和查看 debug run 的管理页面。 |
| `RecommendationItemInternal` | proposal 对 `service.py` 中 `RecommendationItem` 的称呼。公开的 `RecommendationItemAPI` 字段相同，只是没有 `raw`。 |
| Itinerary 路径 | 多站行程规划器，是导师的研究代码，所有项目都不得修改。 |

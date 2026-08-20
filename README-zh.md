# MetaRec · 本科毕业设计题目（AY 2026/27）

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

## 现有领域 baseline 决策

现有 music、movie、book、product 实现保留为冻结的 **B0 候选召回/规范化 baseline**。
如果在项目开始前删除，四位学生会把大部分时间用于重建 routing、provider 和 UI plumbing，
而非研究推荐。新 ranker 只能在领域 feature flag 后合入；完成锁定对比和验收评审后，
才可以删除重复的旧 ranking 逻辑。

当前 thumbs feedback 是整组 result-level feedback，并不包含 item ID，因此不得冒充
user-item 协同数据。每个领域 proposal 都定义 `ItemInteractionV1`；该接缝提供合法事件前，
核心评测只能使用公开/冻结数据及 query/profile content fallback。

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

# WP5 · 多来源 LLM 服务管理层

**简体中文** | [English](README.md)

> 遇到不熟悉的术语，请查阅[统一术语表](../README-zh.md#术语表)。

| | |
|---|---|
| **团队人数** | 2 人 |
| **难度** | 中等 → 较难（●●●●○） |
| **核心前置条件** | 导师批准的至少两个真实 LLM 来源的凭证与价格表；冻结的离线 fixtures |
| **核心指标** | 契约有效结果率、有界故障恢复、按物理尝试 exactly-once 计费，以及质量匹配条件下的成本 |

## 背景

现代 AI 产品很难安全地只依赖一个模型端点。不同服务商在鉴权、模型名称、
参数支持、结构化输出能力、工具调用格式、限流、错误响应、用量返回与定价上
均可能不同。即使多个服务都宣称兼容 OpenAI API，一些细小差异也足以让本来
有效的请求在生产环境中失败。因此，可靠的 LLM 层不能只隐藏一次 SDK 调用；
它还必须显式管理能力、预算、验证、重试、降级和计费决策。

本项目让学生把该层构建为一项生产级 AI 基础设施。学生将学习多厂商 API
适配、类型化接口与 JSON Schema 设计、可靠性工程、语义契约测试、成本—质量
实验、可观测性与安全发布。这些能力可以直接迁移到 Agent 平台、AI Gateway
以及任何需要负责任地使用随机性付费 API 的系统。

MetaRec 已经有可用的 client、兼容辅助函数和 token/cost ledger。它们是
baseline 和接入点，不是要被丢弃的代码。学生的贡献是在其上建立一致的管理
策略，并提供可让现有调用点逐步迁移的类型化契约。

## 问题定义

构建一个向后兼容的 **LLM 服务管理层**，使其能够：

1. 通过 capability registry 适配至少两个经导师批准的真实 LLM 来源和一个
   确定性 fake 来源；
2. 在同步与异步路径上接收同一种版本化逻辑请求，并返回同一种版本化逻辑
   结果；
3. 强制执行端到端 deadline、物理尝试次数、token 与金额预算；
4. 区分传输重试、服务商兼容性重试、输出验证重试，以及模型/服务商 fallback；
5. 在发布答案前，使用 JSON Schema 和注册的调用点专用语义验证器检查结构化
   返回；
6. 对每次物理 provider 尝试 exactly once 记账，包括失败、兼容性、修复、
   cheap 和 escalation legs；以及
7. 只在少量低风险调用点降低成本；未知或高风险调用点 fail closed 到其当前
   baseline 路径。

本项目的质量检查只依靠冻结 fixtures、确定性验证器、replay 与 regression
report，不建设通用的 LLM-as-a-judge 平台（即用一个 LLM 给另一个 LLM 的输出打分的系统）。

## 学生应能展示的能力

答辩时，两名学生都应能够解释并展示：

- 为什么 API 兼容性必须是显式 capability，而不能依据服务商名称猜测；
- 逻辑请求、policy leg 与物理 provider 尝试之间的区别；
- 为什么重试一次付费且具随机性的调用会改变时延、成本和可能的输出；
- JSON 语法、JSON Schema 有效性和业务语义为什么是三道不同的验收关；
- 成本比较如何计算所有付费 leg 并维持质量约束；
- fail-closed policy、feature flag 和 kill switch 如何限制影响范围；以及
- 离线 replay 如何实现可复现，同时不把缓存输出误称为当前实时服务可用性。

## Core 范围与所有权

Core 实现覆盖共享的同步/异步 completion 路径，并盘点所有生产调用点。结构
验证和计费可以服务所有已盘点调用点，但成本路由最初只允许以下两个低风险
tag：

- `conversation.summary`（对应现有 `llm_service.summarize_conversation`），且
  可信结构化元数据必须说明 `contains_itinerary_state=false`；
- `confirmation.payload`（对应现有 `llm_service.generate_confirmation_payload`），
  且必须同时满足 `contains_itinerary_state=false` 与
  `request_mode=single_domain`。

`request_mode` 直接复用 `routing_graph.py` 里已经存在的路由词表：
`single_domain`、`multi_domain`、`itinerary`、`domain_error`。**不要另起新名字。**
v1 中只有 `single_domain` 可走 cheap route；其余取值以及缺失值一律走 baseline。

这两个 call site 现在都没有上述字段，所以你必须自己实现 authoritative producer，
而不是去 inspect prompt。先看这两个签名就明白为什么：
`summarize_conversation(client, prior_summary, new_turns, model)` 收到的是两个
纯字符串，`generate_confirmation_payload(...)` 收到 `domain` 但没有路由 mode。
你需要的类型化证据在上一层：

- `summary_safety_context.v1` —— `conversation_context.compute_summary_update`
  折叠进 `new_turns_text` 的那些持久化消息本身仍带着 `metadata`，而一次
  itinerary 轮次在那里是有标记的：`metadata["domain"] == "itinerary"`、
  `metadata["graph"] == "itinerary_graph"` 以及一个 `metadata["itinerary"]` block
  （写入点在 `service.py`）。请在文本被拍平**之前**从这些类型化标记推导该 flag——
  最干净的做法是让它跟现有的 `SummaryUpdate` dataclass 一起返回。任何你无法
  分类的相关消息都输出 `unknown` 并走 baseline。
- `confirmation_context.v1` —— 读取 request orchestration path 已持有的
  `active_route["mode"]`。

每个 producer 输出 `producer_id`、`context_version` 和 `produced_at_utc`；manager
只接受已注册且新鲜的版本。两者都必须包含 eligible single-domain 与
ineligible/unknown fixtures。这样 `conversation.summary` 就有了真实的 enrollment
path，无需 LLM layer 从 conversation text 推断安全性。

若安全上下文缺失、过期或互相矛盾，则 fail closed 到当前 baseline model。
Itinerary 抽取/修复、tool planning、gather action、通用意图/偏好分析以及最终
推荐生成均属于经过测试的 **never-cheap-route** 清单。第三个成本路由调用点
属于 stretch，必须有独立 fixtures、标签和导师批准。

WP7 拥有 provider health 与 tool scoping。进入 `LLMRequestV1` 的工具必须是
完整的 WP7 `ScopedToolCatalogV1`，不得另造相似 schema。WP5 可以派生
`LLMToolProjectionV1`，翻译工具名或删除所选 LLM 来源不支持的工具，但每个投影
后的 source tool 都必须存在于原 catalog。完全相同的 projection 同时用于 outbound
LLM definition、tool choice 校验与响应后的 dispatch guard；dispatch 还要检查父级
WP7 catalog。因此 WP5 只能缩小 eligible set，绝不能恢复 WP7 已排除的工具。WP8 只观察
其 trace adapter 定义的有界 metadata，不选择 provider、不重试，也不计费。

### 工具有两种形态，不是一种——设计 projection 之前先确认这点

MetaRec 并不是到处都在用 OpenAI function calling，这一点很多人会踩坑。
今天恰好有两种形态，`LLMToolProjectionV1` 必须能渲染到这两边：

| 形态 | 位置 | 工具列表如何到达模型 | 回答如何校验 |
|---|---|---|---|
| **原生 `tools=`** | `agent/agent_plan.py`（`TOOLS`），由 `graphs/restaurant_graph.py` 同步调用 | Chat Completions 调用上真实的 `tools=[...]` 参数 | `llm_compat._restore_tool_names` 把带点的名字还原，再由 `restaurant_graph._allowed_tools` 二次过滤 |
| **Prompt 内嵌** | `llm_service.propose_gather_action`，由 `service.py` 为每个 generic 领域调用 | 工具名及其可调参数被 `json.dumps` 进 user message | `if action.get("tool") not in tools: return None`——一次普通的 Python 成员检查 |

请在设计阶段就考虑以下后果，不要留到后期才发现：

- `llm_compat._sanitize_tool_names` 里的点号净化只在 `request["tools"]` 是 list
  时才触发，所以在 generic 路径上它**根本不会执行**。一个只处理 SDK 形态的
  projection，对七个领域中的六个来说等于什么都没做。
- `llm_service.py` 里的 `_GATHER_TUNABLE_PARAMS` 是对工具表面的**第二份**硬编码
  描述，和 `tool_registry.ToolSpec.input_schema`、以及 `agent_plan.SYSTEM_PROMPT`
  的 `[可用工具]` 段落并列。同一批事实存了三份，正是 WP7 的单一 catalog 想消除的
  drift；请在 Interim Report 里说明你的 projection 成为其中哪一份的来源。
- 因此在 generic 路径上，"工具可见性"指的是**哪些名字出现在 prompt JSON 和那个
  成员列表里**，而不是哪些出现在 SDK 参数里。你的 invariant 测试也必须断言渲染
  后的 prompt，而不只是 SDK kwargs。

## Provider capability registry

Registry 是配置，不是 secret storage。每个 `ProviderCapabilityV1` 条目均须在
启动时验证以下字段：

| 字段 | 类型与规则 |
|---|---|
| `schema_version` | 固定为 `llm-provider-capability.v1` |
| `provider_id` | 稳定且不含秘密的标识；共享同一 endpoint/account 的模型只表示一次 |
| `adapter_kind` | `openai_compatible`、`azure_openai` 或其他经导师批准的 adapter |
| `enabled` | 部署开关；为 false 时绝不被选择 |
| `credential_status` | `ready`、`missing`、`invalid` 或 `unchecked`；不保存凭证值 |
| `models` | 非空 model ID 列表，同时声明 context window 与 output-token 上限 |
| `features` | sync、async、streaming、JSON object、JSON Schema、tools、forced tool choice、seed 和 provider usage fields 的布尔能力 |
| `parameter_rules` | 支持、需改名或禁止的 generation fields，以及工具名格式 |
| `transport_defaults` | connect/read deadline、速率/并发上限；managed path 的 SDK 内部重试设为 0 |
| `price_table_version` | 冻结的价格表 ID 及各模型输入/输出价格；不得静默使用“今天价格” |
| `data_policy_ref` | 已审核的数据保留、区域与条款说明；隐私等级不兼容的请求不得路由至此 |
| `health_ref` | 当前 provider readiness 引用与观测时间；不替代 WP7 的工具 health |

至少两个不同的获批真实来源必须通过手动 capability smoke test。确定性 fake
在无网络环境中实现所有声明的结果，是单元测试的事实来源。

Manager-level `PricingSnapshotV1` 包含 `pricing_snapshot_id`、v1 currency（USD）、
effective time，以及每个获准 provider/model 到其 provider `price_table_version` 和
input/output rate 的映射。因此跨 provider fallback 的逻辑请求可以汇总成本，同时不
假装所有 provider 使用同一个 price-table version。

## 输入契约 — `LLMRequestV1`

管理 API 的同步和异步形式使用同一严格 schema。未知顶层字段直接拒绝；
provider 专用 wire 参数不得泄漏进该契约。

| 字段 | 必填 | 类型与语义 |
|---|:---:|---|
| `schema_version` | 是 | 固定为 `llm-request.v1` |
| `request_id` | 是 | 唯一逻辑请求 ID；只有显式幂等 replay 才可复用 |
| `policy_tag` | 是 | 来自已审核 inventory 的稳定调用目的；未知 tag 使用 baseline 路径 |
| `messages` | 是 | 有长度上限的有序 `{role, content, name?}` 列表；role 为 `system`、`developer`、`user`、`assistant` 或 `tool` |
| `generation` | 是 | `{temperature?, max_output_tokens, seed?, stop?}`；只有已记录的兼容规则可以删除不支持的可选字段 |
| `response_contract` | 是 | 下表定义的对象；管理层不得从模型文本猜测 schema |
| `routing_policy` | 是 | `{mode, baseline_route, cheap_route?, fallback_routes[], allowed_provider_ids[]}`；`mode` 为 `baseline` 或 `cheap_first` |
| `budget` | 是 | `{deadline_ms, max_physical_attempts, max_input_tokens?, max_output_tokens, max_total_tokens?, max_cost_usd}`；数值均为正，deadline 为端到端 |
| `pricing_snapshot_id` | 是 | 覆盖此请求所有 allowed provider/model route 的 manager-level snapshot |
| `tools` | 否 | 完整 WP7 `ScopedToolCatalogV1`，含 `catalog_id`、`health_snapshot_id`、`tools[]` 与 `excluded[]`；缺失表示无工具 |
| `tool_choice` | 否 | `none`、`auto`，或 `tools.tools` 中已有的一个原始工具名 |
| `policy_context` | 是 | 注册 call-site producer 输出的白名单类型化事实 `{contains_itinerary_state, request_mode, safety_class, producer_id, context_version, produced_at_utc}`；不得从 prompt text 或模型输出推断 |
| `trace_context` | 否 | 只含标识符的 `{trace_id?, parent_span_id?, correlation_id}` |
| `privacy` | 是 | `{data_class, allow_prompt_logging, allow_response_cache}`；默认仍只记录 metadata |

`response_contract` 包含：

| 字段 | 类型与语义 |
|---|---|
| `kind` | `text`、`json` 或 `tool_calls` |
| `schema_id` | 稳定的调用点 schema 名与版本 |
| `json_schema` | `json` 时必填；可作为 tool arguments 契约；须显式声明 `additionalProperties` 规则 |
| `semantic_validator_id` | 已注册的确定性验证器；只有审核过的自由文本 baseline 调用点可设为 `none` |
| `validator_inputs` | 调用点已知且经过 schema 检查的有界事实；禁止任意 conversation dump |
| `allow_empty` | 布尔值；有效空结果不得与解析失败混淆 |

无效请求在任何物理调用前失败，成本为 0。若 forced tool 不在 scoped catalog
中，错误为 `policy.invalid_tool_scope`，不得借此恢复该工具。

对每个已选 LLM 来源，WP5 记录内部 `LLMToolProjectionV1`：`projection_id`、父级
`catalog_id`/`health_snapshot_id`、`provider_id`，以及有序 `definitions[]`；每个
definition 含 `source_tool_name`、outbound `llm_tool_name`、description，以及由 WP7
`input_schema` 投影出的 JSON `parameters`。Source name 必须是
`ScopedToolCatalogV1.tools` 的严格子集，dotted-name restoration 必须还原原始名称。
返回 tool call 只有同时属于 projection 且父 catalog 仍有效时才能 dispatch。

## 输出契约 — `LLMResultV1`

| 字段 | 类型与语义 |
|---|---|
| `schema_version` | 固定为 `llm-result.v1` |
| `request_id`, `policy_tag` | 与输入完全一致的逻辑请求标识 |
| `status` | `succeeded`、`degraded` 或 `failed` |
| `output` | `{kind, text?, json?, tool_calls[]}`；只填充 `kind` 允许的成员 |
| `selected_route` | 被发布答案的 `{provider_id, model_id, policy_leg}`；失败时为 null |
| `validation` | `{json_parse, json_schema, semantic, validator_id, errors[]}`；各 gate 为 `passed`、`failed` 或 `not_applicable` |
| `attempts` | 有序 `PhysicalAttemptV1[]`，包括失败和被丢弃的 response |
| `usage` | 所有 attempts 之和：input/output/total tokens、provider-reported/estimated 标记、`cost_usd` 与一个 manager-level `pricing_snapshot_id`；attempt 保留各自 provider price-table version |
| `timing` | `{started_at_utc, completed_at_utc, total_latency_ms, deadline_ms}`；duration 使用 monotonic clock |
| `degradation` | null，或 `{reason_code, from_route?, to_route?, released_fallback}` |
| `error` | 成功时为 null；否则为含 code、class、retryability、安全 message detail 与 last attempt ID 的 `LLMErrorV1` |
| `trace` | 只含 correlation IDs；WP8 消费 emitted events，而不是原始 prompts/responses |

`succeeded` 表示首选/批准路径给出的输出通过全部适用 gate。`degraded` 仍有
有效的已发布输出，但使用了声明的 fallback，或首选路径已耗尽。`failed` 不得
包含已发布输出。语法正确但语义错误的对象绝不能标为成功。

每个 `PhysicalAttemptV1` 包含：

`attempt_id`、`request_id`、从 1 开始的 `attempt_number`、`provider_id`、
`model_id`、`policy_leg`（`baseline`、`cheap`、`escalation` 或 `fallback`）、
`attempt_kind`（`initial`、`transport_retry`、`compatibility_retry`、
`validation_retry` 或 `route_fallback`）、UTC 开始时间、monotonic latency、
`outcome`、可选 HTTP status/provider request ID、已应用兼容修改、验证摘要、
token counts、cost、price-table version 和安全 error code。每调用一次 provider
SDK method 就产生且只产生一个 attempt 和一个 usage event，即使调用抛错或
没有返回 usage object。

## 错误与重试语义

错误使用下列稳定类别：

| 类别 | 必需 codes | 默认动作 |
|---|---|---|
| `request` | `invalid_request`、`unknown_schema`、`invalid_tool_scope` | provider 调用前失败 |
| `policy` | `unsafe_site`、`provider_not_allowed`、`capability_mismatch`、`privacy_policy_mismatch` | 允许时 fail closed 到 baseline，否则失败 |
| `budget` | `deadline_exhausted`、`attempt_budget_exhausted`、`token_budget_exhausted`、`cost_budget_exhausted` | 不发起新 attempt |
| `transport` | `connect_error`、`timeout`、`rate_limited`、`provider_5xx` | 仅在幂等且预算足够时做有界 retry/fallback |
| `compatibility` | `unsupported_parameter`、`unsupported_response_format`、`unsupported_tools` | 每个字段只应用一次已注册 adaptation，然后重试 |
| `validation` | `malformed_json`、`json_schema_violation`、`semantic_violation`、`invalid_tool_call` | policy 允许时进行一次有界修复或 baseline escalation |
| `provider` | `auth_failed`、`provider_4xx`、`content_blocked`、`empty_response`、`usage_missing` | 除显式映射外通常不重试 |
| `internal` | `adapter_error`、`validator_error`、`cancelled` | 安全失败，绝不暴露 secrets |

各重试层不得隐式嵌套。Managed client 将 SDK automatic retry 设为 0，使管理
层能够计算每个物理 attempt。动手前先确认现状值，不要以为这步是空操作：
`client.py` 会把 `LLM_SDK_MAX_RETRIES`（**默认 2**）作为 `max_retries` 传给每一次
`OpenAI`/`AsyncOpenAI` 构造。也就是说一次逻辑调用今天就可能是三次计费的 HTTP
尝试，而 `record_response_usage` 只看得到最后一次——把这个差值量出来，是你
baseline 阶段很好的第一个结果。在 sleep 或调用前检查 backoff、`Retry-After`、
deadline 和预计下次成本。兼容重试只能修改已测试 capability rule 指定的一个
字段。验证重试使用版本化调用点 repair template 与原始可信 validator inputs，
不能要求模型编造缺失证据。所有 attempts，包括被丢弃的 cheap answer，都要
计费。

## 向后兼容接入

实现必须保留当前公开 imports，同时引入类型化 gateway，例如
`invoke_llm(request)` 与 `invoke_llm_async(request) -> LLMResultV1`。

- **`client.py`：** 保留 `create_sync_client`、`create_async_client` 和
  `create_agent_sync_client`；内部可委托给 provider registry。Azure fallback
  和 OpenAI-compatible 部署均须继续可用。
- **`llm_compat.py`：** 保留 `create_chat_completion` 与
  `create_chat_completion_async`。Shim 构造 `LLMRequestV1`，在 SDK 调用前
  剥离 MetaRec 专用 policy fields，保留工具名 sanitize/restore，调用类型化
  层，并把成功结果投影回 legacy caller 所需的 SDK-shaped response。
- **`llm_usage.py`：** 扩展当前 ledger，不建立第二套 counter。新增
  request/policy/attempt/provider/leg/pricing-snapshot/provider-price-version fields 和 `attempt_id`
  幂等键。兼容 shim 返回的 response 标记为已记录，使现有
  `record_response_usage(...)` 调用成为幂等操作，而不是重复计费。
- **调用点：** 增加已审核的 `policy_tag`、response-contract ID 和最小类型化
  policy context；不得仅为了加入管理层而修改 prompt 或业务 schema。
- **WP7/WP8：** 保持上述 scoped-tool 单向不变量；向 WP8 发出稳定 metadata
  events，但不暴露原始 prompt、secret 或 provider payload。

同步和异步路径必须通过同一套 contract/fault matrix。Global kill switch 恢复
当前 baseline provider/model 选择，同时保留安全验证与计费。

## 交付物

1. **D0 — Interim Report（必需）。** 报告须包含所有 LLM 调用点与当前
   client/compat/usage 流程的系统图、复现的 baseline 行为和成本、拟议契约、
   所有权边界、风险登记与冻结的评测计划。系统理解工作已计入排定的工作量。
   初步 adapter 或演示可以提交，但属于可选，不是 interim 验收前置。
2. **D1 — Inventory 与 capability registry。** 记录每个生产调用点、contract、
   baseline model、risk class 和 fallback；手动验证两个真实获批来源，并在 CI
   中验证确定性 fake。
3. **D2 — 类型化服务层与 shims。** 实现 schemas、同步/异步 gateway、provider
   adapters 和以上三个兼容接点。
4. **D3 — 预算约束的可靠性引擎。** 使用 fake clock 和确定性故障，实现
   deadline-aware transport、compatibility、validation retry 及 provider/model
   fallback。
5. **D4 — 结构化验证。** 为已接入的结构化调用点版本化 JSON Schemas 与
   semantic validators；把 malformed/invalid 样例保留为 regression fixtures。
6. **D5 — Exactly-once usage 与控制。** 记录所有物理 attempts，执行
   cost/token/attempt budgets，显示按 tag/provider 汇总，并提供 enrollment flags
   和 kill switch。
7. **D6 — 低风险成本策略。** 先盘点 spend，再在相同 site-specific fixtures
   上比较 current baseline、always-cheap、always-baseline、heuristic cheap-first 与
   proposed validated cheap-first。
8. **D7 — Replay 与 regression report。** 一条离线命令输出逐 case 结果、
   quality/validity/cost/latency 汇总、paired CI、配置 hashes 和 failure slices。
   本项目不包含 live LLM judge。

## 评测协议

- 冻结 provider/model revisions、价格表、prompt/schema versions、fixture IDs
  和 MetaRec commit。无网络单测使用 fake source；真实来源只在显式 credential
  与费用上限下运行。
- 每个 cheap-first 调用点至少建立 150 个经过隐私审查的请求。按 user/
  conversation 或 semantic template 切分。打开 locked test 前冻结 labels 与
  调用点 invariants；gold label 不由 LLM judge 生成。
- 所有系统使用相同请求。计入 cheap、repair、retry、escalation 与 failure
  legs。Enrolled-site saving 与 whole-workload saving 使用两个不同分母。
- 在 conversation/user group 层进行 paired cluster-bootstrap CI。Pilot 后、
  打开 locked labels 前冻结 non-inferiority margin 和最终样本量。
- Fault tests 覆盖 timeout、connection reset、429/`Retry-After`、5xx、不支持
  参数、usage 缺失、malformed JSON、schema-valid 但语义错误 JSON、非法 tool
  call、provider outage 与恢复。
- 运行一组 WP7 排除工具的 tool-scope invariant corpus。每个 outbound request
  的工具集必须与输入相同或为严格子集，绝不能是超集。

## 可衡量成果

| | 目标 |
|---|---|
| **验收** | 两个获批真实来源通过书面 manual capability matrix；fake source 在无网络测试中覆盖全部 error/validation states |
| **验收** | 100% 已盘点生产调用点具备稳定 policy tag、response-contract ID、risk class 和已测试 baseline fallback |
| **验收** | 确定性 fault matrix 中没有执行超出其 deadline、attempt、token 或 cost budget；每个 case 均以有效 `LLMResultV1` 结束 |
| **验收** | 每个 fake 物理 SDK invocation 恰有一个 usage event，pre-call rejection 为零；汇总 token/cost 与 attempt records 完全一致 |
| **验收** | 至少 500 次结构化 fixture 执行中，不发布 malformed、schema-invalid、semantic-invalid 或超出 scope 的工具结果；报告 binomial upper bound，不宣称普遍零风险 |
| **验收** | 未知/高风险 tags，以及两个低风险 tag 的 itinerary-bearing 版本，在 100% contract tests 中走 baseline route |
| **验收** | 正常、stale-health 与 outage fixtures 上，WP7 scoped-tool invariant 的工具恢复次数为 0 |
| **验收** | 每个 enrolled site 均报告相对 current、always-cheap、always-baseline 的 paired quality–cost curve 与置信区间（CI）；released quality 必须满足导师冻结的 non-inferiority margin。每站节省 25% 是方向性目标而非事后 pass rule；若全部系统/安全标准达成，诚实 null result 可接受 |
| **验收** | 在声明的 fake-provider benchmark 上，gateway-only p95 overhead ≤10 ms；分别报告 accepted-cheap、retry、repair、escalation 的端到端 p50/p95 |
| **拓展** | 在一个调用点使用 FrugalGPT-style learned correctness scorer 和 calibrated threshold 替代 heuristic acceptance policy |
| **拓展** | 在相同 held-out quality bound 下评测 RouteLLM-style pre-generation router |
| **拓展** | 增加第三个真实 provider adapter，或具有独立 contract 与 locked corpus 的第三个低风险调用点 |

25% 成本降低是预注册研究目标，不是降低质量的许可。即使结果为 null，也必须报告
effect size、CI、eligible-traffic coverage 与 price sensitivity。

## 工作量计划（2 人）

| 阶段 | 周次 | 成员 A — providers/reliability | 成员 B — contracts/cost/evaluation |
|---|---|---|---|
| 系统理解 | S1 w1–4 | 复现 client/compat 行为；盘点 provider capabilities 与 retry layers | 盘点 call sites/usage；复现 baseline cost 与 structured failures |
| Interim Report | S1 w5–6 | 共同完成系统图、baseline evidence、architecture/contract review 与风险登记；初步代码可选 | 共同冻结 fixtures、metrics、splits 与 evaluation plan；初步代码可选 |
| 首轮实现 | S1 w7–10 | Provider registry、fake adapter、sync/async gateway 与 budgets | Request/result schemas、JSON Schema 与 semantic-validator registry |
| 可靠性与 shims | S1 w11–13 | Retry/fallback engine 与 `client.py`/`llm_compat.py` 兼容 | Exactly-once `llm_usage.py`、幂等与首个 regression runner |
| 成本策略 | S2 w1–5 | Provider/model policy、fault hardening 与 kill switch | Site corpora、labels、cheap-first rules 与 threshold pilot |
| Locked evaluation | S2 w6–10 | 在费用上限下运行 live capability/latency | Paired quality-cost evaluation、CI、price sensitivity 与 scope tests |
| 移交 | S2 w11–13 | Operations guide 与 rollback demo | Reproducibility package、report 与 failure analysis |

两名成员都要审核安全分类、semantic validators 与 accounting。Interim Report
不是额外加在计划之外的工作：S1 第 1–6 周已明确用于系统理解与 baseline 复现。

## 风险与保护措施

- **隐藏的 SDK retry 会破坏计费。** 这不是假设：当前默认值就是
  `LLM_SDK_MAX_RETRIES=2`。Managed client 禁用 SDK retry，服务层是
  唯一 retry owner。
- **有效 JSON 仍可能错误。** JSON Schema 后，调用点验证器继续检查已知
  domain、allowed action keys 与 supplied facts。
- **Retry 会放大成本。** 只有 time、attempt、token 和 cost budgets 均允许时
  才发起下一次尝试。
- **Cheap model 可能通过表面检查。** 确定性 contract 之外还要使用 locked
  semantic labels 并分析 false accept。
- **Provider drift 会改变 capability 与 price。** 每份报告冻结 registry 与
  price version；capability smoke test 不得在 PR CI 中隐式运行。
- **工具可用性不是 LLM 决策。** WP5 只消费 WP7 catalog，并强制单调删除。
- **日志可能泄漏私人文本。** Attempt event 默认只含 hash、size、contract
  status 与 usage，不含原始 messages 或 outputs。

## 编码智能体与独立思考

编码智能体可以搭建 adapters、schemas、fake clients、parsers 与 metric code。
它不能替学生决定哪些调用点可以安全地使用便宜模型、编造 gold semantic
labels、推断 provider 条款，或证明 retry/cost policy 合理。答辩重点是这些
决策、反例与失败分析。

## 边界

工作集中在一个自包含 LLM management module，以及对 `client.py`、
`llm_compat.py`、`llm_usage.py` 和审核过的 call-site metadata 所做的向后兼容
修改。不得改变推荐排序、provider-tool 选择、仅为改善实验而修改 prompts、
itinerary logic 或 solver behavior。WP7 负责 scope tools；WP8 只观察 events。
参见[项目集合规则](../README-zh.md)。

## 阅读材料

| 资料 | 阅读目的 |
|---|---|
| Chen、Zaharia、Zou，**FrugalGPT: How to Use Large Language Models While Reducing Cost and Improving Performance**，2023 — [本地 PDF](papers/frugalgpt.pdf)；[arXiv:2305.05176](https://arxiv.org/abs/2305.05176) | Learned correctness scoring 与 cost-quality frontier；本项目将 learned routing 作为 stretch |
| Ong 等，**RouteLLM: Learning to Route LLMs with Preference Data**，2024 — [本地 PDF](papers/routellm.pdf)；[arXiv:2406.18665](https://arxiv.org/abs/2406.18665) | Quality constraint 下的 pre-generation routing；用于 stretch comparison |
| Dean 与 Barroso，**The Tail at Scale**，2013 — [本地 PDF](papers/the-tail-at-scale.pdf)；[CACM](https://cacm.acm.org/research/the-tail-at-scale/) | Tail latency，以及重复工作为何必须有明确 cost/load budget |
| Brooker，**Timeouts, Retries, and Backoff with Jitter** — [AWS Builders' Library](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/) | Deadline-aware retry、idempotency、retry amplification 与 jitter |
| JSON Schema，**2020-12 Specification** — [官方规范](https://json-schema.org/specification) | 可移植结构验证；不能替代 semantic validation |

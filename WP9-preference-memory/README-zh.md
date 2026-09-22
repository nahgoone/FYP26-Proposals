# WP9 · 时序与冲突感知的偏好记忆

**简体中文** | [English](README.md)

> 遇到不熟悉的术语，请查阅[统一术语表](../README-zh.md#术语表)。

| | |
|---|---|
| **团队人数** | 3 人 |
| **难度** | 较难（●●●●○） |
| **验收领域** | 独立餐厅推荐与电影推荐 |
| **核心证据** | 变更/生命周期正确性、检索 NDCG@5、陈旧记忆与约束违反率 |

## 背景与为什么值得选择

一个有用的推荐系统应当记住用户对花生过敏、最近调整了预算，或已经不再喜欢恐怖片。一个粗糙的记忆系统却可能把推测当成事实，让过时偏好覆盖本次明确要求，甚至让用户已删除的信息再次出现。本项目把这些产品风险转化为可定义、可实现、可测量的工程研究问题。

学生会完成一个小而完整的记忆子系统：类型化抽取、用户确认、时序存储、冲突处理、检索、界面和按时间回放的评测。项目能训练数据库与 API 设计、信息检索、隐私友好的产品设计、LLM 评测和安全接入能力。这些经验也可以迁移到助手、客服 Agent 以及任何需要长期个性化的系统。

MetaRec 已经保存跨会话用户画像，并在部分推荐链路中使用。现有实现是必须复现的 legacy baseline，不需要学生重新发明。理解系统和复现 baseline 明确计入工作量。

## 研究问题与边界

经过用户确认、具有时序信息且按查询检索的记忆层，能否提升相关偏好的召回，同时不增加陈旧记忆激活，也不覆盖用户本次明确约束？

必做实验仅覆盖已登录用户、英文、独立的餐厅与电影推荐。Schema 应可扩展至其他 domain，但行程规划、其他 domain、静默写入、模型微调和通用向量数据库均不在范围内。现有 profile API 与 legacy memory 全程保留。

## 这些论文能提供什么、不能提供什么

- **LaMP 是最可迁移的方法。** 它的 query-aware profile retrieval 和受控个性化 baseline 可直接启发本项目的检索器；但 LaMP 不是可变的对话事实库，也没有定义纠错或删除。
- **MemGPT 只提供局部架构启发。** 有限工作上下文、分层记忆和分页检索值得借鉴；本项目不采用模型自主写入，任何持久化都必须得到用户明确确认。
- **LoCoMo 是 benchmark 启发，不是候选算法。** 其按时间的多会话、时序、多跳和对抗样例可用于设计 replay 与 provenance 标注，但它没有解决 MetaRec 的偏好冲突策略。
- **LongMemEval 补充 LoCoMo。** 它启发我们分别评测抽取/更新、索引/检索、读取和拒答，避免端到端分数掩盖真正失败的阶段。

只安装或复现 MemGPT，或只报告 LoCoMo 问答准确率，不构成本项目的完成。

## 必须复现的系统 baseline

首先追踪从 conversation storage 到 structured preferences、`metadata.profile_memory`、`taste_persona`、推荐上下文融合以及两个目标 graph 的链路。你要复现的旧版行为几乎都集中在一个文件 `profile_model.py` 里，从它入手：

| 旧版步骤 | 函数 |
|---|---|
| 把已确认的偏好转成 memory entry | `profile_memory_entries_from_preferences(...)`——注意它默认 `source="confirmed_recommendation"` |
| 在上限内把新 entry 合并进已存的 | `merge_profile_memory_entries(...)`、`PROFILE_MEMORY_MAX_ENTRIES` |
| 把 entry 压缩成 persona 句子 | `summarize_profile_memory(...)`、`TASTE_PERSONA_MAX_WORDS` |
| 读回 persona | `taste_persona_of(...)` |
| 在 profile 边界提交两者 | `apply_profile_memory_from_preferences(...)`，由 `main.py` 调用 |
| 渲染推荐器真正看到的 block | `build_recommender_profile_block(profile, domain)` |

注入 prompt 的位置在 `llm_service.get_system_prompt`：`taste_persona` 会和
demographics、constraints、domain preferences 一起被拼进一个 `profile_context`
字符串。设计 `rendered_memory_block` 之前先把那段字符串读一遍——B1 本质上是
**prompt 里的一段散文**，这正是你的 v2 arm 必须同时给出类型化 `preference_patch`
的原因，也是为什么公平对比不能只是 diff 两坨文本。

在完全相同的冻结请求上复现：

| 编号 | 系统 |
|---|---|
| **B0 — cold** | 不读取或注入持久偏好记忆，但仍执行当前请求约束。 |
| **B1 — legacy** | 不改动现有 `profile_memory`、自动生成的 `taste_persona` 和当前 domain preference 注入。 |
| **M2 — v2** | 本项目的确认式事实库与 query-aware retriever；该实验臂关闭 legacy 自动记忆/persona 注入。 |

三组必须使用相同推荐模型、prompt、provider 候选快照、可用时相同 seed 和相同后处理。只读适配器可以给 legacy entry 生成确定性 `legacy_fact_id`，但不得回写 legacy 数据，也不得把无法映射的 persona 文本伪装成事实。

## 记忆生命周期策略

v2 持久记忆只能在已登录用户确认一个范围明确的 proposal 后改变。允许的触发来源只有：(1) 明确的 remember、correct/update 或 forget 指令；(2) 独立推荐结果后的可见 **Save memory suggestions** 操作；(3) memory UI 中的创建、编辑或删除。

抽取器只能返回 `ADD`、`UPDATE`、`DELETE` 或 `NOOP`。更新和删除必须指向稳定 fact ID。隐含、未知、自相矛盾或证据不足的内容必须以 `NOOP` 拒绝；普通查询和模型生成的总结不能写入。确认操作必须幂等，并采用乐观版本检查。

Predicate 来自版本化 allow-list，并声明单值/多值 cardinality 与 JSON value schema。明确纠错 supersede 冲突的 active fact；明确删除优先于更早观察；`as_of` 时刻的有效窗口决定事实是否 active。被 supersede 的事实可审计但不可检索。

每条事实至少保存稳定 `fact_id`、认证 owner、domain、predicate、类型化 value、规范化文本、polarity、有效期、status、confidence、source type、conversation/message IDs、受限 evidence、冲突/替代关系、时间戳以及 schema/policy version。每次变更追加最小 audit event。

删除必须从 active row、索引、cache 与派生 context 中清除 value/evidence。为防止 replay 复活，只允许保留一个 opaque tombstone（删除标记），其中只有防止复活所需的 ID 与删除元数据，不含原值与证据。若唯一来源 conversation 被删除，复制的 evidence 与索引也必须清除；只有用户后来独立重新确认的事实才可保留 value，并标记 `user_reconfirmed` provenance。

## 完整输入输出契约

API 边界拒绝未知字段。所有时间使用 RFC 3339 UTC，ID 为 opaque string，`schema_version` 必填，`user_id` 只能从服务端认证会话获得，绝不接受请求 JSON 中的 user ID。

### A. Proposal 输入 — `MemoryProposalRequestV1`

| 字段 | 类型与规则 |
|---|---|
| `schema_version` | 固定为 `memory-proposal-request.v1` |
| `request_id` | 唯一幂等/关联 ID |
| `conversation_id` | 当前用户拥有的 standalone conversation |
| `message_ids` | 非空、有序、属于当前用户、数量受限的来源消息 ID |
| `domain` | `restaurant` 或 `movie` |
| `source_text` | 由 `message_ids` 对应的受限文本；服务端校验 |
| `trigger` | `explicit_command`、`save_suggestions` 或 `profile_ui` |
| `as_of` | 抽取参考时间 |

### B. Proposal 输出 — `MemoryMutationProposalV1`

| 字段 | 类型与规则 |
|---|---|
| `schema_version` | 固定为 `memory-mutation-proposal.v1` |
| `proposal_id` | 稳定 proposal ID |
| `operation` | `ADD`、`UPDATE`、`DELETE` 或 `NOOP` |
| `target_fact_id` | update/delete 必填，其他情况缺省 |
| `domain`, `predicate` | 已验证 domain 与 allow-list predicate |
| `value_json` | 类型化 value；delete/no-op 时缺省 |
| `normalized_text` | 规范化展示/检索文本；delete/no-op 时缺省 |
| `polarity` | `prefer`、`avoid` 或 `require`；delete/no-op 时缺省 |
| `valid_from`, `valid_to` | 建议有效期，结束时间可为空 |
| `evidence_excerpt` | 来自获准 source message 的受限原文证据 |
| `source_message_ids` | 输入 IDs 的子集 |
| `confidence` | 校准后的 `[0,1]`；不能代替用户确认 |
| `abstain_reason` | `NOOP` 时必填，否则为空 |

### C. 确认输入 — `ConfirmedMemoryMutationV1`

| 字段 | 类型与规则 |
|---|---|
| `schema_version` | 固定为 `confirmed-memory-mutation.v1` |
| `proposal_id` | 一个未过期且 owner-authorised 的 proposal |
| `edited_fields` | 可选；只能修改 allow-list 中的 value、polarity 或有效期 |
| `idempotency_key` | 唯一逻辑确认 key |
| `expected_profile_version` | 用户看到的 optimistic-lock version |

### D. 变更输出 — `MemoryMutationResultV1`

| 字段 | 类型与规则 |
|---|---|
| `schema_version` | 固定为 `memory-mutation-result.v1` |
| `proposal_id` | 原样返回 proposal ID |
| `status` | `created`、`updated`、`deleted`、`noop` 或 `conflict` |
| `fact` | create/update 后的事实；其他情况为空 |
| `superseded_fact_ids` | 此次变为 inactive 的有序 ID |
| `audit_event_id` | append-only event ID；仅 `noop` 时为空 |
| `profile_version` | 已提交版本；冲突时为当前版本 |

### E. 检索输入 — `MemoryQueryV1`

| 字段 | 类型与规则 |
|---|---|
| `schema_version` | 固定为 `memory-query.v1` |
| `request_id` | 当前推荐请求 ID |
| `domain` | `restaurant` 或 `movie` |
| `query_text` | 用户本次请求 |
| `current_preferences` | 已解析的当前轮软偏好 |
| `current_constraints` | 已解析的当前轮硬约束 |
| `as_of` | 时序可见性边界 |
| `top_k` | 正整数且有上限的事实数量 |
| `token_budget` | rendered memory 的最大 token 数 |
| `mode` | `off`、`legacy` 或 `v2`；由服务端选实验臂 |

### F. 检索输出 — `MemoryContextV1`

| 字段 | 类型与规则 |
|---|---|
| `schema_version` | 固定为 `memory-context.v1` |
| `request_id`, `domain`, `mode` | 与输入完全一致 |
| `facts` | 有序 active facts，含 ID、value、有效期、source 以及 lexical/semantic/recency/confidence/final score |
| `preference_patch` | 当前 graph 可接收的类型化 domain preference，只来自已检索 active facts |
| `rendered_memory_block` | 仅从 `facts` 确定性生成的受限文本；不用时为空 |
| `excluded` | fact ID 及 `expired`、`superseded`、`deleted`、`wrong_domain`、`conflict`、`irrelevant` 或 `budget` 原因 |
| `token_count` | 使用冻结 tokenizer 计算的文本 token 数 |
| `schema_version_used`, `policy_version`, `retriever_version` | 可复现元数据 |

餐厅 adapter 同时使用 patch 与有依据的 block；电影 adapter 只使用 typed patch，不能反向解析 prose。Memory 故障必须返回合法空 context，让推荐按 B0 行为继续。

## 融合与接入契约

唯一允许的优先级为：

`manual profile/defaults` **<** `retrieved v2 preference_patch` **<** `本次请求明确 preferences 与 constraints`。

融合后、排序前执行 hard filter。记忆可以加强但绝不能放宽本次请求。输出字段必须被现有 restaurant/movie preference schema 接受，否则带 warning 丢弃，不能把未类型化字段泄漏进 graph state。

新增 owner-authorised 的 proposal、confirmation、fact list/update/delete 与 query/preview endpoints。现有 profile GET/PUT 继续工作，以事务方式保留 unknown/reserved metadata，且不得修改或复活 v2 row。请求级开关选择 `off|legacy|v2`；验收前生产默认保持 legacy，itinerary execution 强制关闭 v2 读写。

## 交付物

1. **D0 — Interim Report。** 必修系统理解：call/data-flow 图、B0/B1 复现、至少八个实测 failure case、冻结的 schema/predicate catalogue/评测计划，以及隐私与删除 threat model。Migration、in-memory retriever 或 confirmation mock 等初步实现为可选项，不能替代系统理解。
2. **D1 — Proposal 与确认流程。** 类型化抽取、拒绝策略、source/owner 校验、确认/编辑/拒绝 UI 与 fixtures。
3. **D2 — 版本化事实库。** CRUD、有效期、supersession、乐观并发、audit、幂等、删除和 migration。
4. **D3 — Query-aware retriever。** lexical + structured + time + confidence 为必做；embedding 为 stretch；公开各分量 score 与 exclusion。
5. **D4 — Adapter 与控制。** 餐厅/电影 adapter、确定性 block、融合测试、feature flag、单请求禁用和 legacy 保留。
6. **D5 — Memory management UI。** 查看 source/time/status/history，并创建、纠错、过期或删除单条 fact。
7. **D6 — Replay corpus 与 evaluator。** Synthetic persona、pooled qrels、一条命令报告、逐样例 artifact 和 confidence interval。

## 三人分工

| 负责人 | 主要责任 | 共同责任 |
|---|---|---|
| **学生 A** | extractor、标注指南、confirmation 与管理 UI | contract review 与 qrel 标注 |
| **学生 B** | repository、冲突策略、audit、migration 与删除 | lifecycle fixture 与隐私测试 |
| **学生 C** | retriever、两个 adapter、replay runner 与统计 | baseline 复现与集成 |

三个人都必须理解并能答辩完整的端到端契约。

## 评测接口

Evaluator 按时间读取 JSONL，每行是一个 event：

```json
{"persona_id":"p01","seq":7,"timestamp":"2026-02-03T10:00:00Z","event_type":"correct","text":"I no longer like horror; prefer comedy","expected_operation":"UPDATE","expected_active_facts":["genre:comedy"],"relevant_fact_ids":[]}
```

`event_type` 只能是 `message`、`confirm`、`correct`、`forget` 或 `query`。Query row 还包含 `current_constraints`；mutation row 可包含 `expected_operation` 和 `expected_active_facts`；retrieval row 包含人工判断的 `relevant_fact_ids`。

```text
python -m eval.memory_replay --fixture eval/fixtures/memory_v1.jsonl \
  --systems cold legacy v2 --out artifacts/memory-eval
```

逐 case 输出 proposal、active facts、检索/注入 ID 及 rank/score、推荐 ID、latency、token 和 invariant violation。汇总报告包括：

- 包含 `NOOP` 的 operation macro-F1 与 proposal precision；
- active-set/lifecycle exact accuracy；
- pooled graded NDCG@5、judged-pool Recall@5 与 unjudged rate；
- fact/query 两级 false activation 与 stale activation；
- blinded downstream quality 与 hard-constraint violation；
- 删除复活、越权和幂等失败；
- p50/p95 latency、token compliance 和 persona-cluster bootstrap CI。

按 persona 切分并保持内部时间顺序。每个 retriever 至少 pool top-10，对语义等价的 B1/M2 fact 进行 canonicalisation，随机化判断顺序，并让两位标注者共同标注一个 stratified subset。默认只用 synthetic conversation；participant data 需要事先获得导师/伦理批准并定义 retention plan。

## 验收证据

- Operation macro-F1 ≥0.80，可能持久化 proposal 的 precision ≥0.85。
- Lifecycle exact accuracy ≥0.90；所有 authorization/idempotency fixture 通过。
- 所有删除 case 在清 cache、重启和 source replay 后仍不存在；当前 hard constraint 从不被覆盖。
- M2 的 NDCG@5 提升相对较强 retrieval baseline，其 persona-bootstrap 95% 下界超过导师预先冻结的最小效果；10% relative lift 是方向性目标。
- Fact-level false activation ≤5%，同时报告 query-level rate 与 CI。
- 在声明硬件、1,000 facts 条件下 p95 retrieval ≤75 ms，始终满足 top-k/token budget。
- Downstream quality 在预先冻结 margin 下不劣于 B1，point estimate 提升，constraint violation 不增加。

Pilot 后、打开 locked test 前冻结阈值。严谨的 null result 仍是有效研究；看过 test 后改变 label 或 threshold 不是。

## Coding Agent 与独立思考

Coding Agent 可以搭建 schema、CRUD endpoint、migration、UI form 和 fixture。答辩重点是：什么可以安全记忆、冲突策略为何合理、如何证明删除、qrel 是否公平，以及如何定位端到端失败发生在哪个阶段。

## 阅读材料

| 材料 | 在本项目中的定位 |
|---|---|
| Salemi 等，**LaMP**（2023），[`papers/lamp.pdf`](papers/lamp.pdf)，[arXiv](https://arxiv.org/abs/2304.11406) | 主要可迁移检索方法；不是可变事实库。 |
| Packer 等，**MemGPT**（2023），[`papers/memgpt.pdf`](papers/memgpt.pdf)，[arXiv](https://arxiv.org/abs/2310.08560) | 仅作为有限/分层记忆架构启发。 |
| Maharana 等，**LoCoMo**（ACL 2024），[`papers/locomo.pdf`](papers/locomo.pdf)，[ACL](https://aclanthology.org/2024.acl-long.747/) | 按时间与对抗 benchmark 设计启发。 |
| Wu 等，**LongMemEval**（ICLR 2025），[OpenReview](https://openreview.net/forum?id=pZiyCaVuti) | 分阶段评测 update、retrieval、reading 与 abstention。 |

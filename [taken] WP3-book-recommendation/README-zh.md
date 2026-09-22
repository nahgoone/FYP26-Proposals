# WP3 · 面向 MetaRec 的 Hybrid 与多样化图书推荐

**简体中文** | [English](README.md)

> 遇到不熟悉的术语，请查阅[统一术语表](../README-zh.md#术语表)。

| | |
|---|---|
| **人数** | 1 人 |
| **难度** | 中等（●●●○○） |
| **Domain** | book |
| **核心证据** | 排序准确性、intra-list diversity、catalogue coverage、冷图书表现 |

## 背景与为什么值得选择

图书能揭示单一推荐指标的弱点：十本几乎相同的惊悚小说可能得分很高，却不一定有用；一个多样列表可能很有趣，却不够相关。图书反馈也较稀疏，而且 edition、ISBN 与 work identity 经常混乱。本项目要求学生平衡 relevance 与 diversity，并把 trade-off 明确展示出来。

项目训练 content/collaborative recommendation、多目标排序、实体 ID、离线评测与生产 API 接入。必做模型保持轻量，因此一名学生可以把时间用于实验质量和完整系统，而不是 GPU 规模。

## 研究问题与范围

带受控 topic diversification 的 content/collaborative hybrid，能否比 MetaRec generic path 更好地重排现有 book candidates，尤其改善新书或稀疏书籍，同时不牺牲 relevance？

项目只排序当前 Hardcover/Open Library 链路返回的候选。不构建 crawler，不修改 provider retrieval、domain routing 或 itinerary，不生成图书事实，也不解决通用跨 provider entity resolution。Text embedding 可选；透明的 metadata/BM25 + shallow collaborative hybrid 是必做核心。

## 现有实现策略与 baselines

保留当前 provider、normalisation、deduplication 和 generic ranking 作为 feature-off baseline。

| 编号 | 系统 |
|---|---|
| **B0 — generic** | 当前 MetaRec generic candidate order/score，不改动。 |
| **B1 — classical** | BM25 metadata relevance 加 development data 上较强的 MostPopular 或 ItemKNN/EASE。 |
| **M2 — hybrid-diverse** | Query/profile content match + 可用时 collaborative affinity + 校准 popularity，之后执行声明的 MMR/xQuAD-style topic diversification。 |

比较 diversification 前后的 relevance model，并只在 development data 扫 trade-off coefficient。Cold/unmapped book 使用 content 与 popularity；缺失 collaborative feature 不能编码成负信号。

## 完整运行时输入契约

拒绝未知 top-level 字段。时间为 RFC 3339 UTC。认证 server context 提供 `user_id`，client JSON 不提供。

### `RankerRequestV1`

| 字段 | 类型与规则 |
|---|---|
| `schema_version` | 固定为 `ranker-request.v1` |
| `request_id` | 推荐请求 correlation ID |
| `task_id` | 当前 MetaRec task ID |
| `domain` | 固定为 `book` |
| `query` | 当前用户请求原文 |
| `fused_preferences` | 类型化 book preferences，如 genres/subjects、authors、publisher、language 和当前约束 |
| `candidates` | 有界、已 normalise/deduplicate 的 `RecommendationItemInternal[]` |
| `interactions` | 按时间的 `ItemInteractionV1[]`，可为空 |
| `top_k` | 有上限结果数 |
| `seed` | 随机组件和 tie-breaking 使用的整数 |

每个 `RecommendationItemInternal` 必须且只能包含 `id`、`domain`、`title`、`subtitle`、`description`、`image_url`、`url`、`rating`、`reviews_count`、`source`、`tags`、`why`、`gps_coordinates`、`raw`。可选值缺失时为 null。已校验 `raw` 可包含 provider book/work/edition key、ISBN、authors、subjects、language、publisher、publication year、description。

`RecommendationItemInternal` 只是本 proposal 给一个**已经存在**的形状起的名字，不要去代码里找这个类。它就是 `service.py` 里的 `RecommendationItem`，即 graph 内部传递的 item；对外那个更严格的是 `main.py` 里的 `RecommendationItemAPI`，字段完全一样**但没有 `raw`**。区分这两个名字很重要：`raw` 正是你的 provider 专有特征所在，也正是绝对不能流到客户端的东西。

### `ItemInteractionV1`

| 字段 | 类型与规则 |
|---|---|
| `event_id` | 唯一幂等 ID |
| `domain` | 固定为 `book` |
| `item_id` | 之前 result 中展示的 canonical ID |
| `action` | `save`、`hide`、`positive`、`negative` 或 `consumed` |
| `result_id` | 展示 item 的 result |
| `occurred_at` | 服务端记录时间 |

**这条接缝已经存在——你是消费它，不是去造它。** MetaRec 已经自带了 item 级交互的存储和 UI
，你 pin 的 commit 里就有。注册用户会在每张
generic 结果卡片下看到 **Save / Not interested / Read** 三个 chip，游客看不到。
不要再加第二个控件或第二张表，也不要把结果级的 `/api/feedback` 改名冒充 item feedback——它依然没有 item id。

它在哪、你调什么：

| 部分 | 位置 |
|---|---|
| 表与迁移 | `item_interactions`，`alembic/versions/20260821_0007_item_interactions.py` |
| 你的读取接缝 | `business_repositories.item_interaction_repository.list_for_user(user_id, domain="book")`——按时间排序，默认只返回生效行；`include_revoked=True` 拿完整审计轨迹 |
| 线上投影 | `business_models.to_interaction_v1(record)` 给出的正是上表的 `ItemInteractionV1` 形状，外加 `schema_version="item-interaction.v1"`；不含 `user_id` 也不含 payload，可以直接 dump 进你的 evaluator fixture |
| HTTP（UI 和冒烟测试用） | `POST/GET /api/item-interactions`、`DELETE /api/item-interactions/{event_id}`、`GET /api/item-interactions/options?domain=book` |
| UI 控件 | `MetaRec-ui/src/ui/ItemInteractionControls.tsx`，由 `Chat.tsx` 里的 `GenericItemsSection` 挂载 |
| 契约测试 | `tests/test_item_interactions_api.py`（单元）和 `tests/test_item_interactions_pg.py`（Postgres）——先读它们，它们就是可执行的规格 |

以下语义你必须建模正确，因为它们是**数据库层面强制**的，不只是写在文档里：

- `event_id` 是幂等键。重放同一个 id 会返回已存的那一行。
- `save` 和 `hide` 是**开关**：每个 (user, domain, item) 各自最多一条*生效*行，而且二者互斥——
  save 会取消 hide，hide 会取消 save。撤销是设置 `revoked_at`，不会硬删除。
  一个 partial unique index 保证了即使并发点击也成立。
- `positive`、`negative`、`consumed` 是**只追加的事件**。在"Read"上点两次就是两行、两个时间戳。
  这是故意的：你的 ranker 需要重复信号，所以加载历史时绝不要把它们合并。
- `positive`/`negative` API 接受，但**目前没有 chip**。不要假设真实数据里会看到它们；按现有的三个来设计。
- 每一行都保留一个有界的 `payload.item` 快照（`title`、`subtitle`、`source`、`url`）以及它出现时的
  `result_id`/`task_id`，因此你可以不重新调 provider 就重建离线数据集。provider 的 `raw` 块永远不会存进去。

空 history 仍然是必须支持的 cold-start 输入；identity 的警告也依然成立：`item_id` 就是
`generic_graph._item()` 分配的那个值，对 book 域来说它的稳定性取决于派生它的 provider id。
两个 id 指向同一个东西时如何合并，由你的 identity 章节决定——存储层不会替你做这件事。

## 完整运行时输出契约 — `RankerResultV1`

| 字段 | 类型与规则 |
|---|---|
| `schema_version` | 固定为 `ranker-result.v1` |
| `request_id` | 与输入 request ID 一致 |
| `ranked` | 有序 `{item_id, rank, score, score_components, reason_codes}[]` |
| `excluded` | `{item_id, reason_code}[]`，覆盖所有未排序候选 |
| `model_name`, `model_version`, `feature_version` | 冻结标识 |
| `warnings` | identity、missing-feature、cold-start、fallback code |
| `latency_ms` | ranker-only monotonic duration |

输出 ID 唯一且只来自 input。必需 components 为 `eligibility`、`query_content`、`preference_match`、`collaborative`、`popularity`、`diversity_penalty`。Reason allow-list 包括 `SUBJECT_MATCH`、`AUTHOR_MATCH`、`HISTORY_AFFINITY`、`COLD_BOOK_CONTENT`、`DIVERSIFIED_TOPIC`、`POPULAR_FALLBACK`、`EXCLUDED_AUTHOR`、`UNKNOWN_REQUIRED_FIELD`。用确定性 template 而不是 LLM 把正向 reason 写入现有 `why`。

## 图书 ID 与严格 API 接入

必须保留 provider ID 的语义，不能假装 edition 与 work 是同一实体。精确 edition matching 优先使用规范化 ISBN-13，其次 Open Library work/edition key 或稳定 Hardcover ID。只有 exact trusted identifier 才能跨 provider merge。有疑义记录保持分开并输出 identity warning。报告 field provenance 和 mapping coverage。

Ranker 插入 provider normalisation/deduplication 之后、现有 top-10/public projection 之前，只能重排/排除输入候选，并 join 回未改动 internal object。验证现有严格 `RecommendationItemAPI`；score 留在 server metadata/Debug Arena，只有确定性 `why` 进入 public response。

具体来说，这条接缝就是 `langgraph_metarec/graphs/generic_graph.py` 里的一行：

```python
state["items"] = _rank_items(items)[:10]
```

`_rank_items` 先用 `_same_recommendation` / `_merge_recommendation_items` 去重，
再按 `_item_score` 排序，而 `_item_score` 就是元组
`(rating, reviews_count, raw["popularity"], title)`。这个排序**就是** B0——
在想着超过它之前，先把它一模一样地复现出来。你的 ranker 替换的是排序，不是去重，
`[:10]` 这一刀仍然排在你后面。

注入方式建议直接用 graph 已有的机制：`GenericGraphAdapters` 就是目前传入
`tool_registry` 和 gather `reasoner` 的那个 dataclass，在它上面加一个可选的
`ranker` 字段，既能让 flag-off 路径保持逐字节一致，也能让你的测试不必 monkeypatch。
构造它的入口是 `run_generic_domain_graph`。

Feature flag `METAREC_BOOK_RANKER` 只接受 `legacy|domain_v1`，默认 `legacy`，非法启动值直接失败。Legacy 绕过 adapter 和 interaction read，并复现冻结 B0 fixture。Error、timeout、空输出、duplicate/unknown ID 回退原顺序。当前明确 author/language/year 排除或要求是 hard filter。Strict mode 下必需字段缺失时，以 `UNKNOWN_REQUIRED_FIELD` 排除，不能猜测。Profile/history 与 diversity 是 soft signal，不能恢复已排除 candidate。

## 交付物与工作量

1. **D0 — Interim Report。** 必修：追踪 router → book tool parameters → providers → normalisation/deduplication → generic rank → strict API/UI；复现 B0；审计 feedback 与 work/edition/ISBN identity；冻结 contracts、data split、diversity definition、leakage tests。BM25 baseline、identity adapter 或 ranker hook 是可选初步实现。
2. **D1 — Data/identity package。** 冻结有许可的 UCSD Book Graph genre subset、provider-style fixtures、data sheet、mappings 与 error sample。
3. **D2 — Baselines。** 复现 B0，仅在 development data 实现/调优 BM25、MostPopular、ItemKNN/EASE。
4. **D3 — M2 ranker。** Hybrid relevance、cold-book fallback、controlled diversification、校准 reasons 与 ablation。
5. **D4 — 接入。** Contracts、对已落地 item-interaction 接缝的读取 adapter、feature flag、strict projection、failure fallback、network-free tests。
6. **D5 — 评测。** 一条命令报告、relevance/diversity Pareto curve、逐 case 输出、user-bootstrap 置信区间（confidence interval）、slices、latency。

建议进度：S1 1–4 周系统/数据/ID，5–8 周 B0/B1，9–13 周 hybrid；S2 1–5 周 diversification/接入，6–10 周评测，11–13 周报告/demo。

## 评测接口

每条 `DomainEvalCaseV1` JSONL 包含 `case_id`、匿名 `user_key`、`cutoff_time`、`query`、`fused_preferences`、冻结 `candidates`、按时间 `history`、未来 `ground_truth_item_ids`、`strict_constraints`、`slice_labels`。Cutoff 前为输入，之后 interaction 为 target；记录共同 candidate pool 是否含 target。

```text
python -m eval.domain_ranker --domain book --fixture eval/book_v1.jsonl \
  --systems generic classical domain_v1 --out artifacts/book-eval
```

Locked test 前冻结 chronological 或 user-disjoint protocol；timestamp 可靠时优先 chronological。先单独报告 provider/corpus candidate recall，再报告 conditional Recall@10、NDCG@10、MRR@10。同时报告 intra-list topic diversity、catalogue/author coverage、novelty、mapping coverage、constraint violation、p50/p95 latency。对每个预声明 coefficient 绘制 accuracy-diversity 曲线。按 cold book、history length、popular/tail、genre、mapping failure、missing metadata 分片，并 bootstrap user 而非 row。

### 验收证据

- Feature-off 输出匹配 B0 和不变的 strict API；每个 output ID 属于 input，所有确定性测试 network-free。
- Hard-constraint violation 为零，缺失必需 metadata 遵守声明的 strict policy。
- Diversification 前的 M2 relevance 相对较强 B0/B1，其 user-bootstrap improvement 超过导师预先冻结的最小效果；5% NDCG@10 lift 是方向目标。
- Final diversity coefficient 只在 development data 选择；locked test 上需在冻结 relevance non-inferiority margin 内改善 intra-list diversity。即使假设失败，也报告完整 Pareto curve。
- 声明硬件、100 candidates 下 ranker-only p95 ≤25 ms；cold book 始终获得合法 content/popularity score。

## 数据与阅读材料

使用 [UCSD Book Graph](https://sites.google.com/eng.ucsd.edu/ucsdbookgraph/home) 中冻结、有文档的 genre subset，并遵守其发布的访问/license 条件。不得公开 MetaRec 用户 interactions。

共享推荐核心（四篇）：

1. Covington 等，**Deep Neural Networks for YouTube Recommendations**（RecSys 2016），[Google Research](https://research.google/pubs/deep-neural-networks-for-youtube-recommendations/)——candidate/ranker 边界。
2. Rendle 等，**BPR**（UAI 2009），[arXiv](https://arxiv.org/abs/1205.2618)——implicit-feedback ranking。
3. Steck，**Embarrassingly Shallow Autoencoders for Sparse Data**（WWW 2019），[arXiv](https://arxiv.org/abs/1905.03375)——强 sparse baseline。
4. Dacrema 等，**Are We Really Making Much Progress?**（RecSys 2019），[arXiv](https://arxiv.org/abs/1907.06902)——baseline 与 reproducibility 纪律。

图书领域（两篇）：

5. Ziegler 等，**Improving Recommendation Lists Through Topic Diversification**（WWW 2005），[DOI](https://doi.org/10.1145/1060745.1060754)——可控 relevance/diversity trade-off。
6. Wan 与 McAuley，**Item Recommendation on Monotonic Behavior Chains**（RecSys 2018），[作者 PDF](https://cseweb.ucsd.edu/~jmcauley/pdfs/recsys18b.pdf)——图书 interaction 结构与 UCSD data 背景。

## Coding Agent 与独立思考

Coding Agent 可实现 BM25、metric 和 adapter。答辩检查 edition/work identity、leakage、diversity 的含义、trade-off 选择、missing metadata policy，以及小幅 relevance gain 是否值得牺牲列表可用性。

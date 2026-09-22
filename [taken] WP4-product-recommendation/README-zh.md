# WP4 · 面向 MetaRec 的约束感知商品推荐

**简体中文** | [English](README.md)

> 遇到不熟悉的术语，请查阅[统一术语表](../README-zh.md#术语表)。

| | |
|---|---|
| **人数** | 1 人 |
| **难度** | 中等（●●●○○） |
| **Domain** | product |
| **核心证据** | Complex-query NDCG/Recall、零硬约束违反、head/tail coverage |

## 背景与为什么值得选择

商品推荐并不只是“买过这个的人也买”。“适合 Mac、低于 S$120、安静的机械键盘”同时包含用途、技术属性、品牌/型号语言和严格预算。热门商品可能完全错误，缺失或解析失败的价格也绝不能当作免费。

本项目让一名学生实际学习 information retrieval、implicit-feedback recommendation、schema/price normalisation、constraint-aware ranking 和稳健 API 接入。成果既有可测量研究，也有用户可见功能。核心可在 laptop 运行；大型 semantic encoder 只是比较性 stretch，并非依赖。

## 研究问题与范围

以 hard constraints 为先，再融合 complex-query text relevance、用户 affinity 与校准 popularity，能否比 generic ranker 更好地重排 MetaRec 现有 product candidates，同时不违反明确 budget、brand、category 或 model 要求？

项目不替换 Amazon/SerpAPI-style retrieval，不抓商品，不预测价格，不修改 routing/itinerary，也不生成无依据 product attribute。只排序冻结候选，并在现有 normalisation 后接入。离线研究只需一个冻结 Amazon Reviews 2023 category/subset。

## 现有实现策略与 baselines

保留当前 provider query、enrichment、normalisation、deduplication 与 generic ranking 作为 feature-off **B0**，不删除。

| 编号 | 系统 |
|---|---|
| **B0 — generic** | 在共同 candidate snapshot 上使用现有 generic score/order。 |
| **B1 — classical** | BM25/text relevance + 校准 popularity；只有冻结 subset 有足够 interaction 时才加入 ItemKNN/EASE 或 BPR。 |
| **M2 — constraint-aware hybrid** | 先 hard eligibility，再做 query/use-case 与 attribute relevance + 可用时认证用户 affinity + calibrated popularity/head-tail control。 |

比较 M2 components 和 text-only variant。Sparse user 回退 text/popularity。缺失 feature 保持 unknown，由声明的 constraint policy 处理，不能编码成数值零。

## 完整运行时输入契约

拒绝未知 top-level 字段。时间为 RFC 3339 UTC。`user_id` 从 authentication 派生，绝不接受 request JSON 中的 user ID。

### `RankerRequestV1`

| 字段 | 类型与规则 |
|---|---|
| `schema_version` | 固定为 `ranker-request.v1` |
| `request_id` | 推荐请求 correlation ID |
| `task_id` | 当前 MetaRec task ID |
| `domain` | 固定为 `product` |
| `query` | 当前商品请求原文 |
| `fused_preferences` | 类型化 use-case/category/brand/model 偏好和当前 hard constraints |
| `candidates` | 有界、已 normalise/deduplicate 的 `RecommendationItemInternal[]` |
| `interactions` | 按时间 `ItemInteractionV1[]`，可为空 |
| `top_k` | 有上限结果数 |
| `seed` | 随机组件与 tie-breaking 使用的整数 |

每个 `RecommendationItemInternal` 必须且只能包含 `id`、`domain`、`title`、`subtitle`、`description`、`image_url`、`url`、`rating`、`reviews_count`、`source`、`tags`、`why`、`gps_coordinates`、`raw`。可选缺失值为 null。已校验 `raw` 可提供 ASIN/provider ID、brand、model、category、attributes、price amount/currency、availability、provider popularity。未验证文本不能升级为 hard-filter field。

`RecommendationItemInternal` 只是本 proposal 给一个**已经存在**的形状起的名字，不要去代码里找这个类。它就是 `service.py` 里的 `RecommendationItem`，即 graph 内部传递的 item；对外那个更严格的是 `main.py` 里的 `RecommendationItemAPI`，字段完全一样**但没有 `raw`**。区分这两个名字很重要：`raw` 正是你的 provider 专有特征所在，也正是绝对不能流到客户端的东西。

### `ItemInteractionV1`

| 字段 | 类型与规则 |
|---|---|
| `event_id` | 唯一幂等 ID |
| `domain` | 固定为 `product` |
| `item_id` | 之前展示的 canonical ID |
| `action` | `save`、`hide`、`positive`、`negative` 或 `consumed` |
| `result_id` | 展示 item 的 result |
| `occurred_at` | 服务端记录时间 |

**这条接缝已经存在——你是消费它，不是去造它。** MetaRec 已经自带了 item 级交互的存储和 UI
，你 pin 的 commit 里就有。注册用户会在每张
generic 结果卡片下看到 **Save / Not interested / Purchased** 三个 chip，游客看不到。
不要再加第二个控件或第二张表，也不要把结果级的 `/api/feedback` 改名冒充 item feedback——它依然没有 item id。

它在哪、你调什么：

| 部分 | 位置 |
|---|---|
| 表与迁移 | `item_interactions`，`alembic/versions/20260821_0007_item_interactions.py` |
| 你的读取接缝 | `business_repositories.item_interaction_repository.list_for_user(user_id, domain="product")`——按时间排序，默认只返回生效行；`include_revoked=True` 拿完整审计轨迹 |
| 线上投影 | `business_models.to_interaction_v1(record)` 给出的正是上表的 `ItemInteractionV1` 形状，外加 `schema_version="item-interaction.v1"`；不含 `user_id` 也不含 payload，可以直接 dump 进你的 evaluator fixture |
| HTTP（UI 和冒烟测试用） | `POST/GET /api/item-interactions`、`DELETE /api/item-interactions/{event_id}`、`GET /api/item-interactions/options?domain=product` |
| UI 控件 | `MetaRec-ui/src/ui/ItemInteractionControls.tsx`，由 `Chat.tsx` 里的 `GenericItemsSection` 挂载 |
| 契约测试 | `tests/test_item_interactions_api.py`（单元）和 `tests/test_item_interactions_pg.py`（Postgres）——先读它们，它们就是可执行的规格 |

以下语义你必须建模正确，因为它们是**数据库层面强制**的，不只是写在文档里：

- `event_id` 是幂等键。重放同一个 id 会返回已存的那一行。
- `save` 和 `hide` 是**开关**：每个 (user, domain, item) 各自最多一条*生效*行，而且二者互斥——
  save 会取消 hide，hide 会取消 save。撤销是设置 `revoked_at`，不会硬删除。
  一个 partial unique index 保证了即使并发点击也成立。
- `positive`、`negative`、`consumed` 是**只追加的事件**。在"Purchased"上点两次就是两行、两个时间戳。
  这是故意的：你的 ranker 需要重复信号，所以加载历史时绝不要把它们合并。
- `positive`/`negative` API 接受，但**目前没有 chip**。不要假设真实数据里会看到它们；按现有的三个来设计。
- 每一行都保留一个有界的 `payload.item` 快照（`title`、`subtitle`、`source`、`url`）以及它出现时的
  `result_id`/`task_id`，因此你可以不重新调 provider 就重建离线数据集。provider 的 `raw` 块永远不会存进去。

空 history 仍然是必须支持的 cold-start 输入；identity 的警告也依然成立：`item_id` 就是
`generic_graph._item()` 分配的那个值，对 product 域来说它的稳定性取决于派生它的 provider id。
两个 id 指向同一个东西时如何合并，由你的 identity 章节决定——存储层不会替你做这件事。

## 完整运行时输出契约 — `RankerResultV1`

| 字段 | 类型与规则 |
|---|---|
| `schema_version` | 固定为 `ranker-result.v1` |
| `request_id` | 与输入 request ID 一致 |
| `ranked` | 有序 `{item_id, rank, score, score_components, reason_codes}[]` |
| `excluded` | `{item_id, reason_code}[]`，覆盖每个未排序候选 |
| `model_name`, `model_version`, `feature_version` | 冻结标识 |
| `warnings` | missing field/currency、mapping、cold-start、fallback code |
| `latency_ms` | ranker-only monotonic duration |

Ranked ID 唯一且属于 input。必需 components 为 `eligibility`、`text_relevance`、`attribute_match`、`collaborative`、`popularity`、`tail_adjustment`。Reason code allow-list 包括 `USE_CASE_MATCH`、`ATTRIBUTE_MATCH`、`HISTORY_AFFINITY`、`POPULAR_FALLBACK`、`OVER_BUDGET`、`WRONG_BRAND`、`WRONG_CATEGORY`、`WRONG_MODEL`、`UNKNOWN_PRICE_STRICT_MODE`。确定性 template 把正向 reason 写入现有 `why`，不得生成产品事实。

## 商品 ID、价格与严格 API 接入

优先 ASIN，其次稳定 provider product ID，最后才是保守规范化 `(brand, model)`；不能只按 title merge。价格是带 parser provenance 的 typed `(amount, currency)`。缺失或解析失败是 `unknown`，绝不是零。带 maximum budget 时，只有使用冻结 exchange-table version 才可比较不同 currency；否则 strict mode 明确排除并给出 reason code。Evaluator 使用一种声明 currency。

Adapter 插入 provider normalisation/deduplication 后、当前 top-10/public projection 前。只能重排或排除 input candidate，join 回未改 internal item，并验证现有严格 `RecommendationItemAPI`。Score/component 留在 server experiment metadata 或 Debug Arena，不增加 public field。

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

Feature flag `METAREC_PRODUCT_RANKER` 只接受 `legacy|domain_v1`，默认 `legacy`，非法启动值直接失败。Legacy 绕过 ranker 和 interaction access，精确复现冻结 B0 fixture。Error、timeout、空输出、duplicate 或 unknown ID 回退原顺序。当前 budget、required/excluded brand、category 和 model 都是 scoring 前 hard eligibility；profile/history 不能覆盖。

## 交付物与工作量

1. **D0 — Interim Report。** 必修：追踪 router → product tool parameters → providers/enrichment → normalisation/deduplication → generic rank → strict API/UI；复现 B0；审计 item feedback、ID、price 与 missing fields；冻结 contracts、dataset/category、split、constraint fixtures。BM25 baseline、price parser 或 adapter fixture 是可选初步工作。
2. **D1 — Data/features。** 冻结有许可的 Amazon Reviews 2023 category subset 与 provider-style candidates；提供 data sheet、ID/price parser、missingness report、leakage-safe split。
3. **D2 — Baselines。** 复现 B0，仅在 development data 调优 text/popularity 与一个可行 collaborative baseline。
4. **D3 — M2 ranker。** Hard constraint engine、complex-query/attribute features、hybrid score、cold fallback、reason codes 和 ablation。
5. **D4 — 接入。** Contracts、对已落地 item-interaction 接缝的读取 adapter、feature flag、strict projection、fallback、network-free tests。
6. **D5 — 评测。** 一条命令报告、逐 case artifact、user-bootstrap 置信区间（confidence interval）、keyword/complex 与 head/tail slice、latency、live smoke。

建议进度：S1 1–4 周系统/数据审计，5–8 周 B0/B1，9–13 周 M2；S2 1–5 周接入/constraint fixtures，6–10 周评测，11–13 周报告。

## 评测接口

每条 `DomainEvalCaseV1` JSONL 包含 `case_id`、匿名 `user_key`、`cutoff_time`、`query`、`fused_preferences`、冻结 `candidates`、按时间 `history`、未来 `ground_truth_item_ids`、机器可检查 `strict_constraints` 与 `slice_labels`。Candidate feature 带 provenance 和 missingness，并记录 target 是否已召回。

```text
python -m eval.domain_ranker --domain product --fixture eval/product_v1.jsonl \
  --systems generic classical domain_v1 --out artifacts/product-eval
```

在一个声明 category/subset 内使用 chronological split。单独报告 provider candidate recall，在共同 eligible pool 上报告 conditional Recall@10、NDCG@10、MRR@10。另报告 hard-constraint violation count/rate、catalogue coverage、head/tail exposure、popularity、mapping/price-parse coverage、p50/p95 latency。按 complex/keyword query、cold/warm user、head/tail target、budget/brand/model constraint、missing price 分片。Bootstrap users；locked result 由 fixture/provider snapshot 决定，不由 live SerpAPI availability 决定。

### 验收证据

- Feature-off 输出精确匹配 B0 strict API fixture；每个 ranked/excluded ID 来自 input，测试无需联网。
- 标注 constraint corpus 中 hard budget/brand/category/model violation 为零；unknown price/currency 始终遵守声明 strict policy。
- M2 conditional NDCG@10 相对较强 B0/B1 的 user-bootstrap improvement 超过导师预先冻结最小效果；5% relative lift 是方向目标。
- M2 在 complex-query slice 上提升，或在预先冻结 margin 内 non-inferior；必须报告 head/tail exposure，不能只看 aggregate accuracy。
- 声明硬件、100 candidates 下 ranker-only p95 ≤25 ms；cold/sparse history 始终返回合法 text/popularity fallback。

## 数据与阅读材料

从 **Amazon Reviews 2023/BLaIR** 选择一个冻结、有文档的 category/subset，并遵守其发布的访问/license 条件。保存 checksum 与精确 processing script；绝不发布 MetaRec user interaction data。

共享推荐核心（四篇）：

1. Covington 等，**Deep Neural Networks for YouTube Recommendations**（RecSys 2016），[Google Research](https://research.google/pubs/deep-neural-networks-for-youtube-recommendations/)——candidate generation 与 ranking。
2. Rendle 等，**BPR**（UAI 2009），[arXiv](https://arxiv.org/abs/1205.2618)——pairwise implicit-feedback ranking。
3. Steck，**Embarrassingly Shallow Autoencoders for Sparse Data**（WWW 2019），[arXiv](https://arxiv.org/abs/1905.03375)——强 sparse baseline。
4. Dacrema 等，**Are We Really Making Much Progress?**（RecSys 2019），[arXiv](https://arxiv.org/abs/1907.06902)——可复现比较纪律。

商品领域（一篇）：

5. Hou 等，**Bridging Language and Items for Retrieval and Recommendation: Benchmarking LLMs as Semantic Encoders**（ACL 2026），[ACL Anthology](https://aclanthology.org/2026.acl-long.147/)——Amazon Reviews 2023、sequential/collaborative/product-search tasks 与 complex-query evaluation。预训练 BLaIR encoder 是可选比较，不是必做。

## Coding Agent 与独立思考

Coding Agent 可构建 parser、BM25 和 metric pipeline。答辩检查为何某约束是 hard、unknown price/currency 的处理、ID 与 temporal leakage、retrieval ceiling、popularity bias，以及 explanation 是否确实基于 candidate 字段。

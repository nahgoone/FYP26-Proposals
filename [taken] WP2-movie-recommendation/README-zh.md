# WP2 · 面向 MetaRec 的冷启动 Hybrid 电影推荐

**简体中文** | [English](README.md)

> 遇到不熟悉的术语，请查阅[统一术语表](../README-zh.md#术语表)。

| | |
|---|---|
| **人数** | 1 人 |
| **难度** | 中等（●●●○○） |
| **Domain** | 当前 movie 链路返回的电影与电视剧候选 |
| **核心证据** | 按时间 NDCG/Recall、冷用户/冷物品切片、硬约束正确性 |

## 背景与为什么值得选择

电影推荐是传统推荐系统与对话式界面的理想交叉点。Collaborative signal 能发现 query 没有明说的模式，而 genre、cast、director 和 synopsis 在新用户或新影片场景仍然有效。真实系统需要两者结合，并且即使历史显示用户爱看恐怖片，也必须尊重“不要恐怖片”这样的当前明确要求。

这个单人 FYP 训练 implicit-feedback modelling、cold-start、dataset/entity mapping、离线实验规范和安全发布。最终既有真实 hybrid ranker，也有对简单强 baseline 的诚实比较，而不是无法接入产品的 notebook。

## 研究问题与范围

Collaborative/content hybrid 能否比 MetaRec generic ranker 更好地重排现有 movie candidate pool，同时保持当前 query 的明确约束和有效 cold-start 行为？

Ranker 只消费当前 TMDB 链路已返回的候选；不替换召回，不修改 router 或 itinerary，不使用私有 MetaRec history 训练，也不能把 MovieLens user vector 当成真实 MetaRec 用户。LightGCN 是有评测的 stretch；可复现的 EASE/ItemKNN + content hybrid 已足以完成核心项目。

## 现有实现策略与 baselines

保留当前 provider、normalisation、deduplication 和 generic rank 作为 **B0**，不删除。

| 编号 | 系统 |
|---|---|
| **B0 — generic** | 在冻结候选上使用当前 rating/review/popularity/title 顺序。 |
| **B1 — classical** | MostPopular 与 ItemKNN/EASE 中在 development users 上较强者。 |
| **M2 — hybrid** | ID/history 可用时使用 collaborative score，并融合 query/profile 对 genre、cast、director、media type 的匹配、校准 popularity 和明确 cold-start fallback。 |

所有系统接收相同 candidates 和 hard filters。需要报告 collaborative、content 与 popularity 消融；sparse user、MovieLens 中没有的 TV item、无法映射 ID 都必须得到合法 content/popularity fallback。

## 完整运行时输入契约

拒绝未知 top-level 字段，时间使用 RFC 3339 UTC。服务端从 authentication 派生 `user_id`，这些对象绝不接收 user ID。

### `RankerRequestV1`

| 字段 | 类型与规则 |
|---|---|
| `schema_version` | 固定为 `ranker-request.v1` |
| `request_id` | 推荐请求 correlation ID |
| `task_id` | 当前 MetaRec task ID |
| `domain` | 固定为 `movie` |
| `query` | 当前请求原文 |
| `fused_preferences` | 类型化 movie preferences，包括当前 genre/media/rating 约束 |
| `candidates` | 有界、已 normalise/deduplicate 的 `RecommendationItemInternal[]` |
| `interactions` | 按时间排列的 `ItemInteractionV1[]`，可为空 |
| `top_k` | 有上限的结果数 |
| `seed` | 所有随机组件使用的整数 |

每个 `RecommendationItemInternal` 必须且只能包含 `id`、`domain`、`title`、`subtitle`、`description`、`image_url`、`url`、`rating`、`reviews_count`、`source`、`tags`、`why`、`gps_coordinates`、`raw`。缺失可选值为 null。经校验的 `raw` 可提供 TMDB ID、media type、genres、cast、director、vote count 和 provider popularity，ranker 不能编造。

`RecommendationItemInternal` 只是本 proposal 给一个**已经存在**的形状起的名字，不要去代码里找这个类。它就是 `service.py` 里的 `RecommendationItem`，即 graph 内部传递的 item；对外那个更严格的是 `main.py` 里的 `RecommendationItemAPI`，字段完全一样**但没有 `raw`**。区分这两个名字很重要：`raw` 正是你的 provider 专有特征所在，也正是绝对不能流到客户端的东西。

### `ItemInteractionV1`

| 字段 | 类型与规则 |
|---|---|
| `event_id` | 唯一幂等 ID |
| `domain` | 固定为 `movie` |
| `item_id` | 之前结果中展示过的 canonical item ID |
| `action` | `save`、`hide`、`positive`、`negative` 或 `consumed` |
| `result_id` | item 所在 result |
| `occurred_at` | 服务端记录时间 |

**这条接缝已经存在——你是消费它，不是去造它。** MetaRec 已经自带了 item 级交互的存储和 UI
，你 pin 的 commit 里就有。注册用户会在每张
generic 结果卡片下看到 **Save / Not interested / Watched** 三个 chip，游客看不到。
不要再加第二个控件或第二张表，也不要把结果级的 `/api/feedback` 改名冒充 item feedback——它依然没有 item id。

它在哪、你调什么：

| 部分 | 位置 |
|---|---|
| 表与迁移 | `item_interactions`，`alembic/versions/20260821_0007_item_interactions.py` |
| 你的读取接缝 | `business_repositories.item_interaction_repository.list_for_user(user_id, domain="movie")`——按时间排序，默认只返回生效行；`include_revoked=True` 拿完整审计轨迹 |
| 线上投影 | `business_models.to_interaction_v1(record)` 给出的正是上表的 `ItemInteractionV1` 形状，外加 `schema_version="item-interaction.v1"`；不含 `user_id` 也不含 payload，可以直接 dump 进你的 evaluator fixture |
| HTTP（UI 和冒烟测试用） | `POST/GET /api/item-interactions`、`DELETE /api/item-interactions/{event_id}`、`GET /api/item-interactions/options?domain=movie` |
| UI 控件 | `MetaRec-ui/src/ui/ItemInteractionControls.tsx`，由 `Chat.tsx` 里的 `GenericItemsSection` 挂载 |
| 契约测试 | `tests/test_item_interactions_api.py`（单元）和 `tests/test_item_interactions_pg.py`（Postgres）——先读它们，它们就是可执行的规格 |

以下语义你必须建模正确，因为它们是**数据库层面强制**的，不只是写在文档里：

- `event_id` 是幂等键。重放同一个 id 会返回已存的那一行。
- `save` 和 `hide` 是**开关**：每个 (user, domain, item) 各自最多一条*生效*行，而且二者互斥——
  save 会取消 hide，hide 会取消 save。撤销是设置 `revoked_at`，不会硬删除。
  一个 partial unique index 保证了即使并发点击也成立。
- `positive`、`negative`、`consumed` 是**只追加的事件**。在"Watched"上点两次就是两行、两个时间戳。
  这是故意的：你的 ranker 需要重复信号，所以加载历史时绝不要把它们合并。
- `positive`/`negative` API 接受，但**目前没有 chip**。不要假设真实数据里会看到它们；按现有的三个来设计。
- 每一行都保留一个有界的 `payload.item` 快照（`title`、`subtitle`、`source`、`url`）以及它出现时的
  `result_id`/`task_id`，因此你可以不重新调 provider 就重建离线数据集。provider 的 `raw` 块永远不会存进去。

空 history 仍然是必须支持的 cold-start 输入；identity 的警告也依然成立：`item_id` 就是
`generic_graph._item()` 分配的那个值，对 movie 域来说它的稳定性取决于派生它的 provider id。
两个 id 指向同一个东西时如何合并，由你的 identity 章节决定——存储层不会替你做这件事。

## 完整运行时输出契约 — `RankerResultV1`

| 字段 | 类型与规则 |
|---|---|
| `schema_version` | 固定为 `ranker-result.v1` |
| `request_id` | 与输入 request ID 一致 |
| `ranked` | 有序 `{item_id, rank, score, score_components, reason_codes}[]` |
| `excluded` | `{item_id, reason_code}[]`，覆盖每个未排序候选 |
| `model_name`, `model_version`, `feature_version` | 冻结标识 |
| `warnings` | 仅 mapping、cold-start、fallback code |
| `latency_ms` | ranker-only monotonic duration |

输出 ID 不得越出输入或重复。必需 components 为 `eligibility`、`collaborative`、`content`、`query_match`、`popularity`、`cold_start`，需记录 scale 与 weight。Allowed reasons 包括 `HISTORY_AFFINITY`、`GENRE_MATCH`、`CAST_OR_DIRECTOR_MATCH`、`COLD_START_CONTENT`、`POPULAR_FALLBACK`、`EXCLUDED_GENRE`、`BELOW_MIN_RATING`。确定性 template 将正向 code 映射到现有 `why`。

## 实体映射与严格 API 接入

使用对应 release 的 `links.csv` 把 MovieLens `movieId` 映射到 TMDB。版本化 mapping 并报告 missing/one-to-many case。没有有效 MovieLens link 的 TMDB TV candidate 仍使用 content/popularity，带 `COLLABORATIVE_UNAVAILABLE`；除非有经过审核的置信阈值和错误样本，否则不得使用 title/year 模糊连接。Offline MovieLens user factor 只用于公开 benchmark 的训练评测。在线 MetaRec 用户只能用该认证用户自己的 `ItemInteractionV1` fold-in。

Ranker 插入 normalisation/deduplication 之后、现有 top-10/public projection 之前，只能重排或排除候选。按 ID join 回原 internal object，再通过不变的严格 `RecommendationItemAPI`。Score 只在服务端 metadata/Debug Arena；仅确定性 `why` 使用现有 public field。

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

Feature flag `METAREC_MOVIE_RANKER` 只有 `legacy|domain_v1`，默认 `legacy`，非法启动配置直接失败。Legacy 绕过 ranking 和 interaction access，并复现冻结 B0。Error、timeout、空结果、duplicate 或 unknown ID 回退原顺序。当前明确 `exclude_genres`、media type 和 `min_rating` 是 scoring 前 hard filter；profile/history 永远只是 soft signal。

## 交付物与工作量

1. **D0 — Interim Report。** 必修系统理解：追踪 router → movie tool parameters → TMDB/provider → normalisation/dedup → generic rank → strict API/UI；复现 B0；审计 feedback、candidate features 和 IDs；冻结 contracts、split、mapping 与 leakage tests。Baseline、mapping script 或 adapter fixture 是可选初步实现。
2. **D1 — Data 与 mapping。** 冻结一个官方 MovieLens release/subset 和 TMDB links，提供 data sheet、mapping coverage/error sample、temporal folds。
3. **D2 — 强 baselines。** MostPopular + ItemKNN/EASE，仅在 development data 调参并保存可复现 artifact。
4. **D3 — Hybrid M2。** Content/collaborative fusion、cold-start fallback、校准 score/reason 与 component ablation。
5. **D4 — 接入。** Runtime contracts、对已落地 item-interaction 接缝的读取 adapter、feature flag、strict API projection、隐私隔离与 network-free contract tests。
6. **D5 — 评测。** 一条命令 ranking report、逐 case artifact、置信区间（confidence interval）、error slices、latency 与 opt-in live smoke。

建议进度：S1 1–4 周系统/数据，5–8 周 B0/B1，9–13 周 M2；S2 1–5 周接入，6–10 周 locked evaluation，11–13 周报告/demo。

## 评测接口

每条 `DomainEvalCaseV1` JSONL 包含 `case_id`、匿名 `user_key`、`cutoff_time`、`query`、`fused_preferences`、冻结 `candidates`、按时间 `history`、未来 `ground_truth_item_ids`、`strict_constraints`、`slice_labels`。History 必须早于 cutoff，target 晚于 cutoff，并标记 candidate pool 是否包含 target。

```text
python -m eval.domain_ranker --domain movie --fixture eval/movie_v1.jsonl \
  --systems generic classical domain_v1 --out artifacts/movie-eval
```

对每个 user 使用 chronological leave-last-out（或 leave-last-two-out）。单独报告 provider candidate recall；只有 target 在共同 pool 内时才计算 conditional Recall@10、NDCG@10、MRR@10。同时报告 catalogue coverage、popularity bias、mapping coverage、hard-constraint violation、p50/p95 latency。按 cold/warm user、cold/warm item、head/tail、movie/TV、history length、mapping availability 分片，并 bootstrap whole users。

### 验收证据

- Feature-off 输出与冻结 B0 相同，通过现有 strict API fixture；每个 output ID 都属于 input。
- 确定性测试中 genre/media/rating hard violation 为零；cold/unmapped case 无需联网也返回合法结果。
- Conditional M2 NDCG@10 相对较强 B0/B1 的 user-bootstrap improvement 超过预先冻结最小效果；5% relative lift 为方向目标。
- 在 cold-user slice 上，M2 在导师冻结 margin 内 non-inferior，并单独报告 provider-recall ceiling，不把 retrieval miss 归功或归咎于 ranker。
- 声明硬件、100 candidates 下 ranker-only p95 ≤20 ms。

## 数据与阅读材料

使用冻结的官方 [MovieLens dataset](https://grouplens.org/datasets/movielens/) release 与 `links.csv`，记录 license 和 checksum。公开 benchmark rating 绝不进入 MetaRec 用户的在线 profile。

共享推荐核心（四篇）：

1. Covington 等，**Deep Neural Networks for YouTube Recommendations**（RecSys 2016），[Google Research](https://research.google/pubs/deep-neural-networks-for-youtube-recommendations/)——retrieval/ranking 分离。
2. Rendle 等，**BPR**（UAI 2009），[arXiv](https://arxiv.org/abs/1205.2618)——implicit pairwise ranking。
3. Steck，**Embarrassingly Shallow Autoencoders for Sparse Data**（WWW 2019），[arXiv](https://arxiv.org/abs/1905.03375)——强 sparse baseline。
4. Dacrema 等，**Are We Really Making Much Progress?**（RecSys 2019），[arXiv](https://arxiv.org/abs/1907.06902)——可复现比较。

电影领域（两篇）：

5. Harper 与 Konstan，**The MovieLens Datasets: History and Context**（TIIS 2015），[DOI](https://doi.org/10.1145/2827872)——MovieLens 的来源、演化与正确解释。
6. He 等，**LightGCN**（SIGIR 2020），[arXiv](https://arxiv.org/abs/2002.02126)——可选 collaborative stretch，并保留清晰 classical comparator。

## Coding Agent 与独立思考

Coding Agent 可生成 loader、recommender 和测试。答辩重点是 mapping error、cold-start 假设、temporal leakage、candidate-recall ceiling、约束优先级，以及 hybrid 是否真正优于调好的 shallow baseline。

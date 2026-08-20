# D2 · 面向 MetaRec 的冷启动 Hybrid 电影推荐

**简体中文** | [English](README.md)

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

## 旧实现策略与 baselines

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

### `ItemInteractionV1`

| 字段 | 类型与规则 |
|---|---|
| `event_id` | 唯一幂等 ID |
| `domain` | 固定为 `movie` |
| `item_id` | 之前结果中展示过的 canonical item ID |
| `action` | `save`、`hide`、`positive`、`negative` 或 `consumed` |
| `result_id` | item 所在 result |
| `occurred_at` | 服务端记录时间 |

新增 item-level **Save / Not interested / Watched** 控件和 repository，或使用导师提供的等价 seam。不能重新解释现有 result-level `/api/feedback`。重复 event 幂等，空 interaction list 是必测 cold-start。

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

使用对应 release 的 `links.csv` 把 MovieLens `movieId` 映射到 TMDB。版本化 mapping 并报告 missing/one-to-many case。没有有效 MovieLens link 的 TMDB TV candidate 仍使用 content/popularity，带 `COLLABORATIVE_UNAVAILABLE`；未经审核的 title/year 模糊连接不可使用。Offline MovieLens user factor 只用于公开 benchmark 的训练评测。在线 MetaRec 用户只能用该认证用户自己的 `ItemInteractionV1` fold-in。

Ranker 插入 normalisation/deduplication 之后、现有 top-10/public projection 之前，只能重排或排除候选。按 ID join 回原 internal object，再通过不变的严格 `RecommendationItemAPI`。Score 只在服务端 metadata/Debug Arena；仅确定性 `why` 使用现有 public field。

Feature flag `METAREC_MOVIE_RANKER` 只有 `legacy|domain_v1`，默认 `legacy`，非法启动配置直接失败。Legacy 绕过 ranking 和 interaction access，并复现冻结 B0。Error、timeout、空结果、duplicate 或 unknown ID 回退原顺序。当前明确 `exclude_genres`、media type 和 `min_rating` 是 scoring 前 hard filter；profile/history 永远只是 soft signal。

## 交付物与工作量

1. **D0 — Interim Report。** 必修系统理解：追踪 router → movie tool parameters → TMDB/provider → normalisation/dedup → generic rank → strict API/UI；复现 B0；审计 feedback、candidate features 和 IDs；冻结 contracts、split、mapping 与 leakage tests。Baseline、mapping script 或 adapter fixture 是可选初步实现。
2. **D1 — Data 与 mapping。** 冻结一个官方 MovieLens release/subset 和 TMDB links，提供 data sheet、mapping coverage/error sample、temporal folds。
3. **D2 — 强 baselines。** MostPopular + ItemKNN/EASE，仅在 development data 调参并保存可复现 artifact。
4. **D3 — Hybrid M2。** Content/collaborative fusion、cold-start fallback、校准 score/reason 与 component ablation。
5. **D4 — 接入。** Runtime contracts、item feedback seam、feature flag、strict API projection、隐私隔离与 network-free contract tests。
6. **D5 — 评测。** 一条命令 ranking report、逐 case artifact、CI、error slices、latency 与 opt-in live smoke。

建议进度：S1 1–4 周系统/数据，5–8 周 B0/B1，9–13 周 M2；S2 1–5 周接入，6–10 周 locked evaluation，11–13 周报告/demo。

## 本科生可直接理解的评测接口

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

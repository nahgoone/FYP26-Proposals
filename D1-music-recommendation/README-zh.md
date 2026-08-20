# D1 · 面向 MetaRec 的长短期音乐推荐

**简体中文** | [English](README.md)

| | |
|---|---|
| **人数** | 1 人 |
| **难度** | 中等（●●●○○） |
| **Domain** | music |
| **核心证据** | 时序 next-item 排序、长短期消融、novelty 与 coverage |

## 背景与为什么值得选择

音乐偏好同时存在两种时间尺度：用户可能长期喜欢爵士乐，却正在短期探索一位新歌手，或今天只想听节奏强烈的歌曲。通用 popularity 排序无法同时表达这两种信号。本项目让一名学生在真实 Agent 系统中完成端到端推荐实验，同时把机器学习范围控制在本科 FYP 可完成的程度。

学生会学习 implicit feedback、sequential evaluation、实体 ID 对齐、特征工程、排序指标与安全发布。成果既有可复现的离线研究，也有可见的产品接入；核心结果不依赖大语言模型或大型 GPU。

## 研究问题与范围

一个结合近期收听意图与长期品味、且可解释的 hybrid ranker，能否比 MetaRec 当前 generic ranker 和强 classical baseline 更好地重排已召回音乐候选？

系统只排序现有音乐 provider 已经返回的候选。它不训练生成式音乐模型、不抓取新 catalogue、不修改 domain routing 或 itinerary，也不能把公开数据集用户冒充 MetaRec 用户。小型 SASRec 实验是 stretch；确定性的长短期 hybrid 是必做方法。

## 旧实现策略与 baselines

保留现有 music provider、normalisation、deduplication 与 generic ranking 作为冻结 baseline，不删除。

| 编号 | 系统 |
|---|---|
| **B0 — generic** | 当前 MetaRec 候选链路与 generic score/order，完全不改动。 |
| **B1 — classical** | MostPopular 加 ItemKNN 或一阶 item/artist transition，在 development data 上选择。 |
| **M2 — domain hybrid** | 带 recency 的短期 transition/artist intent + 长期 artist/genre affinity + query match + 校准 popularity。 |

所有系统接收相同冻结候选。需要分别报告各分量和组合结果。历史稀疏或无法映射时必须走声明好的 B1/B0 fallback，不能让请求失败。

## 完整运行时输入契约

拒绝未知 top-level 字段。时间使用 RFC 3339 UTC。`user_id` 只能来自认证后的 server context，本契约绝不接收 user ID。

### `RankerRequestV1`

| 字段 | 类型与规则 |
|---|---|
| `schema_version` | 固定为 `ranker-request.v1` |
| `request_id` | 推荐请求 correlation ID |
| `task_id` | 当前 MetaRec task ID |
| `domain` | 固定为 `music` |
| `query` | 用户本次 query，不得静默改写 |
| `fused_preferences` | 经现有 profile/current-turn 融合后的类型化 music preferences |
| `candidates` | 有界、已 normalise 和 deduplicate 的 `RecommendationItemInternal[]` |
| `interactions` | 按时间排序的 `ItemInteractionV1[]`，可为空 |
| `top_k` | 所需结果数，不超过候选数 |
| `seed` | 所有随机组件共用的整数 |

每个 `RecommendationItemInternal` 必须且只能具有这些共享字段：`id`、`domain`、`title`、`subtitle`、`description`、`image_url`、`url`、`rating`、`reviews_count`、`source`、`tags`、`why`、`gps_coordinates`、`raw`。可选值缺失时为 null，不能编造。MusicBrainz recording/artist ID 等领域字段只能从已校验的 `raw` 读取。

### `ItemInteractionV1`

| 字段 | 类型与规则 |
|---|---|
| `event_id` | 唯一幂等 ID |
| `domain` | 固定为 `music` |
| `item_id` | 之前某个结果中出现的 canonical item ID |
| `action` | `save`、`hide`、`positive`、`negative` 或 `consumed` |
| `result_id` | 展示该 item 的 result |
| `occurred_at` | 服务端记录时间 |

项目需要新增 additive 的 item-level **Save / Not interested / Played** 控件和 repository，或使用导师提供的等价 seam。现有 result-level `/api/feedback` 不能改名冒充 item feedback。重复 `event_id` 必须幂等；空 history 是必须支持的 cold-start 输入。

## 完整运行时输出契约 — `RankerResultV1`

| 字段 | 类型与规则 |
|---|---|
| `schema_version` | 固定为 `ranker-result.v1` |
| `request_id` | 与输入 request ID 完全一致 |
| `ranked` | 有序 `{item_id, rank, score, score_components, reason_codes}[]` |
| `excluded` | `{item_id, reason_code}[]`；所有未进入 ranked 的输入候选都须有记录 |
| `model_name`, `model_version`, `feature_version` | 冻结的可复现标识 |
| `warnings` | mapping、稀疏历史和 fallback code，不含秘密自由文本 |
| `latency_ms` | 仅 ranker 的 monotonic duration |

`ranked` 只能引用输入候选，且不能有重复 ID。必需 score components 为 `short_term`、`long_term`、`query_match`、`popularity`，权重和归一化均需版本化。Reason code 只能来自小型 allow-list，例如 `RECENT_ARTIST`、`LONG_TERM_GENRE`、`QUERY_MATCH`、`POPULAR_FALLBACK`、`UNSEEN_ARTIST`。系统根据 code 确定性生成 `why`，模型不得编造解释。

## ID 与严格 API 接入

优先使用 MusicBrainz recording ID，其次稳定 provider ID，最后才是保守规范化的 `(artist, title)`。有歧义的记录保持分离。报告 mapping coverage 和 `IDENTITY_UNMAPPED`，不能只按 title 合并。

Adapter 必须接在 **provider normalisation/deduplication 之后、现有 top-10/public-result projection 之前**。它只能重排或排除输入候选，不能创建 item 或改变 provider 事实。按 ranked ID join 回原 internal object，再通过当前严格 `RecommendationItemAPI` 校验。Score/component 只保留为服务端实验 metadata 或显示于 Debug Arena，不增加 public field；只有现有 `why` 可接收确定性解释。

Feature flag `METAREC_MUSIC_RANKER` 只有 `legacy` 与 `domain_v1`。缺省为 `legacy`，非法配置在启动时失败。`legacy` 绕过 adapter 和 interaction read，必须匹配冻结 B0 response fixture。运行错误、超时、空输出或未知 ranked ID 都回退到原候选顺序并带 warning。本次 query 的明确 constraint 是 hard filter，永远高于 profile/history。

## 交付物与工作量

1. **D0 — Interim Report。** 必修：追踪 router → music tool parameters → provider → normalisation/deduplication → generic ranker → strict API/UI；复现 B0；审计 feedback 与 item identity；冻结 schema、dataset、temporal split 和 leakage tests。ItemKNN baseline、adapter fixture 或初步 hook 为可选实现。
2. **D1 — Dataset 与 ID adapter。** 制作有许可、版本化的小型 ListenBrainz sample、mapping report、data sheet 和确定性 split。
3. **D2 — Baselines。** 在 snapshot 上复现 B0，实现 B1，记录 tuned hyperparameters、popularity 与 item coverage。
4. **D3 — Hybrid ranker。** 实现 M2、fallback、score/reason provenance，以及短期/长期 signal 消融。
5. **D4 — 运行时接入。** 契约、item interaction seam、feature flag、strict response projection 和 network-free contract tests。
6. **D5 — 评测。** 一条命令生成 offline report、逐 case artifact、不确定性、slice、latency 与 opt-in live smoke test。

建议进度：第一学期 1–4 周理解系统/数据，5–8 周 B0/B1，9–13 周 M2 prototype；第二学期 1–5 周接入，6–10 周 locked evaluation，11–13 周报告与 demo。

## 本科生可直接理解的评测接口

每条 `DomainEvalCaseV1` JSONL 记录包含 `case_id`、匿名 `user_key`、`cutoff_time`、`query`、`fused_preferences`、冻结 `candidates`、按时间排列的 `history`、一个或多个未来 `ground_truth_item_ids`、`strict_constraints` 和 `slice_labels`。Evaluator 必须断言所有 history event 早于 cutoff、所有 target 晚于 cutoff。

```text
python -m eval.domain_ranker --domain music --fixture eval/music_v1.jsonl \
  --systems generic classical domain_v1 --out artifacts/music-eval
```

采用严格 temporal next-item protocol，只在 cutoff 前事件上训练。报告 Recall@10、NDCG@10、MRR@10、catalogue coverage、artist coverage、novelty/popularity bias、mapping coverage 与 p50/p95 latency。按 history length、head/tail target、new/known artist、query type 和 cold start 分片。Bootstrap 以 user 为单位，不以 row 为单位。Live provider 只用于 smoke test；locked comparison 使用相同 snapshot。

### 验收证据

- Feature-off 的 B0 response 和当前 strict API fixture 完全不变。
- ranked/excluded ID 不越出输入，无 current hard constraint violation，所有确定性测试无需联网。
- M2 的 NDCG@10 相对 B0 与所选 B1 中较强者，其 user-bootstrap improvement 超过导师预先冻结的最小效果；5% relative lift 只是方向性目标。
- 长短期消融能解释声明的 history 与 new-artist slice 上的提升；不能用单一 accuracy 隐藏 coverage 和 novelty。
- 在声明硬件和 100 candidates 条件下 ranker-only p95 ≤20 ms；cold/sparse history 始终返回合法 fallback。

## 数据与阅读材料

使用官方 [ListenBrainz data dumps](https://listenbrainz.org/data/) 中冻结、记录清楚的小型 subset（选择时为 CC0），保存 license snapshot，绝不发布 MetaRec user event。LFM-1b 可用于理解设计，但其原始公开下载已不再普遍可用，因此不作为必需数据。

共享推荐核心（四篇）：

1. Covington 等，**Deep Neural Networks for YouTube Recommendations**（RecSys 2016），[Google Research](https://research.google/pubs/deep-neural-networks-for-youtube-recommendations/)——candidate generation 与 ranking 的区别。
2. Rendle 等，**BPR: Bayesian Personalized Ranking from Implicit Feedback**（UAI 2009），[arXiv](https://arxiv.org/abs/1205.2618)——pairwise implicit-feedback objective。
3. Steck，**Embarrassingly Shallow Autoencoders for Sparse Data**（WWW 2019），[arXiv](https://arxiv.org/abs/1905.03375)——本科生可实现的强 sparse baseline。
4. Dacrema 等，**Are We Really Making Much Progress?**（RecSys 2019），[arXiv](https://arxiv.org/abs/1907.06902)——可复现 baseline 纪律。

音乐领域（两篇）：

5. Kang 与 McAuley，**Self-Attentive Sequential Recommendation**（ICDM 2018），[arXiv](https://arxiv.org/abs/1808.09781)——可选 sequence-model stretch 与 temporal protocol。
6. Schedl，**The LFM-1b Dataset for Music Retrieval and Recommendation**（ICMR 2016），[作者 PDF](https://www.cp.jku.at/people/schedl/Research/Publications/pdf/schedl_icmr_2016.pdf)——音乐事件表达与评测陷阱，不是必需数据。

## Coding Agent 与独立思考

Coding Agent 可以搭 loader、metric 和 adapter。答辩会检查 temporal leakage、长短期定义、ID 对齐错误、fallback，以及结论是否真正由证据支持，而不是只引用流行模型名。

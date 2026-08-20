# D4 · 面向 MetaRec 的约束感知商品推荐

**简体中文** | [English](README.md)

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

## 旧实现策略与 baselines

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

### `ItemInteractionV1`

| 字段 | 类型与规则 |
|---|---|
| `event_id` | 唯一幂等 ID |
| `domain` | 固定为 `product` |
| `item_id` | 之前展示的 canonical ID |
| `action` | `save`、`hide`、`positive`、`negative` 或 `consumed` |
| `result_id` | 展示 item 的 result |
| `occurred_at` | 服务端记录时间 |

新增 item-level **Save / Not interested / Purchased or used** 控件与 repository，或使用导师提供的等价 seam。现有 result-level `/api/feedback` 仍然独立。重复 event 幂等；空 history 是合法 cold-start 请求。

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

优先 ASIN，其次稳定 provider product ID，最后才是保守规范化 `(brand, model)`；不能只按 title merge。价格是带 parser provenance 的 typed `(amount, currency)`。缺失或解析失败是 `unknown`，绝不是零。带 maximum budget 时，只有使用冻结 exchange-table version 才可比较不同 currency；否则 strict mode 明确排除。Evaluator 使用一种声明 currency。

Adapter 插入 provider normalisation/deduplication 后、当前 top-10/public projection 前。只能重排或排除 input candidate，join 回未改 internal item，并验证现有严格 `RecommendationItemAPI`。Score/component 留在 server experiment metadata 或 Debug Arena，不增加 public field。

Feature flag `METAREC_PRODUCT_RANKER` 只接受 `legacy|domain_v1`，默认 `legacy`，非法启动值直接失败。Legacy 绕过 ranker 和 interaction access，精确复现冻结 B0 fixture。Error、timeout、空输出、duplicate 或 unknown ID 回退原顺序。当前 budget、required/excluded brand、category 和 model 都是 scoring 前 hard eligibility；profile/history 不能覆盖。

## 交付物与工作量

1. **D0 — Interim Report。** 必修：追踪 router → product tool parameters → providers/enrichment → normalisation/deduplication → generic rank → strict API/UI；复现 B0；审计 item feedback、ID、price 与 missing fields；冻结 contracts、dataset/category、split、constraint fixtures。BM25 baseline、price parser 或 adapter fixture 是可选初步工作。
2. **D1 — Data/features。** 冻结有许可的 Amazon Reviews 2023 category subset 与 provider-style candidates；提供 data sheet、ID/price parser、missingness report、leakage-safe split。
3. **D2 — Baselines。** 复现 B0，仅在 development data 调优 text/popularity 与一个可行 collaborative baseline。
4. **D3 — M2 ranker。** Hard constraint engine、complex-query/attribute features、hybrid score、cold fallback、reason codes 和 ablation。
5. **D4 — 接入。** Contracts、item interaction seam、feature flag、strict projection、fallback、network-free tests。
6. **D5 — 评测。** 一条命令报告、逐 case artifact、user-bootstrap CI、keyword/complex 与 head/tail slice、latency、live smoke。

建议进度：S1 1–4 周系统/数据审计，5–8 周 B0/B1，9–13 周 M2；S2 1–5 周接入/constraint fixtures，6–10 周评测，11–13 周报告。

## 本科生可直接理解的评测接口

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

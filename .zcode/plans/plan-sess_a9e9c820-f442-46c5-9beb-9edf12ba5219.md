# 三维评分区分度优化：total_score 合成后 z-score 拉伸

## 根因（已用实测数据确认）

stock_score 最近 7 天 1475 条：total_score **SD=6.48、IQR=8.6、P45–P59 占 88%**，"总是 50 多分"。

不是 fallback（tech/fund/data 的 fallback 50.0 比例仅 0%），是**评分公式的数学结构**：

1. **维度层已有 z-score 拉伸且有效**：`cross_sectional_normalize`（`batch_scoring.py:245`，z→clip(-3,3)→`z/3*40+50`）把 tech/fund/data 拉到 **SD≈13.33（=40/3，归一化的数学指纹）**。
2. **但维度拉伸被加权平均吃掉**：`_apply_cross_sectional_normalization`（`batch_scoring.py:778-792`）在维度归一化后立即用 `tech*0.30+fund*0.40+data*0.10+factor*0.20+news*0.33` 重算 total。加权平均在数学上必然压缩方差——三个 SD=13.33 的信号加权后 SD 掉到 ~6.5。维度层做的拉伸白做了。
3. **单股查询更糟**：`quick_score([1只])` → `len(valid)<2` → `_apply_cross_sectional_normalization` 直接跳过（`:751`），返回原始加权值。

**还有一个分池基准不一致子问题**：四池全量评分走共享 `score_cache`（`batch_score_promote.py:1645`），`_score_stocks_with_cache`（`:746`）对每池只传"缺失新股票"给 `score_stocks`，归一化在**每池增量子集**上分别做——持仓池（小集）和备选池（大集）基准不一致。

## 方案（用户已选定：合成后 z-score 拉伸，保绝对分语义）

对合成后的 total_score 再做一次 z-score 拉伸。复用已有 `cross_sectional_normalize`。该变换**单调、保均值、不改变排序**，只把 [45,60] 窄带拉伸到全分布。预期 SD 从 6.48 → ~13.3。

## 实现步骤

### 步骤 1 — `batch_scoring.py`：维度归一化后追加 total 拉伸
`_apply_cross_sectional_normalization`（`:742-792`）现有逻辑是"维度 z-score → 加权重算 total"。在末尾追加：
- 先存 `r.raw_total_score`（保存"加权重算后、未拉伸"的值，调整赋值顺序）
- 对 valid 集合的 `total_score` 调 `cross_sectional_normalize`，写回
- 给 `ScoreResult` 加字段 `total_score_stretched: bool = False`（`:308` 后），拉伸后置 True

### 步骤 2 — `batch_score_promote.py`：全池统一 total 拉伸（解决分池基准不一致）
`_run_pool_scoring_sequence`（`:1632-1694`）四池循环结束后、返回前：
- 新增 helper `apply_total_score_stretch(results)`（放 `batch_scoring.py`，仅做 total 拉伸不碰维度分）——各池子集维度归一化后单池内排序不变，只额外对全量 cache 统一拉 total
- 在 `_run_pool_scoring_sequence` 末尾对 `list(score_cache.values())` 调一次

注意：四池逐池 save（`:1331`）发生在循环内，统一拉伸在循环后——会覆盖各池 save 时的 total。**因此需把拉伸点移到 save 之前**：在每池 `save_scores_to_db`（`:1331`）调用时 total 还是各池子集基准；改法是在 `_run_pool_scoring_sequence` 里**先全量评分完（填满 cache），再做全池统一拉伸，最后统一 save**。若该重构影响过大，退而求其次：保持每池 save，仅在每池 save 后用全 cache 基准重新 UPDATE 已 save 的 total——更复杂。**实现时先评估 `_run_pool_scoring_sequence` 能否把 save 推迟到全池评分后统一做**，这是更干净的路径。

### 步骤 3 — `query_single_stock.py`：单股查询用历史基准拉伸
单股无法做横截面（1 样本）。在 `_sf_three_dimension_score`（`:938-960`）拿到原始 total 后，查最近交易日的 `SELECT AVG(total_score), STDDEV(total_score) FROM stock_score WHERE trade_date=<最近交易日>` 做拉伸（该模块已 import psycopg、有 `_conn()`）。查不到（首次/空表）退回不拉伸并标注。保证单股 total 与批量入库 total 语义一致。

### 步骤 4 — 阈值说明（不改）
拉伸后：recommend=80→z=2.25→约 P7（头部7%）；candidate=50→z=0→P50。比当前（≥80 几乎无人达标）健康。**本次不动 YAML 阈值**，用户可自行调 `strategy_params.yaml`。

## 测试（复用 test_parallel_score.py 的 StubScoring 模式）
- 新增 `test_apply_cross_sectional_normalization_stretches_total`：多只固定分 → total SD≈13.33、raw_total_score 保留
- 新增 `test_total_stretch_is_monotonic`：拉伸前后排序不变
- 新增 `test_single_stock_uses_historical_baseline`：mock 历史基准 → 单股 total 被拉伸
- 现有断言 `calculate_total_score` 的 `total_score==63.12`（`:59`）不受影响（单只路径不经归一化）
- 运行：`cd /Users/loyuruan/.hermes && PYTHONPATH="$PWD:$PWD/skills/SupremeFormless" python3 -m pytest skills/SupremeFormless/tests/test_parallel_score.py skills/SupremeFormless/tests/test_query_single_stock_scoring.py skills/SupremeFormless/tests/test_score_actionability.py -q`

## 验证
- `py_compile` 改动文件（batch_scoring.py / query_single_stock.py）
- 上述 pytest 全绿
- `python3 -m scoring --dry-run --pool hold` 冒烟，确认无异常、total 分布有拉伸
- 读 diff 确认范围干净

## 不改的边界
- 各维度计算函数（`_calculate_tech_score` 等）不动
- YAML 权重/阈值不动
- `pool_rules.py` 调池规则不动（拉伸单调，不破坏排序）
- 不调第三方 review gate（按 AGENTS.md 自验证）
# PnL 评分动态吸收 & 反馈闭环设计方案

> 版本: v1.0  
> 设计者: 朱雀  
> 日期: 2026-06-25  
> 状态: 待评审

---

## 1. 现状总览与核心问题

### 1.1 当前数据流

```
stock_trades (买卖记录)
    │
    ▼
detect_closed_cycles() ── FIFO配对 ──► _build_cycle_record()
    │                                           │
    │                                     analyze_cycle()
    │                                      (加K线特征)
    ▼                                           │
_iter_historical_cycles()                       ▼
    │                                  _historical_row_to_feature_row()
    │                                      (提取买入点因子向量)
    ▼                                           │
_build_prototype_model()                        ▼
    │                                  444笔 → zscore → centroid
    ▼                                           │
缓存 prototype_model.json                       ▼
                                        实时 calc_pnl_score()
                                         (用缓存centroid对比)
```

### 1.2 已识别问题

| # | 问题 | 根因 |
|---|------|------|
| P1 | **原型模型静态** | `_build_prototype_model()` 只做一次全量训练，缓存后除非 `sell_trade_count` 或 `max_sell_trade_date` 变化才会重建，且重建仍是全量 |
| P2 | **特征向量不含交易维度** | 特征向量只包含 `stock_daily` K线衍生因子（trend/crowding/market/quality/sector_heat + 8技术指标 + pattern/volume_profile），不含 `hold_days`、仓位比、分批策略等 |
| P3 | **无实盘反馈闭环** | 闭仓后的实际 `pnl_pct` 不回写评分系统，评分精度无法校准 |
| P4 | **缓存过期检查粗糙** | 只检查 `sell_trade_count` + `max_sell_trade_date`，新交易闭仓后不会自动增量更新 |
| P5 | **stock_position_cycles 表已定义但未写入** | `CREATE TABLE IF NOT EXISTS` 存在，但没有任何代码 `INSERT INTO` 该表 |

### 1.3 当前原型模型快照

- **样本量**: 1222 笔（已有大量新交易加入，远超最初 444 笔）
- **分组**: 盈利 58 / 震荡 1119 / 亏损 45
- **震荡组占比 91.6%**，说明阈值 `pnl_pct > 10` 为盈利、`< -10` 为亏损可能过于严格
- **max_distances**: profit 16.98 / swing 18.10 / loss 14.33 — 组间差异较小，区分度不够

---

## 2. 设计方案

### 2.1 全局架构变更

```
┌─────────────────────────────────────────────────────────────────┐
│                    变更后的数据流                                  │
├─────────────────────────────────────────────────────────────────┤
│                                                                   │
│  stock_trades                                                    │
│    │  ① FIFO闭仓触发位置                                          │
│    ▼                                                             │
│  detect_closed_cycles() → _build_cycle_record()                  │
│                                   │                               │
│                            analyze_cycle()                        │
│                                   │                               │
│                          ┌────────┴────────┐                     │
│                          ▼                  ▼                     │
│                   **save_cycle**      _historical_row_to_         │
│                   INSERT INTO           feature_row()             │
│                   stock_position_        (提取买入点因子)          │
│                   cycles                                         │
│                          │                  │                    │
│                          │            ┌─────┘                    │
│                          ▼            ▼                          │
│                   **auto_rebuild_prototype()**                    │
│                   ① 检查是否需要增量/全量                          │
│                   ② 增量: 新样本 → zscore → append centroid       │
│                   ③ 全量: 重扫 stock_position_cycles              │
│                          │                                        │
│                          ▼                                        │
│                   prototype_model.json  (新版)                    │
│                                                                   │
│  ─── 实时评分不受影响 ───                                        │
│                   calc_pnl_score()                                │
│                    (与当前相同: 读缓存centroid)                    │
│                          │                                        │
│  ─── 新增: 反馈闭环 ───                                          │
│  stock_pnl_score_daily                                            │
│    │  ② 回望验证                                                  │
│    ▼                                                             │
│  validate_with_backtest()                                        │
│    │  ③ 校准建议                                                  │
│    ▼                                                             │
│  score_calibration_log (DB表,新增)                                │
│                                                                   │
└─────────────────────────────────────────────────────────────────┘
```

### 2.2 变更一：持久化 stock_position_cycles（写入口）

**核心逻辑**: 当前 `detect_closed_cycles()` 只返回内存中的 `cycle dict`，`analyze_cycle()` 在内存中 enrich 后立即返回，没有任何写库操作。需要在 `analyze_cycle()` 或调用侧新增写库。

**文件**: `position_cycle_analyzer.py`

**修改位置**:
1. 新增函数 `save_position_cycle(conn, enriched_cycle)` (约50行)
2. 在 `analyze_cycle()` 末尾或调用侧 (`_iter_historical_cycles()`) 增加 write-back

**详细内容**:

```python
# === 新增 ===
def save_position_cycle(conn: psycopg2.extensions.connection,
                        cycle: dict[str, Any]) -> int:
    """
    将 analyze_cycle() enrich 后的闭仓记录写入 stock_position_cycles。
    使用 ON CONFLICT DO NOTHING 避免重复写入同一 lot。
    """
    sql = """
    INSERT INTO public.stock_position_cycles
        (ts_code, name, open_date, close_date, lot_seq,
         hold_days, buy_quantity, sell_quantity,
         buy_amount, sell_amount, pnl_pct, pnl_category,
         market_label, sector_heat, pattern, volume_profile,
         source_buy_id, source_sell_id, uncertain_match)
    VALUES (%s,%s,%s,%s,%s, %s,%s,%s, %s,%s,%s,%s, %s,%s,%s,%s, %s,%s,%s)
    ON CONFLICT (ts_code, open_date, close_date, lot_seq) DO NOTHING
    """
    with conn.cursor() as cur:
        cur.execute(sql, (
            cycle["ts_code"], cycle["name"],
            cycle["open_date"], cycle["close_date"], cycle["lot_seq"],
            cycle["hold_days"],
            cycle["buy_quantity"], cycle["sell_quantity"],
            cycle["buy_amount"], cycle["sell_amount"],
            cycle["pnl_pct"], cycle["pnl_category"],
            cycle.get("market_label"),
            cycle.get("sector_heat"),
            cycle.get("pattern"),
            cycle.get("volume_profile"),
            cycle.get("source_buy_id"),
            cycle.get("source_sell_id"),
            cycle.get("uncertain_match", False),
        ))
        conn.commit()
        return cur.rowcount


def save_closed_cycles_batch(conn: psycopg2.extensions.connection,
                              cycles: list[dict[str, Any]]) -> int:
    """批量写入多个闭仓记录，用 executemany 提升性能。"""
    # ... 类似逻辑，批量插入
```

**调用侧修改** (`position_cycle_analyzer.py` 的 `analyze_cycle()` 或调用者):

方案 A（自动写回）：在 `analyze_cycle()` 末尾自动持久化（优点是调用者不需要关心持久化，缺点是函数有了副作用）

方案 B（调用侧写回）：在 `_iter_historical_cycles()` 的每个 `analyze_cycle()` 调用后追加 `save_position_cycle()`

→ **推荐方案 A**，因为 `analyze_cycle()` 本身就是"分析并记录"的语义，且所有调用者（原型训练、回望验证）都受益。

### 2.3 变更二：交易特征纳入特征向量

**核心逻辑**: 当前特征向量只有 K线技术维度，缺少交易行为维度。加入以下交易特征：

| 特征 | 含义 | 来源 | 类型 |
|------|------|------|------|
| `hold_days` | 持仓天数 | `stock_position_cycles.hold_days` | 连续，zscore |
| `hold_days_normalized` | 持仓天数 / 该股票历史平均持仓 | 同上 + 统计 | 连续，zscore |
| `buy_amount_ratio` | 买入金额占前日总成交额比例 | `stock_trades.amount` / `stock_daily.amount` | 连续，zscore |
| `lot_count` | 该股票累计 lot 数量（分批次数） | `stock_trades` 按 code 统计 | 离散 |
| `is_first_buy` | 是否首次买入 | 该 code 首次 | 离散 one-hot |
| `best_avg_volume_zone` | 买入前成交量是否处于区域低点 | K线判断 | 离散 one-hot |

**文件**: `pnl_score.py`

**修改位置**:
1. `CONTINUOUS_FEATURE_NAMES` 末尾追加 `"hold_days"`, `"buy_amount_ratio"`（2个新连续特征）
2. `_build_feature_vector()` 增加对应参数
3. `_feature_vector_payload()` 增加对应字段
4. `_historical_row_to_feature_row()` 提取新增特征
5. `calc_pnl_score_detail()` 调用处补填参数

**影响**: 连续特征数从 13 → 15。现有 prototype_model.json 与新版不兼容，需重建。

**兼容策略**: 缓存版本号 `_PROTOTYPE_MODEL_CACHE_VERSION` 从 2 → 3。`_load_prototype_model_from_disk()` 检查版本号，版本不符则触发全量重建。

### 2.4 变更三：动态原型重训策略

#### 3A：增量重训 vs 全量重建

| 维度 | 全量重建 | 增量重训 |
|------|---------|---------|
| 策略 | 每次模型过期或每隔N天，重扫 `stock_position_cycles` 全表重建 | 新闭仓样本到达时，只更新 centroid 和 zscore 参数 |
| 准确性 | ✅ 精确 | ⚠️ 近似（zscore 参数用在线统计更新） |
| 性能 | ❌ 慢（1222+ 笔特征提取 + zscore + 距离） | ✅ 快（O(1) 更新 centroid） |
| 实现复杂度 | 低（已有 _build_prototype_model） | 高（需在线均值/方差更新算法） |
| 代码侵入 | 小 | 大 |

**推荐**: **混合策略** — 增量更新为主 + 定期全量校准

- 每日增量：新闭仓的样本直接在线更新 centroid 和 max_distance
- 每周全量：每周日做一次全量重建，修正增量累计误差

#### 3B：增量更新算法

```python
def _incremental_update_centroid(
    old_centroid: list[float],
    old_count: int,
    new_vector: list[float],
) -> list[float]:
    """Welford 在线均值更新: new_mean = old_mean + (new_val - old_mean) / (n+1)"""
    n = old_count + 1
    return [
        old_c + (new_v - old_c) / n
        for old_c, new_v in zip(old_centroid, new_vector)
    ]

def _incremental_update_variance(
    old_count: int,
    old_mean: float,
    new_value: float,
    old_m2: float,   # Σ(x-mean)²  的旧值
) -> tuple[float, float, float]:
    """Welford 在线方差更新，返回 (new_count, new_mean, new_m2)"""
    n = old_count + 1
    delta = new_value - old_mean
    new_mean = old_mean + delta / n
    delta2 = new_value - new_mean
    new_m2 = old_m2 + delta * delta2
    return n, new_mean, new_m2
```

**增量更新入口**: `save_position_cycle()` 写入 DB 成功后，调用 `_incremental_append_prototype(new_sample)` 更新内存缓存 + 落盘。

#### 3C：全量重建入口

当前 `_build_prototype_model()` 已实现全量重建逻辑，仅需做以下调整：

1. **数据源切换**: 从 `_iter_historical_cycles()` (遍历 stock_trades 的卖出日) 改为查 `stock_position_cycles` 表（该表已有 enrich 后的完整数据）
2. **性能优化**: `_iter_historical_cycles()` 每次重建耗时 > 30 秒（遍历所有卖出日 + FIFO + K线 feature）。改用 `stock_position_cycles` 后，特征提取只需读 DB 字段，无需重新计算 K线窗口
3. **特征向量扩展**: 加入交易特征后，新样本的特征提取方式统一

#### 3D：缓存过期检查升级

当前: `_prototype_model_cache_key()` 只检查 `sell_trade_count` + `max_sell_trade_date`

升级后:

```python
def _prototype_model_cache_key(conn) -> dict:
    with conn.cursor() as cur:
        # 新增: 检查 stock_position_cycles 的写入进度
        cur.execute("""
            SELECT COUNT(*), MAX(close_date)
            FROM public.stock_position_cycles
        """)
        row = cur.fetchone() or (0, None)
        cycles_count = int(row[0] or 0)
        max_close_date = str(row[1] or "")

        # 保留原有 sell_trade 检查做交叉验证
        cur.execute("""
            SELECT COUNT(*), MAX(to_char(trade_date::date, 'YYYYMMDD'))
            FROM public.stock_trades
            WHERE trade_type = '卖出'
        """)
        sell_row = cur.fetchone() or (0, None)

    return {
        "version": _PROTOTYPE_MODEL_CACHE_VERSION,
        "cycles_count": cycles_count,               # 新增
        "max_close_date": max_close_date,            # 新增（而非 max_sell_trade_date）
        "sell_trade_count": int(sell_row[0] or 0),   # 保留
        "last_full_rebuild_date": ...,               # 新增: 上次全量重建日期
    }
```

### 2.5 变更四：反馈闭环

#### 4A：评分预测 vs 实盘结果验证

新建 DB 表 `stock_pnl_score_calibration`:

```sql
CREATE TABLE IF NOT EXISTS public.stock_pnl_score_calibration (
    id SERIAL PRIMARY KEY,
    ts_code VARCHAR(20) NOT NULL,
    score_date VARCHAR(8) NOT NULL,          -- 评分日（买入或评估日）
    close_date VARCHAR(8) NOT NULL,          -- 闭仓日
    predicted_score NUMERIC(6,1),            -- calc_pnl_score 的预测分
    predicted_level VARCHAR(10),             -- 盈利型/震荡偏盈/震荡偏亏/亏损型
    predicted_group VARCHAR(10),             -- profit/swing/loss
    actual_pnl_pct NUMERIC(8,4),             -- 实际盈亏率
    actual_category VARCHAR(10),             -- positive/neutral/negative
    calibration_bias NUMERIC(8,4),           -- bias = predicted - actual (映射到分数偏差)
    created_at TIMESTAMP DEFAULT NOW(),
    UNIQUE (ts_code, score_date, close_date)
);
```

**写入时机**: 当 `save_position_cycle()` 写入新闭仓记录时，同时查 `stock_pnl_score_daily` 在 `open_date` 附近的评分记录，写入 `stock_pnl_score_calibration`。

**新增函数**: `pnl_score.py` 中的 `_record_calibration(conn, ts_code, open_date, close_date, actual_pnl_pct)`

#### 4B：校准分析入口

扩展 `validate_with_backtest()` 增加:

```python
def analyze_calibration(conn) -> dict:
    """
    从 stock_pnl_score_calibration 分析:
    - 评分分档的实盘胜率
    - 评分与实际盈亏的 Spearman IC
    - 每个评分段的平均偏差
    - 低区分度段的校准建议
    """
    ...
```

#### 4C：分区阈值调优建议

基于 calibration 数据，可对以下超参提出调优建议:

| 参数 | 当前位置 | 调优依据 |
|------|---------|---------|
| `pnl_pct > 10` 为盈利原型 | `_historical_bucket()` | calibration 中实际盈利的概率分布 |
| `pnl_pct < -10` 为亏损原型 | 同上 | 同上 |
| 盈利区间映射 `100 - (dist/max_dist)*30` | `_prototype_interval_scores()` | calibration 中实际 pmf 分布 |
| 硬回避阈值 `sector_heat <= -1.7` | `_hard_avoid_flags()` | 假阳性率分析 |

---

## 3. 文件变更清单

| # | 文件 | 变更类型 | 修改内容 | 影响行数估计 |
|---|------|---------|---------|------------|
| 1 | `position_cycle_analyzer.py` | 新增函数 | `save_position_cycle()` / `save_closed_cycles_batch()` | +60 行 |
| 2 | `position_cycle_analyzer.py` | 修改函数 | `analyze_cycle()` 末尾调用 `save_position_cycle()` | +3 行 |
| 3 | `pnl_score.py` | 修改常量 | `CONTINUOUS_FEATURE_NAMES` 追加 hold_days, buy_amount_ratio | +2 行 |
| 4 | `pnl_score.py` | 修改常量 | `_PROTOTYPE_MODEL_CACHE_VERSION` 2 → 3 | +1 行 |
| 5 | `pnl_score.py` | 修改函数 | `_build_feature_vector()` 增加 hold_days/buy_amount_ratio 参数 | +10 行 |
| 6 | `pnl_score.py` | 修改函数 | `_feature_vector_payload()` 增加新特征字段 | +8 行 |
| 7 | `pnl_score.py` | 修改函数 | `_historical_row_to_feature_row()` 从 cycle dict 提取新特征 | +10 行 |
| 8 | `pnl_score.py` | 修改函数 | `calc_pnl_score_detail()` 补填新特征参数 | +5 行 |
| 9 | `pnl_score.py` | 新增函数 | `_incremental_update_centroid()` 增量更新 centroid | +20 行 |
| 10 | `pnl_score.py` | 新增函数 | `_incremental_update_zscore()` 增量更新 zscore 参数 | +30 行 |
| 11 | `pnl_score.py` | 新增函数 | `_incremental_append_prototype()` 新样本入库 + 增量更新入口 | +40 行 |
| 12 | `pnl_score.py` | 修改函数 | `_prototype_model_cache_key()` 升级检查逻辑 | +15 行 |
| 13 | `pnl_score.py` | 修改函数 | `_build_prototype_model()` 改为从 stock_position_cycles 读取 | +20 行 |
| 14 | `pnl_score.py` | 新增函数 | `_record_calibration()` 记录评分预测 vs 实盘结果 | +40 行 |
| 15 | `pnl_score.py` | 修改函数 | `validate_with_backtest()` 扩展为 `analyze_calibration()` | +50 行 |
| 16 | `pnl_score.py` | 修改函数 | `save_position_cycle()` 成功后触发 `_incremental_append_prototype()` 和 `_record_calibration()` | +5 行 |
| 17 | `compute_pnl_factor_daily.py` | 无 | 无需修改 | 0 |
| 18 | `batch_score_promote.py` | 无（或极小） | 可能在 `_compute_trade_pnl_results()` 中增加触发 | +5 行 |

**总计新增/修改行数**: ~324 行

---

## 4. 增量 vs 全量重建策略选择

### 4.1 决策矩阵

| 场景 | 策略 | 条件 | 触发时机 |
|------|------|------|---------|
| 首次部署 | 全量重建 | 无原型缓存 | install 或首次评分 |
| 版本升级 (v2→v3) | 全量重建 | cache_version 不匹配 | 下次评分 |
| 日常交易闭仓 | **增量更新** | 新 close_date 的 cycle 写入 | save_position_cycle 后 |
| 每周维护 | **全量重建** | 距上次全量 > 7 天 | cronjob 或定时 |
| 增量累计误差 | 全量重建 | 增量更新满 N 次 (e.g. 100 次) | 增量第 100 次时触发 |
| 手动触发 | 全量重建 | 用户显式调用 | `--rebuild-prototype` |

### 4.2 增量更新伪代码

```python
_APPEND_COUNTER = 0       # 模块级计数器，累计增量次数

def _incremental_append_prototype(conn, new_sample: dict[str, Any]):
    """
    增量追加一个样本到原型模型。
    1. 提取特征向量
    2. 用当前 zscore_params 标准化
    3. 更新对应分组的 centroid (Welford)
    4. 如果新距离 > 当前 max_distance，更新 max_distance
    5. 增量更新 zscore_params 的 mean/std
    6. 增量次数达到阈值时触发全量重建
    """
    global _APPEND_COUNTER
    model = _build_prototype_model(conn)   # 从内存或缓存加载

    # Step 1: 特征提取
    vector = _build_feature_vector(...)
    normalized = _apply_zscore(vector, model["zscore_params"])

    # Step 2: 确定分组
    group = _historical_bucket(new_sample["pnl_pct"])

    # Step 3: 更新 centroid
    old_centroid = model["centroids"][group]
    old_count = model["group_counts"][group]
    new_centroid = _incremental_update_centroid(old_centroid, old_count, normalized)
    model["centroids"][group] = new_centroid
    model["group_counts"][group] = old_count + 1

    # Step 4: 更新 max_distance
    new_dist = _euclidean_distance(normalized, new_centroid)
    if new_dist > model["max_distances"][group]:
        model["max_distances"][group] = new_dist

    # Step 5: 增量更新 zscore params (每个连续特征)
    for i, name in enumerate(CONTINUOUS_FEATURE_NAMES):
        old_n = model["zscore_params"][name].get("_n", old_count)  # 当前样本总数
        old_mean = model["zscore_params"][name]["mean"]
        old_m2 = model["zscore_params"][name].get("_m2", 0.0)
        new_n, new_mean, new_m2 = _incremental_update_variance(
            old_n, old_mean, vector[i], old_m2
        )
        model["zscore_params"][name]["mean"] = new_mean
        model["zscore_params"][name]["_m2"] = new_m2
        model["zscore_params"][name]["_n"] = new_n
        # std 按需计算: sqrt(new_m2 / new_n)
        model["zscore_params"][name]["std"] = sqrt(new_m2 / new_n) if new_n > 0 else 1.0

    # Step 6: 更新样本数
    model["sample_size"] += 1

    # Step 7: 落盘
    cache_key = _prototype_model_cache_key(conn)
    _save_prototype_model_to_disk(cache_key, model)

    # Step 8: 检查是否需要全量重建
    _APPEND_COUNTER += 1
    if _APPEND_COUNTER >= 100 or (model.get("last_full_rebuild_date") and ...):
        _build_prototype_model(conn, force_rebuild=True)
        _APPEND_COUNTER = 0
```

### 4.3 全量重建优化

当前 `_build_prototype_model()` 的性能瓶颈在 `_iter_historical_cycles()` — 遍历所有卖出日、逐日 FIFO 配对、然后 `_fetch_buy_point_technical_features()` 拉 80 日 K 线。

**优化后**: 从 `stock_position_cycles` 直接读取已 enrich 的 cycle 记录，只需一次 `SELECT * FROM stock_position_cycles`，无需重新计算 K 线窗口。预计耗时从 ~30 秒降至 < 1 秒。

---

## 5. 回测验证方案

### 5.1 增量更新的精度验证

| 验证项目 | 方法 | 接受标准 |
|---------|------|---------|
| centroid 精度 | 增量更新 100 个样本后 vs 全量重建的 centroid 欧氏距离 | < 0.1 |
| zscore mean/std 精度 | 增量更新 100 个样本后 vs 全量重建的 zscore 参数偏差 | mean < 0.01, std < 0.05 |
| 评分一致性 | 增量 vs 全量模型对同一批 100 只股票评分偏差 | < 2 分 |

### 5.2 交易特征加入后的区分度验证

```python
def validate_feature_importance(conn) -> dict:
    """
    对比加入交易特征前后的:
    - 盈利/震荡/亏损三组 centroid 的间距
    - 同组内样本聚合度 (组内平均距离)
    - 评分回望 IC
    """
    # 用旧特征 (13维) 跑一遍
    # 用新特征 (15维) 跑一遍
    # 对比: IC 提升, 分档胜率提升, 组间距离扩大
```

### 5.3 反馈闭环验证

新建 `scripts/validate_pnl_calibration.py`:

```bash
# 每日 cron 运行
python -m skills.SupremeFormless.scoring.pnl.validate_calibration \
    --days 30 \
    --min-samples 20 \
    --output-json calibration_report_$(date +%Y%m%d).json
```

输出 JSON 包含:
- 各评分分档 (0-30, 30-50, 50-70, 70-100) 的样本数、平均实际盈亏、胜率
- 评分与 pnl_pct 的 Spearman IC
- 偏差分析: 高估/低估倾向
- 调参建议

### 5.4 原型分组阈值验证

当前 `_historical_bucket()` 使用硬阈值 `> 10` 为盈利、`< -10` 为亏损。需要验证:

```
对 stock_position_cycles 所有闭仓记录:
  绘制 pnl_pct 分布直方图
  看哪些阈值能将盈利/震荡/亏损自然分离（建议用分位数或聚类）
```

---

## 6. 影响范围评估

### 6.1 对现有评分连续性的影响

| 变更 | 影响 | 缓解措施 |
|------|------|---------|
| 特征向量增维 (13→15) | 旧原型缓存被废弃，首次加载触发全量重建，评分风格可能变化 | 缓存版本号升级 + 重建后运行 `validate_with_backtest()` 验证 IC 不下降 |
| 增量更新 | 持续演变的 centroid 可能导致同票早晚评分略有不同 | 增量误差上限 5%，每周全量同步归零 |
| stock_position_cycles 写入 | 无读影响（当前无代码读取该表） | 写锁时间短 (5ms)，`ON CONFLICT DO NOTHING` |
| 反馈闭环写入 | 仅在闭仓时触发，不影响每日评分 | 异步执行，不应阻塞评分 |

### 6.2 风险点

| 风险 | 概率 | 影响 | 应对 |
|------|------|------|------|
| 增量更新误差累积 | 中 | 评分漂移 | 每周全量重建 |
| stock_position_cycles 写入失败 | 低 | 增量更新不触发 | 回退到全量重建 |
| 旧缓存版本不兼容 | 高（首次部署时） | 短暂性能下降 | 自动检测 + 重建 |
| 震荡组占比过大 (91.6%) | 高 | 区分度不足 | 验证阈值 + 调参 |

---

## 7. 实施顺序建议

### Phase 1: 基础设施 (1-2 天)

| 步骤 | 内容 | 文件 |
|------|------|------|
| 1.1 | 新建 `save_position_cycle()` + `save_closed_cycles_batch()` | `position_cycle_analyzer.py` |
| 1.2 | `analyze_cycle()` 末尾自动持久化 | `position_cycle_analyzer.py` |
| 1.3 | 建表 `stock_pnl_score_calibration` | `pnl_score.py` (或独立 migration) |
| 1.4 | 全量回填已有历史 cycle 到 `stock_position_cycles` | 一次性迁移脚本 |

### Phase 2: 增量更新引擎 (2-3 天)

| 步骤 | 内容 | 文件 |
|------|------|------|
| 2.1 | 实现 `_incremental_update_centroid()` + `_incremental_update_variance()` | `pnl_score.py` |
| 2.2 | 实现 `_incremental_update_zscore()` 在线均值/方差 | `pnl_score.py` |
| 2.3 | 实现 `_incremental_append_prototype()` 主入口 | `pnl_score.py` |
| 2.4 | `_prototype_model_cache_key()` 升级检查逻辑 | `pnl_score.py` |
| 2.5 | 全量重建从 `stock_position_cycles` 读取 | `pnl_score.py` |
| 2.6 | 增量次数阈值 → 自动全量重建 | `pnl_score.py` |

### Phase 3: 特征扩展 (1 天)

| 步骤 | 内容 | 文件 |
|------|------|------|
| 3.1 | `CONTINUOUS_FEATURE_NAMES` 追加 hold_days, buy_amount_ratio | `pnl_score.py` |
| 3.2 | `_build_feature_vector()` 增加参数 | `pnl_score.py` |
| 3.3 | `_historical_row_to_feature_row()` / `calc_pnl_score_detail()` 补充 | `pnl_score.py` |
| 3.4 | 验证 IC 不下降 | 回测 |

### Phase 4: 反馈闭环 (1 天)

| 步骤 | 内容 | 文件 |
|------|------|------|
| 4.1 | `_record_calibration()` 实现 | `pnl_score.py` |
| 4.2 | `save_position_cycle()` 成功后联动校准 | `position_cycle_analyzer.py` |
| 4.3 | `analyze_calibration()` 扩展验证 | `pnl_score.py` |
| 4.4 | 验证脚本 `validate_pnl_calibration.py` | 新建 |

### Phase 5: 回测 & 上线 (1 天)

| 步骤 | 内容 |
|------|------|
| 5.1 | 全量重建 vs 增量更新精度对比验证 |
| 5.2 | 特征增维前后 IC 对比 |
| 5.3 | 回测历史 30 天评分走势，确保无异常跳变 |
| 5.4 | 上线灰度观察 3-5 天 |

---

## 8. 未解决问题（待决议）

1. **`_historical_bucket()` 的阈值**: 当前 `pnl_pct > 10` 为盈利，但现状中盈利组仅 58/1222 (4.7%)，是否应放宽到 `> 5`？

2. **`stock_position_cycles` 表的数据回填**: 已有 1222 笔闭仓记录在内存中，是否要回填到该表？回填后是否自动触发全量重建？

3. **feedback 闭环的写入优先级**: `_record_calibration()` 与 `_incremental_append_prototype()` 是否应该包装在同一事务中？还是异步解耦？

4. **O(1) 增量更新 vs O(n) 全量重建**: 上限阈值设多少次增量后触发全量重建？建议 100 次。

---

## 附：关键指标对比

| 指标 | 当前 | 目标 |
|------|------|------|
| 原型模型更新方式 | 手动全量重建 | 自动增量 + 定期全量 |
| 特征向量维度 | 13 连续 + 11 one-hot = 24 | 15 连续 + 13 one-hot = 28 |
| 含交易行为特征 | ❌ | ✅ |
| 实盘反馈闭环 | ❌ | ✅ (calibration 表) |
| 全量重建耗时 | ~30s | < 1s (从 stock_position_cycles 读) |
| 评分预测可追溯性 | 无 | 有 (calibration 记录) |

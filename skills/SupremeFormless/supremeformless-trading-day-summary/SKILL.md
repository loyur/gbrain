---
name: supremeformless-trading-day-summary
description: 当需要生成每个交易日 16:00 的中文 A 股盘后交易摘要（盘面/资金/结构/方向）时使用；触发场景包括 trading-day-summary cron 触发、手动按需生成盘后简报、或主公问"今天盘面怎么样"。覆盖 stock_index_daily / moneyflow_mkt_dc / market_direction_daily / limit_list_ths 的查询模板与数据时差陷阱。
---

# 交易摘要（盘后 16:00）

`trading-day-summary` 是 SF 工作日 16:00 触发的 cron（agentId=main, default profile），由大象主会话直接产出 markdown 简报投递飞书。本 skill 固化执行路径、数据时差陷阱与 schema 兜底。

## 执行模式

本任务支持两种执行模式：

**模式 A：LLM-driven cron（备用）**
- 由大象主会话 agent 执行，加载本 skill + prompt，跑 DB 查询后生成 markdown
- 用于 ad-hoc 手动调用（主公问"今天盘面怎么样"）或模式 B 故障时的应急回退

**模式 B：no_agent Python 脚本（当前默认）**
- 脚本直接查询 DB，按固定模板输出 markdown，stdout 由 cron 框架直接投递
- 优点：2 秒完成 vs LLM 的 3 分钟；无 Broken pipe；输出格式一致
- 已部署为 trading-day-summary cron 的实际执行方式（2026-06-30 迁移）
- 入口：`~/.hermes/scripts/cron/no_agent/trading_day_summary.py`
- wrapper：`~/.hermes/scripts/cron/no_agent/trading_day_summary.sh`（含 cron_guard 加固）
- 使用 venv：`~/.hermes/skills/SupremeFormless/venv/bin/python`，PYTHONPATH 含 skills/SupremeFormless
- 切换为模式 B 的命令：`cronjob action=update job_id=ed38ffb5 no_agent=true script=cron/no_agent/trading_day_summary.sh skills=[]`

**什么时候切到模式 B**：LLM-driven cron 连续 ≥2 个交易日失败（Broken pipe 或超时），应转为模式 B，不反复重试。

## 触发条件

- `trading-day-summary` cron（`0 16 * * 1-5`）触发
- 主公 ad-hoc 要"今天盘面怎么样" / "收盘总结一下"
- 任何需要把当日 A 股盘面 1 页纸化的场景

## 输入

- 触发时间（默认当前 CST）
- 目标 trade_date（默认最近一个交易日）
- 主公 profile / 投递通道（默认 feishu）

## 执行步骤

### 1. 数据时差自检（关键）

**A 股收盘 15:00，cron 16:00 触发，但 `stock_daily`/`stock_index_daily` 真正入库由 Tushare 核心日更新 cron 在 `5 18 * * 1-5` 完成**。因此 16:00 跑 cron 时 `SELECT MAX(trade_date) FROM public.stock_daily` 通常是**昨日**而不是今日。

- **如果 `MAX(trade_date) = today`**：用今日数据，按下方模板生成"今日盘后摘要"。
- **如果 `MAX(trade_date) = today - 1`**：明确标注"⚠️ 今日数据尚未入库（18:05 Tushare 更新），基于最近交易日 {yesterday} 收盘生成"。不要为了"今天"的标题而编造数据。
- **如果 `MAX(trade_date) < today - 1`**：可能是 Tushare 任务挂掉或周末——直接 SILENT + 在 cron output 留一行"数据停滞 {N} 日，建议人工核查 Tushare 任务"。

### 2. 大盘指数（stock_index_daily，pct_chg 可用）

```sql
SELECT ts_code, trade_date, close, pct_chg
FROM public.stock_index_daily
WHERE ts_code IN ('000001.SH','399001.SZ','399006.SZ','000688.SH')
  AND trade_date = :target_date;
```

4 个指数：上证综指、深证成指、创业板指、科创 50。**用 stock_index_daily 而不是 stock_daily**——后者虽然也有指数行，但 pct_chg 在部分指数上为空。

### 3. 资金面（moneyflow_mkt_dc，单位：元）

```sql
SELECT trade_date, close_sh, pct_change_sh, close_sz, pct_change_sz,
       net_amount, net_amount_rate,
       buy_elg_amount, buy_elg_amount_rate,
       buy_lg_amount, buy_lg_amount_rate,
       buy_md_amount, buy_md_amount_rate,
       buy_sm_amount, buy_sm_amount_rate
FROM public.moneyflow_mkt_dc
WHERE trade_date = :target_date;
```

重点字段：
- `net_amount` / `net_amount_rate`：主力净流入（特大+大单）
- `buy_elg_amount`：特大单净流入（机构）
- `buy_lg_amount`：大单净流入
- `buy_md_amount`：中单净流入
- `buy_sm_amount`：小单净流入（散户）

**典型信号**：主力净流出 + 小单净流入 = 机构出货、散户接盘；连续 N 日主力流出 = 警惕回调。

### 4. 涨跌家数（stock_daily，pct_chg 不可用时的 workaround）

⚠️ **stock_daily 表的 `pre_close / change / pct_chg` 字段对绝大多数个股为 NULL**，无法直接用 pct_chg > 0 过滤。可选替代路径（按可用性优先级）：

1. **self-join stock_daily（推荐，精确）**：将今日 close 与前日 close 做 self-join，按涨跌平分组。此方法在 pct_chg 为 NULL 时仍可用。
2. **`limit_list_ths`（涨停/跌停枚举）**：`limit_type` 列存'U'/'D'/'Z'（涨停/跌停/炸板），但只覆盖涨跌停个股，不覆盖全部涨跌家数。
3. **`stock_daily_basic`（基本行情）**：含 `turnover_rate` / `volume_ratio` 但**无 pct_chg**，无法算涨跌家数。
4. **资金面反推**：`moneyflow_mkt_dc` 的 `buy_sm_amount > 0 + buy_elg_amount < 0` 暗示小盘股普涨；不严谨但可作叙述。

如所有路径都拿不到涨跌家数，**显式标注"涨跌家数不可得（DB 字段缺失）"**，不要硬凑数字。

### 5. 方向预测（market_direction_daily）

```sql
SELECT trade_date, direction, probability, composite_score, breadth_score
FROM public.market_direction_daily
ORDER BY trade_date DESC LIMIT 1;
```

`direction` 字段值："看涨"/"看跌"/"震荡"；`probability` 0~100。Latest 通常滞后 1 日（与 stock_daily 同源），但作为前瞻信号写入摘要"昨日方向预测：看涨 75%"。

### 6. 输出模板（飞书友好）

```markdown
📅 **交易摘要 — {YYYY-MM-DD} (16:00 收盘后)**

> ⚠️ 数据时差说明：{今日数据已入库 / 今日数据尚未入库，基于最近交易日 {yesterday} 收盘生成}

---

📊 **大盘表现 ({trade_date} 收盘)**
- 上证综指: {close} ({pct_chg}%)
- 深证成指: {close} ({pct_chg}%)
- 创业板指: {close} ({pct_chg}%)
- 科创 50: {close} ({pct_chg}%)

📈 **结构特征**
- **主板 vs 成长分化**: {上证/深证/创业/科创的强弱对比}
- **资金面背离**: 主力净流入 {N} 亿，特大单 {N} 亿，大单 {N} 亿，中单 {N} 亿，小单 {N} 亿
- **方向预测**（market_direction_daily, {latest_date}）: {direction} {probability}%（composite={composite_score}）

📝 **简要点评**
{基于数据的 2-3 句总结，结构强弱势 + 资金信号 + 风险提示，不臆测、不预测明日走势}
```

### 7. 落盘与投递

- 落盘：`~/.hermes/cron/output/{job_id}/{YYYY-MM-DD}_{HH-MM-SS}.md`（cron 框架自动）
- 投递：默认 feishu（cron config 已配 `delivery.mode = announce`）
- 风格：简洁、克制、证据优先；emoji 适度（📊/📈/📝/⚠️）；不写"今天主力建仓"、"明日看涨"等主观判断

## 输出

- 一份 ≤ 200 行的中文 markdown 摘要
- 数据全部来自实际查询结果（严禁杜撰——主公明确铁律）
- 数据截止日期明示（数据时差自检结果）
- 飞书移动端友好（短行 + emoji 标题 + 项目符号）

## 数据来源映射

| 信息维度 | 表 | 关键字段 | 备注 |
|---|---|---|---|
| 大盘指数 | `stock_index_daily` | close, pct_chg | 4 个指数代码固定 |
| 资金面 | `moneyflow_mkt_dc` | net_amount, buy_*_amount | 元为单位 |
| 涨跌家数 | stock_daily self-join | close vs 前日 close | **推荐路径**：self-join 前日 close 算涨跌家数；涨停跌停用 limit_list_ths |
| 方向预测 | `market_direction_daily` | direction, probability, composite_score | 滞后 1 日 |
| 涨停个股 | `limit_list_ths` | ts_code, name, pct_chg | 列出前 5-10 个 |

## 陷阱（pitfalls）

1. **数据时差 ≠ 数据缺失**：`MAX(trade_date) = today - 1` 是**正常**时差（16:00 vs 18:05），不是 cron 失败。直接基于昨日生成 + 标注即可，不要 SILENT 逃避。
2. **stock_daily.pct_chg 大面积 NULL**：不要用 stock_daily 算涨跌家数；走 stock_index_daily（指数）或 limit_list_ths（涨跌停枚举）。
3. **stock_daily.close 异常值**：300308.SZ 等股票 close 字段显示为 1367 之类天文数字——单位问题或脏数据；只用 pct_chg / 资金面做叙述，不要把 close 数字当股价。
4. **金额单位**：stock_daily.amount 单位是**元**（不是万元也不是亿元），需要 /1e8 转成亿。moneyflow_mkt_dc 同理。**stock_index_daily.amount 单位是千元**（Tushare 源头），需要 ×1000/1e8 = ×0.0001 转成亿元。不要和 stock_daily 的元混用。
5. **方向预测可能滞后 1-2 日**：market_direction_daily 最新 trade_date 通常比 stock_index_daily 滞后一日，写摘要时需明示"基于 06-17 最新方向预测"。
6. **cron 投递通道**：trading-day-summary 配置 `delivery.channel=feishu, bestEffort=true`——即使飞书通道暂时不可达，本地 md 落盘也已发生，不算失败。
7. **prompt 可能为空**：cron 框架有时不转发 payload.message 给 agent（已知问题，参考 2026-06-12/15/16/17 历史 output 全 SILENT）。如果收到的 prompt 只有"IMPORTANT cron header"而没有任务正文，**按 skill 步骤自主执行**，不要 SILENT 逃避。
8. **涨跌家数在 schema 不一致时无法精确计算**：宁可写"涨跌家数不可得（DB 字段缺失）"也不要硬凑——主公铁律"严禁杜撰数据"。
9. **L1/L2 行情无成交额**：CB（可转债）/ ETF / 指数在 stock_daily 里 amount 字段可能为空或异常低，做"两市成交额"叙述时只统计有 amount 数据的股票，避免被低值污染。
10. **Decimal vs float 混合运算**：moneyflow_mkt_dc 字段为 Decimal 类型；除以 1e8 前要 `float(r[1])` 显式转换，否则 TypeError。
11. **LLM-driven cron Broken pipe (Errno 32)**：LLM-driven 模式下 agent 生成输出时可能遇到 `RuntimeError: [Errno 32] Broken pipe`。这是低层管道错误——cron 框架在 agent 还在写 stdout 时就关闭了读取端。常见原因：
    - agent 生成耗时过长（>3min），cron 框架超时关闭管道
    - LLM API 返回大段输出，缓冲区溢出
    - 模型内部错误导致输出流中断
    **处理**：确认此错误不是偶发后再重试。如果连续 ≥2 个交易日同一任务以 Broken pipe 失败，**转为 no_agent 脚本模式**（见上方「执行模式」），不要反复重试 LLM 模式。

## 禁止事项

- 不杜撰任何数字——所有数据必须来自实际查询
- 不预测明日走势——只基于历史数据做结构叙述
- 不静默 SILENT 逃避已知时差问题——明确标注数据截止日期
- 不在脚本层直接修改 cron payload（这是 SF 调度边界问题，不属于本 skill 范围）
- 不引入新的 DB schema 改动——只读既有表

## 核验清单

- [ ] 已执行 Step 1 数据时差自检（`MAX(trade_date)` vs `today`）
- [ ] 数据截止日期在摘要标题下明示
- [ ] 4 个指数全部从 `stock_index_daily` 查询
- [ ] 资金面 5 个字段（主力/特大/大/中/小）齐全
- [ ] 涨跌家数要么精确给出，要么明确"不可得"
- [ ] 方向预测带 trade_date 后缀
- [ ] 落盘文件已写到 `~/.hermes/cron/output/{job_id}/`
- [ ] 输出 ≤ 200 行、飞书移动端可读

## 边界

- 本 skill 只产出 16:00 盘后简短摘要；不做个股分析、评分、信号、交易建议
- A 股为主（港美股盘后不在 SF 主公日常 scope）
- 不处理盘前/盘中/夜盘复盘——盘后 16:00 这个时间窗专属
- 不替代 `evening_report_fused.py`（19:30 触发的融合报告，更深度）
- 不替代 `daily-a-share-review`（19:30 触发的复盘，更长篇）
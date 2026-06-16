# 模拟盘(QMT)模块退役记录

> 退役日期：2026-06-16｜主公指令：不再跑模拟盘，只保留持仓股票池的交易记录与回测分析。

## 背景

SupremeFormless 的 `qmt/` 模块是纯本地模拟盘系统（初始模拟资金 100 万），负责模拟买入、止盈止损、持仓报送。主公决定停止模拟盘，后续只做**持仓股票池**（`public` schema）的交易记录与回测。

## 删除内容

### 数据库（PG `supremeformless` 库 `sf` schema，6 表 + 3 序列）

| 表 | 删除前行数 | 说明 |
|---|---|---|
| `sf.live_trading_pool` | 31 | 模拟盘持仓 |
| `sf.trade_records` | 51 | 模拟盘成交流水 |
| `sf.morning_plan` | 31 | 模拟盘早盘计划 |
| `sf.afternoon_plan` | 28 | 模拟盘午盘计划 |
| `sf.stock_operation_log` | 0 | 模拟盘操作日志（空表） |
| `sf.trading_pool_cash_balance` | 1 | 模拟盘现金余额 |

> ⚠️ 注意：`public.stock_operation_log`（658 行，主公持仓操作日志）是**同名不同 schema**的另一张表，**未删除、完好保留**。

**备份位置**（恢复点）：
- `backups/sim-trading-removed-20260616/sim_tables_dump.sql` — 6 表数据（142 条 INSERT）
- `backups/sim-trading-removed-20260616/sf_schema_full.sql` — sf schema 完整 DDL
- 恢复命令：`psql -d supremeformless -f sf_schema_full.sql && psql -d supremeformless -f sim_tables_dump.sql`

### 定时任务（Hermes cron，已 remove）

| Job ID | 时间 | 名称 |
|---|---|---|
| `a10a7f2d-8f9c-46a4-9a5e-4deab507e35a` | `30 9 * * 1-5` | QMT模拟盘-早盘买入 |
| `f9cef12c-191f-4fcd-afd8-626b83d6fa72` | `30 11 * * 1-5` | QMT模拟盘-午间持仓报送 |
| `6ff88ff7-c0c1-4204-a933-16d930341987` | `0 15 * * 1-5` | QMT模拟盘-收盘持仓报送 |

- 对应 cron 脚本 `scripts/cron/no_agent/{job_id}.sh` 已删
- 系统 `crontab` 里 `# === QMT 模拟盘交易调度 ===` 注释块已清（crontab 无实际执行行）

### 代码（整个 `qmt/` 模块 + 纯模拟盘脚本 + 测试）

- `skills/SupremeFormless/qmt/` — 整个模块目录（sim_trader / qmt_trader / qmt_snapshot / qmt_position_source / scripts/ / strategies/）
- `scripts/run_market_guard.py` — 模拟盘盘中风控（读写 sf.live_trading_pool）
- `scripts/intraday_price_guard.py` — 模拟盘盘中价格守护（读写 sf.live_trading_pool）
- `scripts/refresh_portfolio_holdings.py` — 同步 sf.live_trading_pool（纯模拟盘写入）
- `tests/test_sim_morning_trade.py` / `tests/test_qmt_snapshot_cash.py` — 模拟盘测试
- `skills/SupremeFormless/supremeformless.db` / `data/supremeformless.db` — 空的占位 .db 文件

## 代码降级处理（保留文件，改为表/模块不存在时跳过）

| 文件 | 处理方式 |
|---|---|
| `backtest/run_all_strategies.py` | 第 35 行顶层 import 改 try/except；第 965 行 `sf.live_trading_pool` 查询加 `_table_exists` 守卫；新增 `_table_exists` helper |
| `scripts/preflight_check.py` | `_probe_qmt_positions` 的 qmt import 改 try/except，失败返回"已退役" |
| `scoring/pool/promote_recommend_to_live.py` | `main()` 早退：表不存在时 return 0（推荐池产出仍保留，不再推入模拟盘） |
| `scripts/send_full_report_with_backup.py` | qmt import 改 try/except；`fetch_live_trading_pool` 加 `to_regclass` 守卫（表不在返回空）；v_pool_score_summary 查询已有 except→stock_score 回退链 |
| `scripts/chicang_night_review.py` | qmt import 改 try/except；get_cash_from_db 为 None 时走 portfolio_cash_balance 回退 |
| `modules/__init__.py` | 移除 qmt import 尝试，直接置 None；`__all__` 移除 qmt 符号 |
| `mcp/db.py` | DEFAULT_WHITELIST 移除 `sf.live_trading_pool` |
| `core/__main__.py` | 健康检查移除 sf.live_trading_pool 计数（避免掩盖 public 表计数） |
| `analysis/hindsight/outcome_tracker.py` | 原有 `_table_exists` 守卫，无需改 |
| `analysis/fused_report/fetcher.py` | 原有 try/except 降级，无需改 |
| `mcp/qmt.py` / `mcp/tools.py` | import 的是 mcp 自己的子模块，不受影响；3 个 qmt MCP 工具保留但会返回 SOURCE_UNAVAILABLE |

## 遗留点处理（2026-06-16 已全部清理）

### 1. `public.v_pool_score_summary` 视图被级联删除 — ✅ 已处理

该视图 JOIN 了 `sf.live_trading_pool`，删表时被 CASCADE 删除，DDL 未版本化。
- `send_full_report_with_backup.py` 的 `fetch_scores` 已**移除整个视图查询块**，评分数据直接从 `public.stock_score` 读取，不再依赖视图。

### 2. `send_full_report` 报告数据源 — ✅ 已处理

此前报告把数据源"统一为 live_trading_pool，废弃 portfolio_holding"。
- 死代码 `fetch_holdings`（也查模拟盘）已重写为读 `public.portfolio_holding`。
- 死代码 `fetch_live_trading_pool` 已删除。
- `generate_report()` 改用 `fetch_holdings`，"实盘股票池（QMT账户）"标题改为"持仓股票池"。
- 报告现金改用 `portfolio_cash_balance`（不再依赖 `qmt.qmt_snapshot.get_cash_from_db`）。
- 实测：`fetch_holdings` 从 `public.portfolio_holding` 读出 2 条主公持仓（领益智造、捷佳伟创）。

### 3. `backtest_buy_strategy.py` 硬崩溃 — ✅ 已处理

被 `hindsight_s73_cron` 引用为默认回测脚本，3 个 `qmt.strategies` import 是未保护的顶层 import。
- 3 个 import 改为 try/except 降级（`_QMT_STRATEGIES_AVAILABLE` 标志）。
- `main()` 入口：qmt 不可用时打印退役提示并 `exit(0)`（hindsight cron 子进程会记录"跳过"而非"失败"）。

### 4. MCP 模拟盘工具 — ✅ 已处理

`mcp/tools.py` 注册的 3 个模拟盘工具已移除：
- `portfolio.position.get`（handler 查 sf.live_trading_pool）
- `qmt.cash.get`（handler 查 sf.trade_records）
- `market.quote.get`（handler 经 `_positions` 间接查 sf.live_trading_pool）
- 对应的 `from .qmt import ...` 顶部 import 也已删除。
- `mcp/tools.py` 现仅保留 3 个工具：`research.report.search` / `research.report.fetch` / `db.query`。

### 5. `preflight_check.py` 模拟盘检查 — ✅ 已处理

- `_probe_qmt_positions`：qmt 不可用时返回 `(True, '已退役', [])`，不再误报失败。
- `_check_qmt_positions_consistency`：`qmt_map` 为空时跳过，返回"已退役"。
- `_check_today_strategy`：从 sources 移除 `sf.morning_plan`（已删表）。
- 顺带修复预先存在的 bug：`modules.realized_pnl` 路径改为正确的 `modules.pnl.realized_pnl`。
- preflight 模拟盘相关 3 项检查现在全部 ✓（"今日无策略记录"是非交易时段正常业务状态，与模拟盘退役无关）。

## 保留完好（绝未触碰）

- `public` schema 全部 177 张 base table（stock_trades 2682 / portfolio_holding 15 / stock_pool 2474 / pool_recommend 28 / pool_candidate 298 / stock_operation_log 658 等）
- `sf` schema 剩余 7 张情绪/数据源表（market_sentiment_daily / stock_social_sentiment / sentiment_crawl_batch* / data_source_health / ths_member_sync_failures / market_sentiment_fused）
- `hindsight` schema 全部 12 张表
- 所有评分、选股、回测（基于 public schema）的能力

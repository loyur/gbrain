---
name: supremeformless-analysis
description: 当需要处理 SupremeFormless 回望体系（hindsight）的决策日志、交易结果追踪、差距分析、策略评估、反馈闭环或复盘报告的分析层任务时使用。
---

# 回望体系（Hindsight）分析反馈模块

> `hindsight` 负责把研究假设、评分信号、模拟盘交易、结果偏差和策略表现串成全链路闭环。
> 它只做分析与记录，不直接执行交易。

## 架构概览

```
研究假设(S1) → 评分/信号(S2-S4) → 回测验证(S3) → 模拟盘买入(S5，需verified_score达标)
     ↑                                                    ↓
  补实验任务(S7→S3) ← 复盘结论(S6) ← 模拟盘结果/偏差分析(S6)
```

- **事实层**：`hindsight` DB schema（9 张核心表 + 3 个 view），追踪从假设到复盘的完整链路
- **验证层**：`analysis/hindsight/` 四个模块（outcome_tracker / gap_analyzer / strategy_evaluator / report）
- **双评分**：`artifact_score`（初始信号）→ `verified_score`（经验证后确认）
- **迁移路径**：旧 `analysis/feedback/` 已改为 shim 转调 `analysis/hindsight/`

## 核心链路

### DB schema（hindsight）

| 表 | 职责 |
|---|---|
| `hindsight_claim` | 全链路追踪主表，一个 claim = 一个完整研究假设→复盘的跟踪记录 |
| `hindsight_evidence` | 证据记录（研报引用、资讯、知识库召回） |
| `hindsight_artifact` | 产物记录（代码、图表、回测输出、日报告） |
| `hindsight_score` | 评分记录（双评分：artifact_score + verified_score） |
| `hindsight_decision` | 交易决策记录（买入/卖出决策） |
| `hindsight_validation` | 验证记录（偏差分析、归因、复盘结论） |
| `hindsight_trade_link` | 回望记录与模拟盘交易的关联 |
| `hindsight_task` | 补实验任务（S7→S3 闭环） |
| `hindsight_migration_map` | 旧数据迁移映射 |

### 关键 View

| View | 用途 |
|---|---|
| `v_hindsight_latest_score` | 最新双评分聚合 |
| `v_hindsight_trade_gate` | 模拟盘买入门禁（检查 verified_score） |
| `v_legacy_decision_records` | 旧 DecisionRecord 兼容视图 |

## 输入

- 研究假设与评分信号：`core/hindsight.py`（HindsightStore）
- 结果数据与仓位快照：`analysis/hindsight/outcome_tracker.py`
- 目标评分池与调仓清单：`analysis/hindsight/gap_analyzer.py`
- 回溯周期与样本范围（可选）：分析周期、对比基准、异常事件窗口

## 输出

- 全链路追踪数据：写入 `hindsight` schema
- 决策偏差报告：差距、归因、建议项
- 复盘文档：Markdown 用于日报与策略复盘
- 补实验任务：自动生成，走 cron 推送
- 可执行改进建议：仅供 `scoring/backtest/qmt` 模块复核，不直接改动交易动作

## 禁止事项

- 不在此模块直接改写 `qmt`、`scoring`、`portfolio_pool` 的交易/阈值参数
- 不将单一失误样本外推为全局策略规则，需先回传 `backtest`
- 不跳过数据新鲜度检查就做偏差归因
- 不自动执行补实验任务（需主公确认）

## 入口

| 路径 | 职责 | 状态 |
|---|---|---|
| `core/hindsight.py` | HindsightStore CRUD（事实层核心） | ✅ 新建 |
| `core/feedback.py` | 旧 DecisionRecord 兼容层（DB → JSONL fallback） | ✅ 改造 |
| `analysis/hindsight/outcome_tracker.py` | 结果追踪（写入 hindsight_validation） | ✅ 新建 |
| `analysis/hindsight/gap_analyzer.py` | 偏差分析（写入 hindsight_validation.metrics） | ✅ 新建 |
| `analysis/hindsight/strategy_evaluator.py` | 策略评估（写入 hindsight_task） | ✅ 新建 |
| `analysis/hindsight/report.py` | 复盘报告生成 | ✅ 新建 |
| `analysis/feedback/*.py` | 旧路径 shim（转调回望模块） | ✅ 保留 |
| `analysis/correlation.py` | 热点关联 | 旧模块 |

## 双评分体系

| 维度 | artifact_score | verified_score |
|---|---|---|
| **生成时机** | 评分/信号产生时 | 经验证层后 |
| **数据源** | LLM 评分、策略信号 | 回测偏差分析、模拟盘结果 |
| **穿透交易** | ❌ 不可直接引流到模拟买入 | ✅ 达标后才允许买入 |
| **更新方式** | 新信号覆盖 | 验证结果加权更新 |

## 模块树

```
analysis/
  |-- hindsight/          ← 新回望体系（主路径）
  |   |-- outcome_tracker.py
  |   |-- gap_analyzer.py
  |   |-- strategy_evaluator.py
  |   `-- report.py
  |-- feedback/           ← 旧路径 shim → hindsight/
  |   |-- decision_log.py
  |   |-- outcome_tracker.py
  |   |-- gap_analyzer.py
  |   |-- strategy_evaluator.py
  |   `-- feedback_report.py
  |-- correlation.py
  `-- __init__.py
```

## 脚本

| 脚本 | 职责 | 状态 |
|---|---|---|
| `scripts/hindsight_cron.py` | 回望日报 cron（DB 查询 → 飞书推送） | ✅ 新建 |
| `scripts/hindsight_migrate_legacy.py` | JSONL 旧数据迁移到 hindsight schema | ✅ 新建 |
| `scripts/feedback_cron.py` | 旧反馈 cron（转调 hindsight_cron） | ✅ 改造 |
| `scripts/chicang_night_review.py` | 持仓夜间复盘（保留，接入新体系） | 待改造 |

## Check

- [ ] 已明确分析对象：单票、组合、策略或报告。
- [ ] 已区分事实、推断和建议（artifact vs verified 双评分）。
- [ ] 建议进入执行前需再路由到 `qmt` 或 `backtest` 并确认权限。
- [ ] 数据已写回 `hindsight` schema 并 commit。

## 核验清单

- [ ] 当前分析是否使用了完整输入路径（假设、评分、执行、结果四段齐备）
- [ ] 分析样本与时间窗口有可复核边界说明
- [ ] 输出建议未直接包含可执行交易动作
- [ ] 补实验任务已写入 `hindsight_task` 且标记了 source_type

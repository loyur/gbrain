---
name: supremeformless-modules-operations
description: 当需要进行持仓生命周期、仓位查询、风控参数、交易规则、通知与报表辅助时使用；不做行情采集、模型决策、实盘委托动作。
---

# Operations 子模块

`operations` 承载与持仓生命周期与交易执行前后动作相关的纯业务工具，目标是把交易动作从策略层剥离为可复用运维能力。

## 职责

- `db.py`：最底层交易记录 API（幂等写入、现金更新、持仓查询）；
- `position_manager.py`：持仓、现金、总资产与仓位权重查询。
- `position_lifecycle.py`：持仓状态流转（待确认/持有/出场）与时间线追踪。
- `trading_rules.py`：止损止盈规则的数值判定（兼容旧参数调用方式）。
- `pre_trade_checks.py`：买入前检查清单生成。
- `stop_loss_config.py`：止盈止损参数加载与持久化。
- `notify.py`、`email_reporter.py`、`markdown_email.py`：通知与内容格式化。
- `position_cycle_analyzer.py`：持仓周期探测与收益归因分析。
- 其余支持文件：`sheets_append.py`、`no_chase_commits.py`、`position_operation_log.py` 提供辅助报表与治理能力。

## 入口

- `modules/operations/db.py` <!-- verified: file still exists at modules/operations/db.py (also at mcp/db.py) -->
- `modules/operations/position_manager.py` <!-- verified: file exists -->
- `modules/operations/position_lifecycle.py` <!-- verified: file exists -->
- `modules/operations/trading_rules.py` <!-- verified: file still exists at modules/operations/trading_rules.py (also at scripts/trading_rules.py) -->
- `modules/operations/pre_trade_checks.py` <!-- verified: file exists -->
- `modules/operations/stop_loss_config.py` <!-- verified: file exists -->
- 包入口：`modules.operations`（`__init__.py`）

## 输入

- 交易账务类：
  - `record_trade(...)` / `update_cash_balance(...)` / `get_holdings()`：交易标的、类型、数量、价格、日期等。
- 仓位类：
  - `get_all_holdings()`、`get_cash_balance()`、`get_total_assets()`、`update_realtime_prices(holdings, price_map)`：持仓与行情快照。
- 风控类：
  - `build_buy_checklist(ctx)`：行情与账户状态快照。
  - `check_stop_profit(...)`：当前价、成本、最高值、可选 MA/Bias 上下文。
  - `calc_position_size(...)`、`get_dynamic_stop_price(...)`：风控参数与止损线。
- 生命周期类：
  - `transition_position(...)`、`get_position_status(...)`、`get_position_timeline(...)`：持仓状态与事件时间线。
- 通知类：
  - `send_notification(...)`、`send_feishu_message(...)`、`format_html_report(...)`、`send_daily_report(...)`。

## 输出

- 仓位/现金/资产查询接口输出字典与列表，供上游 `scoring/portfolio/monitor` 直接消费。
- `pre_trade_checks` 与 `trading_rules` 输出可直接映射为禁止条件、建议仓位、止损线与动作结论。
- `position_cycle_analyzer.analyze_cycle(...)` 输出结构化周期指标（用于复盘与行为优化）。
- 通知接口返回执行成功布尔值（不影响主流程失败恢复）。

## 禁止事项

- 不在此层实现行情采集、模型推断与策略选股决策主逻辑。
- 不直接提交 QMT 委托或修改风控参数以外的执行动作。
- 不跨越脚本层（`scripts`）触发长期任务；该层仅提供能力，不承担调度。
- 任何现金/仓位写入必须伴随幂等策略或明确交易来源，避免重复入账。

## 验证清单

- [ ] `db.record_trade` 使用 `idempotency_key`，重复执行可安全无害。
- [ ] `position_manager` 与 `trading_rules` 的返回在缺失行情字段时有降级行为，不抛异常。
- [ ] `get_dynamic_stop_price` 与 `check_stop_profit` 的阈值来源一致（回退到配置/默认常量）。
- [ ] 生命周期状态变更有时间线可追踪（`position_lifecycle`）。
- [ ] 通知失败不应阻塞主流程核心计算，必须有异常边界。


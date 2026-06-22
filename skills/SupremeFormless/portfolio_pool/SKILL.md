---
name: supremeformless-portfolio-pool
description: 当需要处理 SupremeFormless 主公持仓账户、人工买卖记录、持仓股票池、现金余额、成本、carry 状态机、已了结盈亏或账务回填时使用。
---

# 主公持仓账户模块

`portfolio_pool` 管理主公指令驱动的持仓账户。QMT 实盘已下线（2026-05-21），旧模拟盘使用本地 `sf` schema。

## 职责

- 按主公明确指令记录买入、卖出、清仓、回填。
- 维护 `public.portfolio_holding`、`public.stock_trades`、`public.portfolio_cash_balance`。
- 处理交易成本、日内买回 carry、已了结盈亏和现金变动。
- 提供持仓股票池只读查询和账务完整性检查。

## Canonical 数据源

| 表 | 用途 |
|---|---|
| `public.portfolio_holding` | 股票持仓结构，含股数、成本、现价、浮盈 |
| `public.portfolio_cash_balance` | 现金余额，固定 `ts_code='FUND_CASH'` |
| `public.stock_trades` | 买卖流水，append-only |
| `public.stock_operation_log` | 操作日志，由 canonical 脚本维护 |
| `public.portfolio_capital_events` | 已了结盈亏、提取盈利等资金事件 |

Database：`supremeformless`。不得再引用旧版技能名作为入口。

## T+0 成本逻辑

同一天同只股票先卖后买（或先买后卖），成本计算方式：

```
旧持仓总成本 = 旧股数 × 旧成本单价
当日净投入 = Σ(买入金额) - Σ(卖出金额)
新总成本 = 旧持仓总成本 + 当日净投入
新成本单价 = 新总成本 / 新股数
```

核心原则：**日内买回继承卖出时的浮亏/浮盈**，新成本不是简单的买入均价，而是包含当天已锁定盈亏后的综合成本。`scripts/record_trade.py` 已内置此逻辑，无需手动计算。

### 边界场景：卖出大头 + 剩小零头（主公 2026-06-17 判定合理）

旧持仓卖出大头、剩余 N 股小零头（如 113600 → 100），剩余股 cost = (旧总成本 − 卖出入账) / 剩余股数，**承担当日已实现亏损的全摊销**。

**实战**（002600.SZ 领益智造 113600@16.0842 → 卖 113500@15.72 入账 1,783,087.02 含费扣）→ 剩 100 股 cost = **440.78**，承担浮亏 −42,470.68 的全摊销；将来卖 100 股时 PnL 一次性"洗掉"。

**主公 2026-06-17 判定合理**——后续类似边界不再标异常、不再建议白虎复核公式。详见 `references/record-trade-cost-boundary-2026-06-17.md`（边界示例 + Pitfall）。

## 持仓查询（只读）

主公要求"列持仓 / 看看当前持仓"时：

1. 拉基础持仓：
   ```sql
   SELECT ts_code, name, shares, cost_price, status, buy_date::date, sell_date::date, update_time
   FROM public.portfolio_holding
   WHERE status IN ('active','pending_close')
   ORDER BY update_time DESC NULLS LAST, id DESC;
   ```
2. **现价**默认调用 `SupremeFormless.core.realtime_quote.get_realtime_quotes(codes)` 批量拉实时（主公 2026-06-15 明确）。**不要**直接读 `portfolio_holding.current_price`（陈旧/可能不刷新）。
3. 浮盈浮亏现算：`(current_price - cost_price) * shares` 和 `(current_price / cost_price - 1) * 100%`，不依赖表里的 `pnl` / `pnl_pct` 字段。
4. `pending_close` 状态行（T+0 已卖未交割）单独标注，不计入 active 持仓；与历史 `closed` 行（已了结）也分开呈现。
5. 多只股票批量拉现价时一次性调 `get_realtime_quotes(list)`，避免逐只调用拖慢。

### Pitfall — 现价必须用 SF realtime_quote（不要用 portfolio_holding.current_price）

- ❌ 用 `portfolio_holding.current_price` —— 字段更新由 cron 异步驱动，可能延迟数小时甚至隔日；主公 2026-06-15 明确纠正过："下次你调用 supremeformless 的实时行情模块查询啊"
- ✅ 默认 `from skills.SupremeFormless.core.realtime_quote import get_realtime_quotes`；pytdx 主路径失败自动 fallback 腾讯财经 HTTP
- 输出统一格式：`{code, name, price, prev_close, open, high, low, volume, amount, change, change_pct, time}`，调用方无需感知底层
- 调用失败应**显式标注**"实时价缺失"，不得静默用 cost_price 替代（违反 `supremeformless-core` 规则："实时行情失败时应显式报错或降级标注，不得静默用成本价替代"）

## 写入入口

人工账务写入必须通过：

```bash
cd /Users/loyuruan/.hermes/skills/SupremeFormless
./venv/bin/python scripts/record_trade.py \
  --ts-code 300474.SZ \
  --name 景嘉微 \
  --action sell \
  --shares 9200 \
  --price 60.577 \
  --trade-time "2026-03-25 09:39:00"
```

禁止在会话、临时脚本、psql 中直接 `INSERT` / `UPDATE` / `DELETE` 账务表。

## 核心规则

- 交易费率、印花税、carry 规则以 `references/accounting_rules.md` 为准。
- 15:00 前卖出后买回同股，优先消耗 pending carry，不立即确认 realized pnl。
- 15:00 后仍空仓，carry 才转为已了结盈亏事件。
- `stock_trades` 只增不减；回填只能走明确允许的 backfill 脚本。
- Agent 不得自行推断买卖、修改股数、成本或现金。
- 4 种标准 `trade_type`：**买入**、**融资买入**、**卖出**、**融资平仓**。
  - `record_trade.py --action margin-sell` 或 `融资平仓` → `fund_source=margin` → 卖出时优先偿还融资负债。
  - `realized_pnl.py` 卖出侧：若 `margin_repaid > 0` 则自动标记为「融资平仓」，否则为「卖出」。

## 核验清单

- [ ] 已确认任务属于主公持仓账户，而非模拟盘。
- [ ] 股票代码带 `.SH` / `.SZ` / `.BJ` 后缀。
- [ ] 买卖方向、股数、价格、时间来自主公明确指令。
- [ ] 账务写入走 `scripts/record_trade.py`，没有手写 raw SQL。
- [ ] 涉及成本/carry/已了结盈亏时已读取 `references/accounting_rules.md`。

## 输入

- 指令与核对参数：`ts_code`、买卖方向、股数、价格、时间
- 账务上下文：现有 `public.portfolio_holding`、`public.stock_trades`、`public.portfolio_cash_balance`
- 交易回填：历史成交、已了结盈亏、pending carry 条件与时间
- 风控约束：账户现金与仓位限制

## 输出

- 记账结果：交易流水 `public.stock_trades`（append-only）
- 持仓更新：`public.portfolio_holding`、`public.portfolio_capital_events`
- 资金与归因：`public.portfolio_cash_balance`、`public.stock_operation_log`

## 禁止事项

- 禁止临时手工改库（不允许直接 `INSERT` / `UPDATE` / `DELETE`）
- 禁止跳过 `record_trade.py` 做账务回填
- 禁止将主公持仓口径用于模拟盘链路

## 核验清单（高优先）

- [ ] 指令路径是 `scripts/record_trade.py`，且记录了 source trade id / 幂等信息。
- [ ] 成本、carry、买回规则有对应 accounting 规则来源。
- [ ] 同一笔交易在重试情况下不会重复记账。

---

## 主公指令触发器：「持仓操作：」

主公消息以「持仓操作：」开头（如 "持仓操作：2026-06-16，15.271 卖出 领益智造 113600股"）= 标准化买入/卖出/清仓录入触发器。处理流程：

1. **格式解析**：`日期 + 价格 + 动作（买/卖）+ 股票名 + 股数`（可选 notes）
2. **代码转换**：用股票名查 ts_code（如 领益智造 = 002600.SZ）—— **必须用 6 位纯代码 + canonical `--ts-code` 参数传入**，**禁止**只传 6 位代码让脚本自动加后缀（见下方 Pitfall 1）
3. **必须走 canonical 脚本**（`skills/SupremeFormless/scripts/record_trade.py --ts-code ...`），**禁止**直接 Python+psycopg 改 `portfolio_holding` / `stock_trades` / `portfolio_cash_balance`（见下方 Pitfall 2）
4. **T+0 处理**：15:00 前卖出后买回同股，走脚本内置 T+0 逻辑——cost = 旧 cost + (买价 - 卖价)，脚本自动查 closed 旧持仓 + INSERT 新 active；**不**需要大象手工干预 portfolio_holding 状态
5. **memory 铁律**："cost_price 是基础成本不做T覆盖；清仓股票从 holding 清理"

---

## Pitfalls

### Pitfall 1 — record_trade.py 有 2 个版本，必须用 canonical（2026-06-16 实战）

**坑**：`~/.hermes/scripts/record_trade.py`（旧版，约 Jun 11）和 `skills/SupremeFormless/scripts/record_trade.py`（canonical，参数化）**并存**。旧版用**位置参数 + 自动加 `.SZ`/`.SH`**（line 171：`ts_code = f"{code}.SZ" if code.startswith('00') or code.startswith('30') else f"{code}.SH"`）；canonical 用 `--ts-code` 完整传入。

**真实事故**（2026-06-16 大象违规）：
- 大象调 `~/.hermes/scripts/record_trade.py sell 002600.SZ 领益智造 113600 15.271 "清仓"`
- 旧脚本 line 171 把 `002600.SZ` 当作 code，再加 `.SZ` → `ts_code='002600.SZ.SZ'`
- 查 `portfolio_holding WHERE ts_code='002600.SZ.SZ'` 找不到 → 报"无可卖持仓，仅记录交易"
- **stock_trades 写入错条**（ts_code='002600.SZ.SZ'），但 portfolio_holding 状态未更新
- 大象被迫用 Python+psycopg DELETE 错条 + 直接 UPDATE portfolio_holding 状态 → **违反 skill 自身的"禁止临时手工改库"规则**

**修法**——大象/agent 录入交易时：
1. **永远用 canonical**：`skills/SupremeFormless/scripts/record_trade.py --ts-code 002600.SZ --name 领益智造 --action sell --shares 113600 --price 15.271 --trade-time "2026-06-16"`
2. **不要**用 `~/.hermes/scripts/record_trade.py`（旧脚本位置参数风格 + 自动加 .SZ bug）
3. **如果错用了旧脚本**：立刻 `DELETE FROM public.stock_trades WHERE ts_code LIKE '%.SZ.SZ' OR ts_code LIKE '%.SH.SH'`（删除错条）+ 用 canonical 重跑
4. **保留 `~/.hermes/scripts/record_trade.py` 的存在**（主公可能用它的旧风格触发），但**大象/agent 默认走 canonical**

### Pitfall 2 — 大象/agent 禁止直接改账务表（`portfolio_holding` / `stock_trades` / `portfolio_cash_balance`）

**坑**：canonical `record_trade.py` 出 bug / 不支持新场景时，大象/agent **不能**直接用 Python+psycopg `INSERT` / `UPDATE` / `DELETE` 账务表——即使结果"看起来对"。

**症状**：
- 大象直接 UPDATE `portfolio_holding.status='active'` 撤销清仓标记，绕过 T+0 逻辑 → 后续 buy 走"加仓"分支（不是 T+0 继承），shares 翻倍
- 大象直接 DELETE 错条 → 失去 append-only 的交易审计链
- 大象直接 INSERT 一条手工账务 → 与 `stock_operation_log` 不一致 → 报表对不上

**修法**：
1. **永远通过 `record_trade.py` 写入**——脚本会自动维护 `stock_operation_log` + `portfolio_cash_balance` 一致性
2. **如果脚本出 bug** → 派青龙/朱雀修脚本，**不**大象自己 workaround
3. **如果必须手工改**（如紧急回填历史成交）→ 派独立 backfill 任务 + 显式 commit message + 触发主公确认
4. **核验**：session 结束前 `git log --oneline -- 'scripts/record_trade.py'` 确认脚本未被 inline 修改

### Pitfall 3 — record_trade.py 删除/修复错条：用 canonical 重跑，不用 Python+psycopg 手动

**坑**：当大象误用错版脚本生成了错条（如 `002600.SZ.SZ`），**修法**不是用 Python+psycopg 手动 DELETE + UPDATE，而是：

**修法**：
1. 用 canonical 脚本重跑同一条交易（自动覆盖/对齐状态）
2. 如果脚本做不到（如 ts_code 错到无法匹配任何记录），才用 Python+psycopg DELETE 错条 + INSERT 正确条，**显式标注** "错条清理"
3. 删完立即 git log 检查无未提交改动（账务操作不该留 git 痕迹——除非改了 `record_trade.py` 脚本本身）



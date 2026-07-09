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

核心原则：**日内买回继承卖出时的浮亏/浮盈**，新成本不是简单的买入均价，而是包含当天已锁定盈亏后的综合成本。`skills/SupremeFormless/scripts/record_trade.py` 已内置此逻辑，无需手动计算。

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

禁止在会话、临时脚本、psql 中直接 `INSERT` / `UPDATE` / `DELETE` 账务表（交易类操作）。成本修正（Master 确认 cost_price 校正）不属于交易录入，不受此限制——详见下方「成本修正」章节。

## 成本修正（Master 确认 cost_price 校正）

**与交易录入不同**。当主公明确给出"把 X 的 cost_price 改成 Y"的指令（非触发 trade 动作），属于合法的 Master 直接成本修正，不受"禁止手工改库"规则的约束。

### 触发条件

- 主公消息直接包含"更新/修正/改成/确认 cost_price 为 X"等明确数字指令
- 不是"持仓操作："标准格式（买卖交易）
- 主公已明确确认数值（可能来自 T+0 偏差回溯、手工核算纠正等场景）

### 执行流程

1. **确认指令来自主公明确值** —— 禁止自行计算或推断 cost_price
2. **使用 Python+psycopg 临时脚本**（一次性，执行完删除）：
   ```python
   # UPDATE portfolio_holding
   cur.execute(
       "UPDATE public.portfolio_holding SET cost_price = %s, update_time = NOW() "
       "WHERE ts_code = %s AND status = 'active';",
       (cost_price, ts_code)
   )
   
   # INSERT stock_operation_log 留审计记录
   cur.execute(
       "INSERT INTO public.stock_operation_log "
       "(ts_code, operation_type, price, shares, trade_fee, trade_time, notes) "
       "VALUES (%s, 'cost_correction', 0, 0, 0, NOW(), %s);",
       (ts_code, f"Master 确认成本修正: {name} cost→{cost_price}")
   )
   ```
3. **必须 INSERT stock_operation_log** —— 否则后续审计链条断裂
4. **commit + 核验** —— SELECT 持仓确认生效
5. **删除临时脚本** —— 不留残余文件

### ⚠️ stock_operation_log 非交易 INSERT 必填字段

`stock_operation_log` 表对非交易（cost_correction 等）日志同样有 NOT NULL 约束：

| 字段 | 成本修正填法 | 原因 |
|---|---|---|
| `price` | `0` | 非交易操作，无成交价 |
| `shares` | `0` | 非交易操作，无股数变动 |
| `trade_fee` | `0` | 非交易操作，无费用 |
| `trade_time` | `NOW()` | 必填 NOT NULL，用当前时间 |
| `notes`（✅ 不是 `details`） | 描述修正内容 | 审计跟踪的关键 |

**常见错误**：
- ❌ 用 `details` 列名（不存在）→ `UndefinedColumn`
- ❌ 漏填 `price` / `shares` / `trade_fee` / `trade_time` → `NotNullViolation`

### 边界：与 Pitfall 2（禁止手工改库）的关系

| 场景 | 是否允许直接 SQL | 理由 |
|---|---|---|
| 交易录入（买卖/清仓） | ❌ 必须走 `record_trade.py` | 脚本维护 T+0、carry、现金一致性 |
| Master 确认 cost_price 修正 | ✅ 允许直接 UPDATE | 非交易操作，无一致性问题；主公明确值 |
| 回填历史交易 | ❌ 必须走 backfill 脚本 | 保持交易流水 append-only |
| 修复 record_trade.py bug 造成的错账 | ❌ 派青龙/朱雀修脚本 | 不能绕过脚本逻辑 |

## 核心规则

- 交易费率、印花税、carry 规则以 `references/accounting_rules.md` 为准。 <!-- verified: file exists at references/accounting_rules.md -->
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
- [ ] 账务写入走 `skills/SupremeFormless/scripts/record_trade.py`，没有手写 raw SQL。
- [ ] 涉及成本/carry/已了结盈亏时已读取 `references/accounting_rules.md`。 <!-- verified: file exists -->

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

- [ ] 指令路径是 `skills/SupremeFormless/scripts/record_trade.py`，且记录了 source trade id / 幂等信息。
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

### 6 — 4 种 trade_type + margin 类必显式 `--fund-source margin`（2026-06-23 实战）

主公口头"买入/卖出"≠ canonical `--action` 全部 4 种，必须按主公原意映射：

| 主公口头 | canonical `--action` | `--trade-type` 别名 | `--fund-source` |
|---|---|---|---|
| "买入" / "建仓" / "加仓" | `buy` | `买入` | `auto`（默认自有） |
| "融资买入" / "融资建仓" | `margin-buy` | `融资买入` | **`margin`（必显式）** |
| "卖出" / "减仓" / "清仓" | `sell` | `卖出` | `auto` |
| "融资平仓" / "卖券还款" | `margin-sell` | `融资平仓` | **`margin`（必显式）** |

**margin 类必显式 `--fund-source margin`**：脚本 line 169-171 对 margin-buy/margin-sell 自动设 `fund_source='margin'`，但**显式传参更稳**——`auto` 默认先消耗自有资金 → 首笔 margin-buy 时 `margin_delta=0`、融资负债不增（违反主公意图 + 6-23 实战铁律）。

```bash
# 融资买入 canonical 命令模板（6-23 奥特维 688516.SH 5500股 @55.76 实战）
cd /Users/loyuruan/.hermes/skills/SupremeFormless && \
./venv/bin/python scripts/record_trade.py \
  --ts-code 688516.SH \
  --name 奥特维 \
  --action margin-buy \
  --shares 5500 \
  --price 55.76 \
  --trade-time "2026-06-23 09:30:00" \
  --fund-source margin
```

---

## Pitfalls

### Pitfall 1 — record_trade.py 有 2 个版本，必须用 canonical（2026-06-16 实战）

**坑**：`~/.hermes/scripts/record_trade.py`（旧版，约 Jun 11，已废弃）和 `skills/SupremeFormless/scripts/record_trade.py`（canonical，参数化）并存。旧版用**位置参数 + 自动加 `.SZ`/`.SH`**（line 171：`ts_code = f"{code}.SZ" if code.startswith('00') or code.startswith('30') else f"{code}.SH"`）；canonical 用 `--ts-code` 完整传入。

**真实事故**（2026-06-16 大象违规）：
- 大象调 `~/.hermes/scripts/record_trade.py sell 002600.SZ 领益智造 113600 15.271 "清仓"`
- 旧脚本 line 171 把 `002600.SZ` 当作 code，再加 `.SZ` → `ts_code='002600.SZ.SZ'`
- 查 `portfolio_holding WHERE ts_code='002600.SZ.SZ'` 找不到 → 报"无可卖持仓，仅记录交易"
- **stock_trades 写入错条**（ts_code='002600.SZ.SZ'），但 portfolio_holding 状态未更新
- 大象被迫用 Python+psycopg DELETE 错条 + 直接 UPDATE portfolio_holding 状态 → **违反 skill 自身的"禁止临时手工改库"规则**

**修法**——大象/agent 录入交易时：
1. **永远用 canonical**：`skills/SupremeFormless/scripts/record_trade.py --ts-code 002600.SZ --name 领益智造 --action sell --shares 113600 --price 15.271 --trade-time "2026-06-16"`
2. **不要**用旧脚本位置参数风格
3. **如果错用了旧脚本**：立刻 `DELETE FROM public.stock_trades WHERE ts_code LIKE '%.SZ.SZ' OR ts_code LIKE '%.SH.SH'`（删除错条）+ 用 canonical 重跑
4. **旧版脚本仍保留**（主公可能用它的旧风格触发），但**大象/agent 默认走 canonical**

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
4. **核验**：session 结束前 `git log --oneline -- skills/SupremeFormless/scripts/record_trade.py` 确认脚本未被 inline 修改

### Pitfall 3 — record_trade.py 删除/修复错条：用 canonical 重跑，不用 Python+psycopg 手动

**坑**：当大象误用错版脚本生成了错条（如 `002600.SZ.SZ`），**修法**不是用 Python+psycopg 手动 DELETE + UPDATE，而是：

**修法**：
1. 用 canonical 脚本重跑同一条交易（自动覆盖/对齐状态）
2. 如果脚本做不到（如 ts_code 错到无法匹配任何记录），才用 Python+psycopg DELETE 错条 + INSERT 正确条，**显式标注** "错条清理"
3. 删完立即 git log 检查无未提交改动（账务操作不该留 git 痕迹——除非改了 `record_trade.py` 脚本本身）

### Pitfall 4 — 主公 trade_type 含混时大象必须 clarify，凭"买入"猜测必踩坑（2026-06-23 实战）

主公高频口误：在 "买入 / 融资买入" 之间切换（如 6-23 主公先发"买入 奥特维 5500股"，随即"我又打错了。是融资买入"）。如果大象按首次指令直接派工 → 落账后改口**只能用冲销+重录**，成本翻倍（同一笔 30 万融资买入要记 4 行：原 buy / 撤销 / margin-buy / 关联 carry）。

**修法**：
1. 主公消息以"持仓操作："开头时，如果**账户已有融资负债**（`portfolio_cash_balance.margin_debt > 0`）且动作词是模糊"买入 / 加仓"（不带"融资"），大象派工前**先 clarify**：
   > "买入 = 自有资金 / 融资买入 = 增加 margin_debt；当前融资负债 XXX,XXX 元，请确认。"
2. 派工 brief 模板必显式写 `--action` 和 `--fund-source` 两个 flag（不要省略后者）
3. 收到主公"我又打错了 / 改一下 / 修正"**在派工前回执前**：直接改 brief 重派（青龙 session 已建则 `--resume` 复用），不要让青龙跑完才发现 trade_type 错了
4. 派工后（账务已落）才发现 trade_type 错 → **不要**直接 UPDATE `stock_trades.trade_type` ——走 Python+psycopg 显式冲销（DELETE 错条 + INSERT 正条）+ 在 `stock_operation_log` 标"trade_type 错条冲销"

### trade_time 默认规则（2026-06-23 主公确立）

同日同标的同 trade_type 多笔交易，`--trade-time` 统一用 `10:00:00`（开盘 30 分钟）：
- 理由：09:30 集合竞价槽位拥挤（多只股同时成交） + 避免 1 分钟偏差争议（9:30 vs 9:31 对账务无影响但引起无谓核验）
- 大象派工 brief 默认 `--trade-time="2026-06-23 10:00:00"`，主公未指定时**不再询问**
- 例外：主公在指令中明确指定时间（如 "09:30 集合竞价"），按主公原意
- ⚠️ **幂等约束退避**：`stock_operation_log` 有 `(ts_code, operation_type, trade_time)` 唯一约束。同标的同秒已有同 `operation_type` 记录时，**默认时间自动递进秒数**（`10:00:00` → `10:00:01`），不需要询问主公。详见 Pitfall 8。

### Pitfall 7 — record_trade.py partial sell+buyback T+0 累加公式与 SKILL.md 描述不一致（2026-06-23 实战高测股份 4 笔 buyback 11.76-11.80 bug）

**症状**：T+0 模式下 6-23 高测股份 4 笔 buyback 11.76-11.80 共 78500 股合并 cost 实际 11.9791（buy 加权平均），丢失 6-22 末 cost 12.2526 继承。差 0.2735/股 × 128200 = 35,062.70 元浮亏被 buy 加权覆盖。

**根因**：
- 本 SKILL.md "T+0 处理" 段描述的累加公式（"cost = 旧 cost + (买价 - 卖价)"）只在 `_calculate_t0_buyback_cost`（realized_pnl.py line 554-572）实现，且仅在 `old_shares == 0`（全清后 buyback）时调用
- partial sell+buyback 分支（realized_pnl.py line 1167-1180）实际用 buy 加权公式：`(old_cost × old_shares + gross_buy_amount) / new_shares_after`
- 主公 6-23 实战场景：笔 1 (11.88 买 49700) 走 T+0 公式得 12.2801 ✓；笔 3-6 (11.76-11.80 买 78500) 走 buy 加权得 11.9791 ✗

**主公预期**（6-23 纠正）：
- T+0 模式下 cost 应该保持 6-22 末 cost（继承 T+0 浮亏），不是 buy 加权
- 5 笔 buyback 128200 合并 cost 应该 = 6-22 末 12.2526（继承 6-22 末 cost × 比例）
- 浮亏应反映在 cost 上（账面 vs 加权买价），不通过 buy 加权覆盖

**修法**（待朱雀研究方案 + 青龙改 record_trade.py 落地，2026-06-23 在跑）：
- A. **改 record_trade.py / realized_pnl.py**：partial sell+buyback 分支走 T+0 累加公式，每笔 buy cost 累加 (买价 - 加权卖价)，最终合并 cost = 6-22 末 cost
- B. **改本 SKILL.md** "T+0 处理" 段：更新为 buy 加权公式描述（与代码一致）。**不推荐**——违反主公预期
- 临时修正：直接 `UPDATE public.portfolio_holding SET cost_price=12.2526 WHERE ts_code='688556.SH' AND status='active'`（高后果账务账目修改，违反 Pitfall 2，**仅在主公明确"要修"+ 多次确认 + 白虎/青龙 LLM 不可用下**才用；优先走方案 A）

**影响范围**：
- 所有 partial sell+buyback 场景（old_shares > 0 + T+0 模式）当前 cost 偏低
- 6-22 / 6-23 已有交易是否需要回溯：等朱雀方案决定

### Pitfall 8 — stock_operation_log 幂等约束：同 (ts_code, operation_type, trade_time) 触发 UniqueViolation（2026-07-02 实战）

**坑**：`stock_operation_log` 表有唯一约束 `idx_stock_op_log_idempotency` 在 `(ts_code, operation_type, trade_time)` 三列上。当为同一只股票在同秒录两笔**同操作类型**的交易时，第二笔报：

```
psycopg.errors.UniqueViolation: duplicate key value violates unique constraint "idx_stock_op_log_idempotency"
DETAIL:  Key (ts_code, operation_type, trade_time)=(300840.SZ, buy, 2026-07-02 10:00:00) already exists.
```

**关键映射**（action → operation_type）：
- `margin-buy` → `buy`（与普通 `buy` 共用）
- `margin-sell` → `sell`（与普通 `sell` 共用）
- `sell` → `sell`
- `buy` → `buy`

**融资买入和普通买入在同秒会互相碰撞**，因为它们都落 `operation_type='buy'`。不同 `operation_type`（buy vs sell）不会碰撞。

**实战场景**（2026-07-02 酷特智能 1000@23.40）：当天已有 `buy` 记录 `10:00:00`（23.55）。再录 `margin-buy 1000@23.40` 用同时间戳 → UniqueViolation。

**修法**：
1. **录前侦查**——检查 `stock_operation_log` 已有 entry：
   ```sql
   SELECT trade_time, operation_type
   FROM stock_operation_log
   WHERE ts_code = '300840.SZ' AND trade_time::date = '2026-07-02'
   ORDER BY trade_time;
   ```
   确认目标秒无同 `operation_type` 记录。

2. **错开秒数**——默认 `10:00:00` 被占时按顺序递进秒数：
   - 第 1 笔：`--trade-time "2026-07-02 10:00:00"`
   - 第 2 笔：`--trade-time "2026-07-02 10:00:01"`
   - 第 3 笔：`--trade-time "2026-07-02 10:00:02"`
   秒数偏移足够避免约束碰撞，不用跳到分钟级。

3. **验证**——运行后确认新行：
   ```sql
   SELECT id, operation_type, shares, price, trade_time, shares_before, shares_after
   FROM stock_operation_log
   WHERE ts_code = '300840.SZ' AND price = 23.40;
   ```

4. **碰撞后**——`conn.rollback()` 自动回滚，账务无半写入。直接调秒重跑即可。

### 写入后核验 SQL

交易录入完成后，用以下 SQL 快速核验是否一致：

```sql
-- 核对持仓状态（shares = 多笔 quantity 之和）
SELECT ts_code, name, shares, cost_price, status
FROM public.portfolio_holding
WHERE status='active' AND ts_code = '<TS_CODE>';

-- 核对今日交易流水（注意：quantity，不是 shares）
SELECT ts_code, name, trade_type, quantity, price, trade_date
FROM public.stock_trades
WHERE trade_date::date = 'YYYY-MM-DD' AND ts_code = '<TS_CODE>'
ORDER BY trade_date;

-- 核对操作日志连续性（shares_before → shares_after 应连续递增）
SELECT ts_code, operation_type, shares, price, trade_time,
       shares_before, shares_after
FROM stock_operation_log
WHERE ts_code = '<TS_CODE>' AND trade_time::date = 'YYYY-MM-DD'
ORDER BY trade_time;
```

- **stock_trades** 用 `quantity`（不是 `shares`）和 `trade_date`（不是 `trade_time`）
- **portfolio_holding.shares** 应等于多笔 quantity 之和（例：5000+6665=11665）
- **operation_log.shares_before → shares_after** 应连续递增（例：0→5000→11665）

### Schema quick-facts — 大象 3 件核验 SQL 必踩字段（2026-06-23 实战）

派工后大象跑 path 抽查时，**先用正确字段名**——避免反复试错：

| 表 | 字段陷阱 | 正确用法 |
|---|---|---|
| `public.stock_trades` | ❌ `fund_source` / `margin_delta` 是字段名（实际不存在） | 存在 `notes` TEXT，格式：`fund_source=margin;margin_delta=306721.40` |
| `public.stock_trades` | ❌ `shares`（不存在） | 用 `quantity` INTEGER |
| `public.stock_trades` | ❌ `trade_time`（不存在） | 用 `trade_date` TIMESTAMP |
| `public.stock_trades` | 同时有 `code` 和 `ts_code` 两列（trigger `trg_sync_stock_trades_code_ts_code` 同步） | 查询用 `ts_code` |
| `public.portfolio_cash_balance` | 单行（`ts_code='FUND_CASH'`），不是按股票分行 | 按 `update_time DESC LIMIT 1` 拿最新 |
| `public.portfolio_cash_balance` | 字段：`cash_amount` / `margin_debt` / `total_assets` / `net_assets` / `available_cash` / `withdrawn_profit` | 资金关系：`net_assets = total_assets - margin_debt` |



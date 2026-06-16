# QMT API 与实盘约束

敏感信息只存储在 `skills/SupremeFormless/.env`、环境变量或 `~/.hermes/secrets/qmt_ssh.env`，不得出现在文档、日志或回复中。

## 架构

- OpenClaw 宿主：Mac mini。
- miniQMT / xtquant：Windows 服务器。
- Mac 本机没有 `xtquant`，实盘 `dry_run=False` 需要 Windows 环境或 `QMTTraderSSH` 远程执行。
- 旧 HTTP sidecar 已不是主路径；不要把 sidecar 当成唯一真相源。

## 模块

- 本地接口：`skills.SupremeFormless.qmt.qmt_trader.QMTTrader`
- SSH 代理：`skills.SupremeFormless.qmt.qmt_trader.QMTTraderSSH`
- 持仓快照：`skills.SupremeFormless.qmt.qmt_snapshot`
- 持仓增强：`skills.SupremeFormless.qmt.qmt_position_source`

## Python 示例

```python
from decimal import Decimal
from skills.SupremeFormless.qmt.qmt_trader import QMTTraderSSH

trader = QMTTraderSSH(dry_run=True)
positions = trader.query_positions()

result = trader.buy(
    ts_code="002594.SZ",
    name="比亚迪",
    shares=200,
    price=Decimal("101.98"),
)
```

实盘委托前必须把 `dry_run`、授权、资金、持仓、可卖数量和风控限制全部确认清楚。

## 接口

| 能力 | 方法 |
|---|---|
| 买入 | `buy(ts_code, name, shares, price, ...)` |
| 卖出 | `sell(ts_code, name, shares, price, ...)` |
| 撤单 | `cancel(order_id)` |
| 查询持仓 | `query_positions()` |
| 查询委托 | `query_orders()` |

## 约束

- A 股最小交易单位为 100 股。
- 买入数量必须为正整数并满足手数要求。
- 价格应使用 `Decimal` 或可精确转换的字符串。
- T+1 限制会导致当日买入股票可卖数量为 0。
- QMT 同步必须同时处理持仓和资金。
- 未获授权不得执行真实买卖或修改自动交易开关。

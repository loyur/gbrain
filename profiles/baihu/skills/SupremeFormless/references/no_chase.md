# no_chase 归因 Commit 追踪

每次因 no_chase 规则触发清仓归因时，生成 append-only JSONL commit，便于后续复盘。

## 路径

- Commit log：`skills/SupremeFormless/memory/no_chase_commits.jsonl`
- 模块：`skills/SupremeFormless/modules/operations/no_chase_commits.py`
- 触发入口：`skills/SupremeFormless/scripts/record_trade.py`

## Python 调用

```python
from skills.SupremeFormless.modules.operations.no_chase_commits import (
    commit_stats,
    list_commits,
    show_commit,
)
```

## CLI

```bash
cd /Users/loyuruan/.hermes/workspace
skills/SupremeFormless/venv/bin/python -m skills.SupremeFormless.modules.operations.no_chase_commits list --limit 5
skills/SupremeFormless/venv/bin/python -m skills.SupremeFormless.modules.operations.no_chase_commits show <commit_hash>
skills/SupremeFormless/venv/bin/python -m skills.SupremeFormless.modules.operations.no_chase_commits stats
```

## 写入时机

`record_trade.py` 执行卖出时，需显式传入 `--no-chase-clear` 才触发 commit 写入：

```bash
cd /Users/loyuruan/.hermes/workspace/skills/SupremeFormless
./venv/bin/python scripts/record_trade.py \
  --ts-code 600519.SH \
  --name 贵州茅台 \
  --action sell \
  --shares 100 \
  --price 1850.0 \
  --no-chase-clear \
  --no-chase-threshold 5.0 \
  --attribution-price-move 0.6 \
  --attribution-news-sentiment 0.2 \
  --attribution-fund-flow 0.2
```

## 字段

| 字段 | 说明 |
|---|---|
| `commit` | 8 位 hash |
| `ts` | ISO 时间戳 |
| `ts_code` | 带后缀股票代码 |
| `name` | 股票名称 |
| `action` | 固定 `清仓了结` |
| `trigger` | 固定 `no_chase` |
| `bias_pct` | 追高比例 |
| `threshold` | 阈值 |
| `realized_pnl` | 已了结盈亏 |
| `holding_days` | 持仓天数 |
| `attribution` | 归因权重 |
| `verdict` | `PASS` / `FAIL` |
| `note` | 说明 |

## 口径

- `PASS`：`realized_pnl >= 0`，或非 no_chase 触发的正常止损。
- `FAIL`：`realized_pnl < 0` 且 `trigger == "no_chase"`。
- `net_amount`：全部 commit 的 realized_pnl 之和。

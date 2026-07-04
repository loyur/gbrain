# 成本修正实战：6 只持仓股 cost_price 批量校正（2026-07-03）

主公确认将 6 只持仓股的 cost_price 更新为指定值。此操作为 Master-directed cost correction，非交易录入。

## 指令

主公说："更新 6 只持仓股的 cost_price 为主公确认值"

## 数据

| 股票 | ts_code | cost_price | 股数 |
|---|---|---|---|
| 东微半导 | 688261.SH | 88.112 | 11,665 |
| 九丰能源 | 605090.SH | 35.705 | 30,000 |
| 高测股份 | 688556.SH | 11.172 | 71,000 |
| 酷特智能 | 300840.SZ | 22.438 | 28,000 |
| 佳创视讯 | 300264.SZ | 8.467 | 25,000 |
| 一品红 | 300723.SZ | -1977.683 | 100 |

## 执行 SQL

```python
import sys; sys.path.insert(0, '/Users/loyuruan/.hermes/skills/SupremeFormless')
from core.settings import get_db

db = get_db(); cur = db.cursor()

for ts_code, cost_price, name in [
    ('688261.SH', 88.112,   '东微半导'),
    ('605090.SH', 35.705,   '九丰能源'),
    ('688556.SH', 11.172,   '高测股份'),
    ('300840.SZ', 22.438,   '酷特智能'),
    ('300264.SZ', 8.467,    '佳创视讯'),
    ('300723.SZ', -1977.683,'一品红'),
]:
    cur.execute("UPDATE public.portfolio_holding SET cost_price=%s, update_time=NOW() WHERE ts_code=%s AND status='active';", (cost_price, ts_code))

cur.execute("INSERT INTO public.stock_operation_log (ts_code, operation_type, price, shares, trade_fee, trade_time, notes) VALUES (%s, 'cost_correction', 0, 0, 0, NOW(), %s);",
    ('__BATCH__', 'Master确认修正：东微半导88.112/九丰35.705/高测11.172/酷特22.438/佳创8.467/一品红-1977.683（2026-07-03 T+0成本偏差）'))

db.commit(); cur.close(); db.close()
```

## 踩坑记录

### 坑 1: `details` 列不存在
`stock_operation_log` 的 TEXT 列叫 `notes` 不是 `details`。第一次报 `UndefinedColumn`。

### 坑 2: NOT NULL 约束
`price`, `shares`, `trade_fee`, `trade_time` 全是 NOT NULL。即使 cost_correction 也需要填 0 和 NOW()。连续踩了 3 个 NOT NULL 才全部通过。

### 坑 3: 同事务 UPDATE + INSERT，INSERT 失败导致整体 rollback
正确行为——避免半写入。修正后重试即可。

## 核验 SQL

```sql
SELECT ts_code, name, shares, cost_price, status
FROM public.portfolio_holding WHERE status='active' ORDER BY ts_code;
```

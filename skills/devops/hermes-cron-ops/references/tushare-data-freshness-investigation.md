# Tushare 数据新鲜度审查

## 问题模式

cron 状态全部 ok（last_status=ok, silent empty output），但某个衍生表实际已停止更新。典型信号：

| 信号 | 含义 |
|------|------|
| 主公问"实时行情最近正常吗" | 用户隐约感知数据陈旧 |
| `stock_realtime` max_trade_date 远小于当日 | 衍生表断更但上游 OK |
| 所有 cron status=ok 但主公质疑数据质量 | 静默异常—跑过了但无实质写入 |

## 诊断流程（5 步）

### 1. 查 cron 状态（快速定位）

```bash
cronjob(action='list') | grep tushare
```

关注：`last_status`, `last_run_at`, `last_delivery_error`。

### 2. 读实际日志（wrapper 日志常见为空，需找脚本 redirect 目标）

Tushare 核心日更新脚本路径：`~/.hermes/skills/SupremeFormless/scripts/run_tushare_group.sh`
实际日志在：
```bash
# 组日志（含完整数据状态摘要）
tail -80 ~/.hermes/skills/SupremeFormless/logs/run_tushare_group_core_daily_all_crontab.log
```

### 3. 解析数据状态摘要（日志末尾的关键金矿）

每次成功运行的日志末尾会打印完整数据状态表：

```
stock_daily: 6592189 rows, max trade_date=20260709     ✅ 当日
stock_daily_basic: 7219031 rows, max trade_date=20260709 ✅ 当日
stock_realtime: 5529 rows, max trade_date=2026-05-25   ⚠️ 陈旧
stock_moneyflow: 6060379 rows, max trade_date=20260423  ⚠️ 可能长期停滞
```

**判断标准**：
- `max trade_date` = 当日 → ✅ 正常
- `max trade_date` = 工作日但非今日 → 延迟 1-2 天可接受
- `max trade_date` = 显著早于当日 → 需排查

### 4. 定位断更表对应的代码路径

在 `update_tushare.py` 中找到该表的更新函数：

```bash
grep -n "stock_realtime\|update_realtime" ~/.hermes/skills/SupremeFormless/data/pipeline/update_tushare.py
```

### 5. 分析断更原因

查看该表更新函数的逻辑，关注：
- **时段守卫**：是否有 `is_trading_time()` 等时间限制
- **数据源**：Tushare API / 腾讯实时行情 API / 其他
- **调用时机**：当前 cron 的 schedule 是否覆盖该函数的执行窗口

## 实战案例：stock_realtime 断更 45 天（2026-07-09）

### 现象

```
stock_realtime: 5529 rows, max trade_date=2026-05-25
```

距今约 45 天未更新，但 `stock_daily` (20260709) 和 `stock_daily_basic` (20260709) 均为当日。

### 根因

`update_tushare.py` 中的 `update_realtime()` 函数：

```python
def update_realtime():
    from skills.SupremeFormless.data.pipeline.realtime_price import get_realtime_price, save_to_db, is_trading_time
    
    if not is_trading_time():
        msg = trading_time_msg()
        print(f"   {msg}，跳过。")
        return
    # ... 实际更新逻辑
```

`is_trading_time()` 判断规则：**工作日 9:30-14:59**。

而 `core_daily_all` 任务组在 **18:10** 运行（日终更新），此时已收盘 → 每次都被跳过。

### 时间线

| 日期 | 事件 |
|------|------|
| 2026-05-25 | 最后一次成功写入（当时有日中调用或在交易时段运行） |
| ~2026-05-26 | `update_realtime` 被纳入 `core_daily_all` 但运行时间选在 18:10，此后一直被 `is_trading_time()` 跳过 |
| 2026-07-09 | 主公发现数据陈旧，查 log 才暴露此问题 |

### 修复方向

单独加一个**盘中 cron**（如 11:30 或 14:00）调用 `python update_tushare.py --realtime`，在交易时段内写入。

已有 `--realtime` 参数支持（`update_tushare.py` 的 argparse 已定义），只需注册新 cron。

### 其他注意事项

- `core/realtime_quote.py` 是另一套独立的实时行情能力（腾讯 API + 通达信），用于盘中按需查询，与 `data/pipeline/realtime_price.py`（DB 写入）不同
- `stock_realtime` 写入后需要被消费方（评分模块、持仓模块）读到才产生价值，添加 cron 后也需确认消费链路
- 部分表如 `stock_moneyflow` 长期停在 20260423 可能不是断更而是 Tushare 接口限制，需单独确认

## 快速诊断命令集合

```bash
# 1. 查 Tushare 日更新状态
grep -A 40 "全部更新完成" ~/.hermes/skills/SupremeFormless/logs/run_tushare_group_core_daily_all_crontab.log | grep -E "rows|trade_date" | sort

# 2. 确认 update_realtime 在本次运行中是否被跳过
grep "实时行情\|跳过\|is_trading_time" ~/.hermes/skills/SupremeFormless/logs/supremeformless/run_tushare_group_core_daily_all_$(date +%Y%m%d)*.log

# 3. 查 update_tushare.py 中 update_realtime 调用参数
grep -A 15 "def update_realtime" ~/.hermes/skills/SupremeFormless/data/pipeline/update_tushare.py
```

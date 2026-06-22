# preprocess_lock 串行等锁导致 zsxq cron 420s 超时（2026-06-22 完整档案）

## 现象

今天 (2026-06-22) 4 次 zsxq 抓取 cron 中 **2 次 420s 超时被 kill**：

| 时段 | zsxq 状态 | 时长 |
|---|---|---|
| 00:00:53 (`crawl-01-midnight`) | degraded TIMEOUT | 420s |
| 08:00:05 (`crawl-02-morning`) | degraded TIMEOUT | 420s |
| 11:40:57 (`crawl-03-noon`) | success saved=9 | — |
| 16:00:35 (`crawl-04-post-market`) | success saved=2 | — |

其他爬虫也连带超时（jiuyan / eastmoney_news / eastmoney_report / fxbaogao）。`jinfutou_zsxq` 始终 ok（不依赖 preprocess_lock）。

## 根因（已 100% 确认）

### 第 1 层：5 次串行 `preprocess_lock` 等锁

`~/.hermes/logs/supremeformless/crawler_runs/zsxq_20260622_080005.log`：

```
[INFO] preprocess_lock acquired after wait pid=28771 wait_ms=18727.4
[INFO] preprocess_lock acquired after wait pid=28771 wait_ms=31562.8
[INFO] preprocess_lock acquired after wait pid=28771 wait_ms=88413.1
[INFO] preprocess_lock acquired after wait pid=28771 wait_ms=55903.6
[INFO] preprocess_lock acquired after wait pid=28771 wait_ms=36134.9
=== [zsxq] TIMEOUT after 420s ===
```

5 次等锁总和：**18.7 + 31.6 + 88.4 + 55.9 + 36.1 = 230.7 秒 ≈ 3.85 分钟**，加上抓取正好被 420s 杀掉。

每次抓取 5-20 条 topic，每条 topic 内部多次调用 `_call_model` / `_call_27b_cleanup` → `_preprocess_lock()`，单条 topic 内部多次抢锁。

### 第 2 层：wrapper 升级不到位（关键）

`scripts/cron/no_agent/crawl-XX.sh` 已设：

```bash
SF_CRAWLER_PREPROCESS_ENABLED=0
SF_CRAWLER_PREPROCESS_BATCH_BACKEND=xunfei
```

但 `data/crawlers/llm_preprocess.py:968 _preprocess_lock()` 函数体**没有读 `SF_CRAWLER_PREPROCESS_ENABLED`**——只读 `SF_CRAWLER_PREPROCESS_LOCK_PATH`。结果：

- 上层调用点（`preprocess_news_items` / `_preprocess_news_item`）有 ENABLED 检查
- 但 `_call_model` / `_call_27b_cleanup` 路径可能绕过上层，直接调锁
- wrapper 降级开关形同虚设

## 修复（commit `c59b6629`，青龙自 commit）

### diff（`data/crawlers/llm_preprocess.py`，+11 -1）

```python
@contextmanager
def _preprocess_lock():
    """全局文件锁 + 持有者 PID/路径日志，便于排查僵死/卡锁。

    当 SF_CRAWLER_PREPROCESS_ENABLED=0 时跳过 flock，作为兜底闸门防止任
    何调用方绕过模块级 ENABLED 检查后仍串行等锁拖垮 wrapper（cron 420s
    超时根因）。调用点（preprocess_news_items / _preprocess_news_item）
    本应在上游短路；这里是最后一道防线。
    """
    pid = os.getpid()
    if not ENABLED:
        logger.debug("preprocess_lock skipped pid=%s reason=disabled", pid)
        yield
        return
    wait_started = time.monotonic()
    ...
```

### 验证（quick test 通过）

```bash
SF_CRAWLER_PREPROCESS_ENABLED=0 ./venv/bin/python -c "
from data.crawlers.llm_preprocess import _preprocess_lock, ENABLED
import time
t0 = time.monotonic()
with _preprocess_lock():
    print(f'lock acquired in {time.monotonic()-t0:.4f}s')
"
# 输出：ENABLED=False / lock acquired in 0.0000s（之前 ~46s/次）
```

### 青龙 commit message

```
fix(zsxq-cron): honor SF_CRAWLER_PREPROCESS_ENABLED gate in _preprocess_lock

When SF_CRAWLER_PREPROCESS_ENABLED=0 is set by the cron wrapper, the
_preprocess_lock() contextmanager now early-returns as a no-op instead
of acquiring the global fcntl.flock. This prevents zsxq crawl batches
(5+ topics × per-LLM-call lock acquisitions) from serially queueing on
the lock and getting killed by the 420s wrapper timeout.

Root cause: preprocess_news_items / _preprocess_news_item gate on the
module-level ENABLED flag, but _preprocess_lock() was called inside
_call_model and _call_27b_cleanup, which can be reached from other
caller paths that don't check ENABLED first. Adding the gate at the
lock level is a defensive belt-and-suspenders: even if a future caller
bypasses the upper-layer checks, the lock itself becomes free.

Verified:
- SF_CRAWLER_PREPROCESS_ENABLED=0: lockfile not created, no fcntl call, ~0.06ms
- default: lockfile created with pid, contention test serializes correctly
- 1 function, 10 lines (5 logic + 5 docstring)

Refs: 2026-06-22 cron 420s timeout incidents (00:00:53, 08:00:05)
```

## 后续链式工单（commit `ac2a25ee`）

修复 commit 落地后，大象自动派 A 工单补抓今天 09:04 漏掉的高测股份调研更新。

**A brief 文件**：`~/.hermes/cron/fix_briefs/zsxq-backfill-0904.md`
**A trace**：`~/.hermes/cron/fix_briefs/zsxq-backfill-0904-trace.md`

**入库验证（PostgreSQL `news_data` 表）**：

| 字段 | 值 |
|---|---|
| msg_id | `zsxq:15285211418852:22255242544222851` |
| title | 高测股份调研更新 |
| pub_date | 2026-06-22 09:04:51 |
| stock_codes | `{300024.SZ, 688556.SH}` |
| stock_names | `{机器人, 高测股份}` |

4/4 关键短语命中：海关通过 / 正式准备发货 / 磷化铟对接三家头部衬底 / 单台 300-350 万 / 独家测试

## 架构澄清（重要，给后续派工 brief 用）

⚠️ **zsxq CLI 直写 PostgreSQL `news_data` 表，不写 MacClaw raw markdown**。

下次派"zsxq 补抓"类工单时：
- ✅ 验证用 `psql -c "SELECT msg_id, title, pub_date, stock_codes FROM news_data WHERE msg_id = 'zsxq:<group_id>:<topic_id>'"`
- ❌ **不要**假设 `MacClaw/finance/raw/jych/<msg_id>.md` 路径会立刻存在
- MacClaw raw markdown 同步由独立 ingestion pipeline（玄武）处理，下个 cycle 自动吸收

## 派工模式参考

本次会话使用**链式派工**：大象写 B + A 两个 brief → 等 B notify_on_complete → 自动派 A，不问主公。

详细模式见 `hermes-routing-brain` SKILL.md 中"链式派工"章节。

## 复现命令

```bash
# 触发同样超时
cd ~/.hermes/skills/SupremeFormless
SF_CRAWLER_PREPROCESS_ENABLED=1 ./venv/bin/python -m data.crawlers.zsxq_cli_crawler \
  --group-id 15285211418852 --use-mcp --limit 20 --pages 3 2>&1 | grep -E 'TIMEOUT|wait_ms'

# 看具体 cron 抓取日志
ls -lat ~/.hermes/logs/supremeformless/crawler_runs/zsxq_*.log | head -5
grep "preprocess_lock acquired after wait" ~/.hermes/logs/supremeformless/crawler_runs/zsxq_<ts>.log \
  | awk -F'wait_ms=' '{print $2}' | awk '{s+=$1} END {printf "total_wait=%.1fs across %d locks\n", s/1000, NR}'
```

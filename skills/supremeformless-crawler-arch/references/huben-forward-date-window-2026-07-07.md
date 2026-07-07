# Huben Forward — created_at vs pub_date 字段语义陷阱

> 2026-07-07 实战排查。虎贲发帖 cron 设计为"只发当天爬取入库的内容"，但主公看到 7月7日 收到的帖子内容标注日期为 7月6日。

## 根因（双重机制）

### 机制一：过滤字段语义错位

`run_forward_zsjx.sh` 传 `--created-since-date "$(date +%Y-%m-%d)"` + `--no-use-pub-date-window`。
`forward_zsjx_to_huben.py` 的 SQL（原 `_fetch_new_zsxq_forwards`）：

```sql
AND (
    CASE WHEN %s  -- use_pub_date_window (False, 因 --no-use-pub-date-window)
         THEN COALESCE(pub_date, created_at)
         ELSE created_at            -- ← 被选中：过滤用 created_at
    END
) >= COALESCE(%s::date, CURRENT_DATE)
```

`--no-use-pub-date-window` 让过滤走 `created_at`（爬取入库时间），但帖子内容显示的日期是 `pub_date`（知识星球原帖发布时间）。两者不同步：

```
created_at = 2026-07-07 00:00:09   ← 7月7日凌晨爬取入库 → 通过过滤
pub_date   = 2026-07-06 21:23:25   ← 内容实际发布于7月6日晚 → 用户看到7月6日
```

### 机制二：末轮 23:15 跨天

`huben-forward-regular` cron 在 23:15 触发时 `date +%Y-%m-%d` = 当天，但转发进程持续到次日（每轮限 40 条 + 12s delay），积压多时跨到第二天凌晨。用户在第二天看到"昨天"的内容。

## 修复：方案 C 复合窗口

将两个函数（`fetch_new_jiuyan` + `fetch_new_zsxq_forwards`）的 SQL 从 CASE WHEN 改为复合 AND：

```sql
-- 修复后
AND created_at >= COALESCE(%s::date, CURRENT_DATE)
AND (pub_date >= COALESCE(%s::date, CURRENT_DATE) OR pub_date IS NULL)
ORDER BY COALESCE(pub_date, created_at) ASC, id ASC
```

params 从 `[names, use_pub_date_window, created_since_date, use_pub_date_window]` 改为 `[names, created_since_date, created_since_date]`。

**效果**：同时要求入库时间和发布时间都在当天。跨天边界的晚间帖子（如 7月6日 23:55 的帖子被 7月7日凌晨爬取）会等下一日再发。`pub_date IS NULL` 的容错保留。

## 通用教训

**任何按"当天"过滤的爬虫/转发管道，必须区分两个时间语义**：

| 字段 | 语义 | 用途 |
|---|---|---|
| `created_at` | 爬取入库时间（本地 DB 写入时间戳） | 运维监控、积压统计 |
| `pub_date` | 内容原始发布时间（来源平台的时间戳） | 用户可见日期、内容时效性判断 |

**陷阱**：用 `created_at` 过滤 + 用 `pub_date` 展示 → 跨天边界的内容日期与用户预期不符。
**修法**：复合窗口（两个条件都要满足），而非二选一。

## 相关文件

- `skills/SupremeFormless/scripts/crawling/forward_zsjx_to_huben.py` — `fetch_new_zsxq_forwards()` / `fetch_new_jiuyan()`
- `skills/SupremeFormless/scripts/crawling/run_forward_zsjx.sh` — `--created-since-date` + `--no-use-pub-date-window` 参数
- commit `4997320f` — 方案 C 复合窗口落地

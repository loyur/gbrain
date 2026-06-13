# Cron No-Agent 脚本日期窗口过窄 — 虎贲发帖积压案例

> 2026-06-13（周六）| 影响：虎贲发帖整日未推送新内容

## 症状

cron job 正常触发（`last_status: "ok"`），脚本执行成功（`status: "success"`），但 `forwarded: 0`。用户反馈「最新还是昨晚的发帖数据」。

## 根因

### 双重问题

| # | 问题 | 原因 |
|---|------|------|
| 1 | **07:00 / 09:00 / 11:00 三次发帖被跳过** | Gateway 12:10 才重启（做 cron 修复），scheduler 之前未运行 |
| 2 | **13:00 跑了但 0 条** | SQL 日期过滤 `created_at >= CURRENT_DATE` 排除了所有记录 |

### 日期窗口机制

脚本调用参数：
```
--no-use-pub-date-window
# created_since_date = None（默认）
```

SQL 等效：
```sql
WHERE created_at >= COALESCE(NULL::date, CURRENT_DATE)
     --               TODAY (06-13, 周六)
```

爬虫周末未运行，最新数据 `created_at` = 06-12（周五），0 条匹配。

**注意：`--no-use-pub-date-window` 切换了日期字段为 `created_at`（入库时间），而 `--use-pub-date-window`（默认）用的是 `COALESCE(pub_date, created_at)`。** 无论哪个模式，`created_since_date=None` 都回退为 `CURRENT_DATE`，在爬虫暂停日都会出问题。

### 数据库积压

| 来源 | 未转发 | 最新数据 |
|------|--------|---------|
| 基业长青（知识星球） | 1612 条 | 06-11 |
| 金斧头（知识星球） | 921 条 | 06-12 |
| 短评&信息（知识星球） | 2700 条 | 06-12 |
| 韭研公社 | 4908 条 | 06-12 |

## 修复方案

### 第1步：立即补跑（带回退窗口）

```bash
cd /Users/loyuruan/.hermes
FORWARD_ZSXQ_LIMIT=30 FORWARD_ZSXQ_DELAY_SECONDS=45 \
FORWARD_ZSXQ_JITTER_SECONDS=5 FORWARD_JIUYAN_LIMIT=5 \
FORWARD_JIUYAN_DELAY_SECONDS=60 FORWARD_JIUYAN_JITTER_SECONDS=5 \
  /Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python \
  skills/SupremeFormless/scripts/crawling/forward_zsjx_to_huben.py \
  --no-use-pub-date-window \
  --created-since-date "2026-06-11" \
  --max-forward-per-run 30 --jiuyan-limit 5 \
  --enable-27b-cleanup --pretty
```

`--created-since-date "2026-06-11"` 回退到 2 天前，覆盖 06-11 和 06-12 的数据。

### 第2步：永久修复调度脚本

在 `run_forward_zsjx.sh` 的 `ARGS=(` 块中增加：

```bash
--created-since-date "$(date -v-2d +%Y-%m-%d)" \
```

效果：每次运行时日期窗口回退到「2 天前 ~ 现在」，即使爬虫周末暂停也能覆盖。已转发记录有 `forwarded_to_huben` 标记去重，无副作用。

### 第3步：观察积压水位

下周一检查积压是否降到正常水位，如果已清理完毕，可考虑将 `-v-2d` 收窄到 `-v1d`。

## 通用教训：No-Agent 脚本日期窗口设计

**核心原则：no_agent cron 脚本的上游爬虫可能因周末/节假日/gateway重启暂停，脚本的日期过滤窗口必须有缓冲。** 用 `CURRENT_DATE` 作为唯一过滤条件一定会出问题。

| 场景 | 推荐缓冲 | 说明 |
|------|---------|------|
| 有爬虫每天跑 | `-v1d`（回退1天） | 覆盖当天+昨天 |
| 爬虫周末可能暂停 | `-v2d`（回退2天） | 覆盖周五~周一 |
| 爬虫不稳定/长假 | `-v3d` 或 `-v7d` | 视爬虫最大静默期 |
| 可手动处理的脚本 | 不设缓冲+依赖 `forwarded_to_huben` 去重 | SQL 无日期下限，效率最低但最安全 |

**不要用 `CURRENT_DATE` 做 no_agent 脚本的唯一日期下限。** 它在爬虫异常日一定出问题，恢复后还需要人工补跑。

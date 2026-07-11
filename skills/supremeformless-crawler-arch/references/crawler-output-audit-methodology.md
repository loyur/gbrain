# 爬虫轮次产出量审计方法学

> 用于判断 crawl-XX 爬虫任务是否需要降频（改仅工作日）或去掉。源自 2026-07-11 crawl-03-noon 审计。

## 审计步骤

### 1. 确认调度配置

从 `~/.hermes/cron/jobs.config.json` 定位目标 job，确认：

- **expr**：调度 cron 表达式（`40 11 * * *` = 每天 11:40）
- **enabled**：是否启用
- **sources**：从 shell 脚本中 `CRAWLER_SOURCES` 变量确认爬取源
- **script**：`cron/no_agent/crawl-XX.sh`
- **timeoutSeconds**：超时阈值

### 2. 读取脚本确认爬取源

```bash
grep 'CRAWLER_SOURCES=' ~/.hermes/scripts/cron/no_agent/crawl-03-noon.sh
```

典型返回值：
- `zsxq` — 知识星球（基业长青群）
- `eastmoney_news` — 东方财富新闻
- `jinfutou_zsxq` — 金斧头/短评&信息
- 含 `RUN_XUEQIU_STAGE=0` 时跳过雪球阶段

### 3. 收集最近 N 次运行产出

**首先看 cron launcher 日志**（封装层，2 行 = 仅启动信息，实际输出在 system_crontab）：

```bash
ls -lt ~/.hermes/logs/cron/no_agent/crawl-03-noon_*.log | head -5
```

文件小（~229 bytes）表示只有 launcher 日志，实际运行输出在累积文件：

```bash
ls -lt ~/.hermes/logs/system_crontab/crawl-03-noon.log
```

**从累积日志提取每次运行的产出摘要**：

```bash
grep -n "HERMES_CRAWLER_EXIT\|crawler.*exit=0\|执行摘要\|入库" \
  ~/.hermes/logs/system_crontab/crawl-03-noon.log | tail -20
```

### 4. 提取子爬虫精确入库数

每个子爬虫有独立日志文件。关键提取命令：

```bash
# 知识星球（zsxq）
grep -o 'items_saved": [0-9]*' \
  logs/supremeformless/crawler_runs/zsxq_20260710_100058.log | head -1
# → items_saved: 12

# 东方财富新闻（eastmoney_news）
grep -o '"saved": [0-9]*' \
  logs/supremeformless/crawler_runs/eastmoney_news_20260710_100058.log | head -1
# → "saved": 20

# 金斧头/短评（jinfutou_zsxq）— 注意有多个 group 的多次 items_saved
grep -o 'items_saved": [0-9]*' \
  logs/supremeformless/crawler_runs/jinfutou_zsxq_20260710_100058.log | head -3
# → 45, 45, 86 — 分别对应金斧头 group 和短评&信息 group
#   取最大两个值的和 ≈ 131
```

### 5. 提取多个日期建立基线

遍历 3-5 个工作日和周末：

```bash
# 批量提取示例
for d in 20260709 20260710 20260711; do
  echo "=== $d ==="
  for src in zsxq eastmoney_news jinfutou_zsxq; do
    f=logs/supremeformless/crawler_runs/${src}_${d}_10*.log 2>/dev/null
    [ -f "$f" ] && echo "$src: $(grep -o 'items_saved": [0-9]*' "$f" | head -1)"
  done
done
```

### 6. 跨轮次对比

对比同一日其他爬虫轮次的产出以建立基线：

| 轮次 | 调度时间 | 独特来源 | 用途 |
|---|---|---|---|
| crawl-01-midnight | 00:00 | 基本三件套 | 夜间增量 |
| crawl-02-morning | 08:00 | 同上 + 雪球 | 早间新闻 |
| crawl-03-noon | 10:00 | 同上（无雪球） | 午前增量 |
| crawl-04-post-market | 16:00 | 同上 + jiuyan | 盘后全量 |
| crawl-05-evening | 20:04 | 全量 + 雪球 CDP | 晚间覆盖 |

### 7. 判断标准

| 条件 | 建议 |
|---|---|
| 工作日产出 ≥ 100 条/天，且时段独特 | **保留** |
| 工作日产出 ≥ 50 条/天，但与其他轮次重复度高 | **考虑降频**（仅工作日） |
| 工作日产出 < 50 条/天，内容可被相邻轮次覆盖 | **考虑去掉** |
| 周末产出明显下降（< 30 条） | 单独改工作日调度 `1-5` |

### 8. 应用修改

如需要改为仅工作日：

```bash
# 修改 jobs.config.json 中对应 job 的 expr
# 从 "40 11 * * *" 改为 "40 11 * * 1-5"
```

## 各爬虫日志字段名对照（2026-07-11 沉淀）

不同爬虫输出 JSON 字段名不统一，巡检脚本需分别适配：

| 爬虫 | 日志文件前缀 | found 字段 | saved 字段 | 备注 |
|---|---|---|---|---|
| zsxq（基业长青） | `zsxq_` | `items_crawled` | `items_saved` | 末尾单行标准 JSON（双引号），含 `groups_detail` 数组 |
| jinfutou_zsxq | `jinfutou_zsxq_` | `items_found` | `items_saved` | 标准双引号 JSON；多 group，每个 group 各一组字段，需累加 |
| jiuyan | `jiuyan_` | `articles_found` | `saved` | **Python dict 单引号**（`结果: {...}`），不是标准 JSON；在 `saved_vs_found` 字段里也有，格式 `N/total` |
| eastmoney_news | `eastmoney_news_` | — | `saved` | 简单格式 |
| eastmoney_report | `eastmoney_report_` | — | `saved` | 简单格式 |
| fxbaogao | `fxbaogao_` | — | `saved` | 简单格式 |

**统一提取模板**：

```bash
# saved 总数 — zsxq/jinfutou 用双引号 JSON
grep -oE '"(items_saved|saved)":\s*[0-9]+' "$logfile" | grep -oE '[0-9]+' | awk '{s+=$1} END {print s+0}'

# jiuyan saved（单引号 Python dict，注意只取 'saved' 不含 articles_found）
grep -oE "'saved':\s*[0-9]+" "$logfile" | grep -oE '[0-9]+' | awk '{s+=$1} END {print s+0}'

# jiuyan found
grep -oE "'articles_found':\s*[0-9]+" "$logfile" | grep -oE '[0-9]+' | awk '{s+=$1} END {print s+0}'

# found 总数（仅 zsxq/jinfutou/jiuyan 有此字段，混合引号）
grep -oE '["'"'"'](items_crawled|items_found|articles_found)["'"'"']:\s*[0-9]+' "$logfile" | grep -oE '[0-9]+' | awk '{s+=$1} END {print s+0}'
```

**陷阱**：zsxq 的 JSON 包含 `group_id`（如 `15285211418852`），如果 grep 模式不精确（如泛匹配 `[0-9]+`），会把 group_id 当成 found/saved 累加，导致出现 `30570422837773` 这种荒谬大数字。务必用 `"字段名":\s*数字` 的精确模式。

## 实际案例：crawl-03-noon（2026-07-11 审计）

| 日期 | 周几 | zsxq | eastmoney | jinfutou | 合计 |
|---|---|---|---|---|---|
| 7/9 | 周四 | 14 | 20 | 68+79 | ~181 |
| 7/10 | 周五 | 12 | 20 | 45+86 | ~163 |
| 7/11 | 周六 | 0 | 20 | 0 | ~20 |

结论：工作日 ~150-180 条/天，时段独特（10:00 午前增量），**保留**。周末仅 ~20 条，可选改工作日调度。

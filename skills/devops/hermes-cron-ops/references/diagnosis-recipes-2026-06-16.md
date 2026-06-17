# Diagnosis Recipes (Session 2026-06-16)

## 爬虫爬取量汇总命令

```bash
# 综合爬虫各时段入库量（去重求和）
grep -oE '入库 [[:digit:]]+' ~/.hermes/logs/system_crontab/crawl-01-midnight.log | grep -oE '[0-9]+' | sort -u | paste -sd+ - | bc
grep -oE '入库 [[:digit:]]+' ~/.hermes/logs/system_crontab/crawl-02-morning.log | grep -oE '[0-9]+' | sort -u | paste -sd+ - | bc
grep -oE '入库 [[:digit:]]+' ~/.hermes/logs/system_crontab/crawl-03-noon.log | grep -oE '[0-9]+' | sort -u | paste -sd+ - | bc
grep -oE '入库 [[:digit:]]+' ~/.hermes/logs/system_crontab/crawl-04-post-market.log | grep -oE '[0-9]+' | sort -u | paste -sd+ - | bc
```

## 散户情绪数据量查询

```python
import json
d = json.load(open('/Users/loyuruan/.hermes/skills/rainevo/memory/MacClaw/finance/raw/散户情绪/2026-06-16_evening.json'))
# 小红书: len(d['xiaohongshu']['items'])
# 雪球热帖: len(d['xueqiu']['hot_posts'])
# 雪球热股: len(d['xueqiu']['hot_stocks'])
# 雪球个股讨论: len(d['xueqiu']['stock_discussions'])
```

## 爬虫数据存放位置清单

| 数据类型 | 位置 |
|---|---|
| 综合爬虫运行日志 | `~/.hermes/logs/system_crontab/crawl-XX-XXX.log` |
| 综合爬虫 pid lock | `~/.hermes/run/crawler_cron/*.pid` |
| 散户情绪原始数据 | `.../MacClaw/finance/raw/散户情绪/YYYY-MM-DD_<window>.json` |
| 散户情绪编译 | `.../MacClaw/finance/compiled/散户情绪/YYYY-MM-DD.md` |
| GitHub AI热点编译 | `.../MacClaw/ai/compiled/09-AI热点与信息/YYYY-MM-DD.md` |
| 每日信息汇总 | `.../MacClaw/finance/compiled/每日信息汇总/YYYY-MM-DD.md` |
| cron output 元数据 | `~/.hermes/cron/output/<job-id>/*.md` |
| cron wrapper 日志 | `~/.hermes/logs/cron/no_agent/<job-id>_<stamp>.log` |

## 静默退出=成功的任务列表（已知）

这些 cron job 在成功时静默（无输出=不推送），失败才报错：

- crawl-01-midnight, crawl-02-morning, crawl-03-noon, crawl-04-post-market, crawl-05-evening, crawl-06-xueqiu
- github-ai-hotspots-1520
- retail-sentiment-a-share-1210, retail-sentiment-a-share-1700
- 星选资讯分析 (9cc9f901-...)
- huben-forward-regular, huben-forward-final

## 已知长任务（需等待）

| 任务 | 内部超时 |
|---|---|
| huben-forward-regular | 3000s (50min) |
| huben-forward-final | 12600s (3.5h) |
| crawl-XX 综合爬虫 | 180-900s 不等 |

# zsxq-backfill-0904 回执 (青龙)

- 工单 brief: `cron/fix_briefs/zsxq-backfill-0904.md`
- 前置依赖: `c59b6629 fix(zsxq-cron): honor SF_CRAWLER_PREPROCESS_ENABLED gate in _preprocess_lock`
- 执行时间: 2026-06-22 18:25 CST
- 执行角色: 青龙 qinglong

## 结果

1. ✅ git log -1 显示 c59b6629 已落地, git status 上游其他工单 M 项与本次无关
2. ✅ dry-run 拉到 60 topics (status=success, saved=0)
3. ✅ 强制入库 (`--no-skip-existing`) → items_crawled=60, items_saved=42, items_skipped=18
4. ✅ PostgreSQL `news_data` 表 09:04:51 高测股份调研更新已入库
5. ⏭️ 跳过 wiki 编译 — brief 边界明确 "❌ 不要碰 高测股份个股 wiki 页 (那是另外的工单)"

## 入库证据 (PostgreSQL 查询)

```
SELECT msg_id, title, pub_date, stock_codes, stock_names
  FROM news_data WHERE msg_id = 'zsxq:15285211418852:22255242544222851';
```

| msg_id | title | pub_date | stock_codes | stock_names |
|---|---|---|---|---|
| zsxq:15285211418852:22255242544222851 | 高测股份调研更新 | 2026-06-22 09:04:51 | {300024.SZ,688556.SH} | {机器人,高测股份} |

content 关键短语 (PostgreSQL `content` 列):
- "海关已通过特斯拉光伏设备，正式可以准备发货"
- "磷化铟衬底切割：同步对接国内三家头部衬底厂商测试"
- "单台切片机价值 300-350 万元"
- "目前头部客户独家测试"

## 门禁

`~/.hermes/scripts/review_gate.sh`: PASS, tier=low, files=0 (本工单无 hermes tracked 文件变更)。

## 备注

- brief 假设 zsxq 数据写入 `MacClaw/finance/raw/jych/`, 实际架构是 zsxq CLI → PostgreSQL `news_data` 表。
- MacClaw raw 同步由独立 ingestion pipeline (玄武) 处理, 不在本工单范围。
- 今日基业长青入库 11 条, 高测股份相关仅 09:04:51 一条 (brief 描述 "两条消息" 不准确)。
- 本工单不动 `cron/no_agent/crawl-XX.sh`, `jobs.json`, `data/crawlers/zsxq_cli_crawler.py` 业务逻辑。
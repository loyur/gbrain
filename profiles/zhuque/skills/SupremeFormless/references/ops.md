# SupremeFormless 运维参考

## 定时任务

| cron ID | 名称 | 调度 |
|---------|------|------|
| 财联社电报(11:00) | `skills/SupremeFormless/scripts/crawling/cls_telegraph.py` | 0 11 * * 1-5 |
| 财联社电报(12:00) | `skills/SupremeFormless/scripts/crawling/cls_telegraph.py` | 0 12 * * 1-5 |
| 内容爬虫(12) | `skills/SupremeFormless/scripts/crawling/run_all.sh` | 0 12 * * 1-5 |
| 雪球情绪(11:40) | run_all.sh 内嵌 xueqiu_sentiment.py | 随 12:00 内容爬虫执行 |
| 雪球情绪(20:00) | evening_report_fused.py main() 预爬取 | 随 21:00 晚间报告前触达 |
| sf-news-sentiment-noon | `batch_news_sentiment.py` | 15 12 * * 1-5 |
| 大象无形 大盘散户情绪扫描 | `market_sentiment_scan.py` | 30 12 * * 1-5 |

## 数据新鲜度红线

- `crawler-status.json` 需保持新鲜，**>24h 视为过期**
- 数据过期时报告生成会被拒绝（`数据不新鲜，拒绝生成报告`）
- 新鲜度检查以 SupremeFormless 当前 crawler logs / status 文件为准；不要引用旧 `workspace/sf` 路径。

## 常见错误

| 错误 | 原因 | 解决 |
|------|------|------|
| `数据不新鲜，拒绝生成报告` | crawler-status.json 超过24h未更新 | 手动补跑 crawler 或检查 dawn 任务 |
| `import crawler_status_checker 失败` | 旧路径或迁移残留 | 搜索当前 `skills/SupremeFormless` 下实际 checker 入口，先修正 import |
| 早盘报告缺失 | dawn 任务模型未调用 exec 工具 | 改用更可靠模型执行 dawn cron |

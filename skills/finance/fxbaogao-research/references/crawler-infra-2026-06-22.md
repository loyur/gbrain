# fxbaogao 爬虫基础设施演变（2026-06-22）

## 旧版架构（已弃用）

- CloakBrowser (Playwright) → 登录 → buildId → searchNoAuth API → detail API → news_data 表
- 依赖 FXBAOGAO_PHONE/PASSWORD + storage_state（7天有效）
- 问题：preprocess_lock 竞争 + 浏览器重，每天 300s 超时被杀

## CLI 版（当前）

`fxbaogao_crawler.py`（418 行）：
- `fxbaogao search --json` + `fxbaogao paragraph --json`，纯 HTTP 子进程秒级返回
- 只需 FXBAOGAO_API_KEY（~/.hermes/.env）
- commit `57dd47a8`：preprocess guard（`SF_CRAWLER_PREPROCESS_ENABLED=0` 时跳过）
- 10 关键词（AI/半导体/新能源/消费/医药/金融/周期/军工/机器人/每日精选）
- 仅 crawl-02-morning（08:00），其他时段 CRAWLER_SOURCES 不含 fxbaogao

## 待落地：朱雀优化方案（2026-06-22）

- 关键词 10 → 34（全覆盖 A 股赛道）
- limit 30 → 50
- 代码侧严格 24h pubTime 过滤（不依赖 CLI `--time last1day`）
- detail 调用只传匹配关键词（1-2 个），不传全量
- 可选新增单元测试

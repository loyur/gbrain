# fxbaogao 爬虫运维记录（2026-06-28 深度排查）

## 版本演变时间线

| 阶段 | 日期范围 | 代码版本 | 机制 | 关键事件 |
|------|---------|---------|------|---------|
| 旧版 | ~6/14~6/22 11:02 | Playwright/cloakbrowser (v0.3.28) | 浏览器自动化 → buildId → searchNoAuth → detail API | 每日 08:00 crawl-02-morning 运行 |
| **重写** | **6/22 11:02** | CLI 版重写 commit | fxbaogao CLI 子进程 | **一次性修复四大故障** |
| CLI 版 | 6/23~至今 | CLI 版 | search --json + paragraph --json | 连续正常（除周末） |

## 旧版四类故障（全部已修复）

### A. Browser launch timeout（6/17）
- Chromium 启动超 180s（Playwright 默认 timeout）
- macOS 内存压力 → 浏览器初始化慢
- `~/.cloakbrowser/` 下 Chromium 145.0.7632.109.2 未更新（日志警告 0.3.28 → 0.3.31）
- 修复：CLI 版不需浏览器

### B. llm_preprocess 锁争抢 → 300s 超时（6/19）
- 15 篇报告，每篇锁等待 5~15s + LLM 推理 ~16s
- 合计 ~390s > cron CRAWLER_BROWSER_TIMEOUT_SEC=300
- 竞争者：zsxq/jiuyan/eastmoney 等爬虫共用 `/tmp/hermes-crawler-8b-preprocess.lock`
- 缓解：cron wrapper 已设 SF_CRAWLER_PREPROCESS_ENABLED=0

### C. Chromium EPIPE crash（6/22）
- `PipeTransport.send → Error: write EPIPE`
- Chromium 子进程被 macOS jetsam 杀（OOM）
- Node.js v24.13.0 管道容错不足
- 修复：CLI 版不再使用 Playwright

### D. 6/18 saved=0（20 篇报告 → 0 入库）
- buildId 不兼容：`th2tCMjOOEXYDOJOt5Tes`（其他日期是 `5wVh4Dsr2xcUFCHUflmhJ`）
- 网站部署了不同版本 → detail 页面解析全量空
- 10 秒内跑完 20 篇 → body_text 全空 → `_save_report` return False
- 修复：CLI 版用 paragraph HTTP API，不依赖浏览器解析

**根本原因总结**：旧版对隐性依赖过多（特定 buildId 版本、浏览器进程稳定性、qwen27b 可用性），新版 CLI 子进程消除了所有隐性依赖，只需 FXBAOGAO_API_KEY。

## 当前 CLI 版已知局限

### Q1. HTTP 500 大面积失败（6/23~6/25 观测）
- 34 个搜索关键词约 1/3 返回 500
- 后端 `/mofoun/agent/search` 不稳定，特定关键词间歇性 500
- **影响**：低（不影响已搜索成功的结果，但丢失该关键词当天的覆盖）
- **建议**：如需修复，在 `_run_cli` 外层加一次 500 重试

### Q2. 34 个关键词串行搜索
- 逐个调用 CLI search，每个 30s timeout
- 快速失败（500）秒级返回，慢的成功约 1-3s
- 总延迟 10~20s
- **影响**：中低（日常可用，只是不是最优）

### Q3. saved=0 无告警
- no_agent cron 模式：exit=0 + stdout 空 → 静默（用户不知情）
- 若 detail API 变更导致全量 saved=0，无任何人发现
- **建议**：在 `run()` 中加 `if total>0 and saved==0: logger.warning(...)`

### Q4. 锁竞争已消除
- cron 设 `SF_CRAWLER_PREPROCESS_ENABLED=0`，代码 `_PREPROCESS_ENABLED` guard 已在 commit `57dd47a8` 加
- 手动运行如未设此 env，仍会触发锁等待+LLM 推理

## 修复建议（可选）

| 优先级 | 改动 | 文件 | 难度 |
|--------|------|------|------|
| P2 | 缩减关键词 34→18（去重） | fxbaogao_crawler.py L50-55 | 低 |
| P2 | 加 saved=0 WARNING 日志 | fxbaogao_crawler.py run() | 低 |
| P3 | 500 重试 1 次 | fxbaogao_crawler.py _run_cli | 低 |
| P4 | 关键词搜索并行化 | fxbaogao_crawler.py _fetch_report_list_cli | 中 |

## 验证方法

| 测试 | 命令 | 预期 |
|------|------|------|
| 正常运行 | `python3 fxbaogao_crawler.py --dry-run` | 输出 0+ 篇报告 |
| 无预处理 | 观察 cron log 无 `preprocess_lock` 行 | 0 行 |
| 无浏览器 | 观察 ps aux 无 Chromium | 无额外进程 |

---
name: supremeformless-crawler-arch
description: SupremeFormless 爬虫架构速查——各数据源的爬取方式、预处理模型现状、browser vs API 模式偏好。与 supremeformless-data 互补。
---

# SupremeFormless 爬虫架构速查

本文档记录 crawler 实际实现状态，弥补 `supremeformless-data` skill 中过期/缺失的信息（该 skill 因目录嵌套无法通过 skill_manage 直接编辑）。

## 预处理模型现状（2026-06-16）

**已验证的实际状态：**

| 项目 | 实际值 |
|------|--------|
| 模型名 | `qwen27b`（`llama.cpp` llama-server） |
| 端口 | 18085 |
| 启动配置 | `~/.hermes/config/launch_agents/com.hermes.localmodel.llama-27b.plist` |
| 默认 backend | `llama`（`SF_CRAWLER_PREPROCESS_BACKEND`） |
| GGUF 文件 | `Qwen3.6-27B-Q4_K_M.gguf`（`--spec-type draft-mtp`） |
| 锁文件路径 | `/tmp/hermes-crawler-8b-preprocess.lock`（**命名历史遗留**，实际锁 27B） |
| DB 字段名 | `llm_preprocess_8b`（同上，历史遗留不改 schema） |

**`supremeformless-data` skill 中过期的描述（需修正）：**
- "入库前 8B 预处理" → 实为 27B
- "默认 `loyu-qwen3-8b`" → 实为 `qwen27b`
- "默认后端为 `mlx`" → 实为 `llama`
- "内容入库前统一走 8B 轻量预处理" → 实为 27B

**常见故障排查：**
- 预处理失败日志 `Connection refused (Errno 61)` → 27B 服务未启动。检查 `launchctl list | grep llama-27b`，或用 `launchctl start com.hermes.localmodel.llama-27b` 启动
- 锁等待 10-42s → 多爬虫并行时锁排队，正常行为，不阻断入库
- `skip_preprocess=True` → 跳过预处理，不影响入库

### 2026-06-22 新发现：5 次串行 preprocess_lock + env var gate 失效

**症状**：zsxq 抓取 cron 经常 420s 超时（00:00 / 08:00 / 12:00 等多时点）。看日志 `~/.hermes/logs/supremeformless/crawler_runs/zsxq_<timestamp>.log`：

```
[INFO] preprocess_lock acquired after wait pid=28771 wait_ms=18727.4
[INFO] preprocess_lock acquired after wait pid=28771 wait_ms=31562.8
[INFO] preprocess_lock acquired after wait pid=28771 wait_ms=88413.1
[INFO] preprocess_lock acquired after wait pid=28771 wait_ms=55903.6
[INFO] preprocess_lock acquired after wait pid=28771 wait_ms=36134.9
=== [zsxq] TIMEOUT after 420s ===
```

**根因（双层）**：
1. **每条 topic 抢一次锁**：`_preprocess_lock()`（`data/crawlers/llm_preprocess.py:968`）调用点（L515、L682）在每条 topic 的 preprocess 循环里，**不是 per-batch 共享**。5 条 topic = 5 次串行等锁，单次 18-88s，加和 ~230s 远超单 page 60s timeout。
2. **wrapper 升级不到位**：`scripts/cron/no_agent/crawl-XX.sh` 已设 `SF_CRAWLER_PREPROCESS_ENABLED=0`，但 `_preprocess_lock()` 内部**未读这个 env**（只读 `SF_CRAWLER_PREPROCESS_LOCK_PATH`），导致 env 配置与代码行为不一致——降级开关形同虚设。

**诊断模式（从 log 算总等待）**：
```bash
# 单个 cron 内总等锁时间（精确诊断）
grep "preprocess_lock acquired after wait" ~/.hermes/logs/supremeformless/crawler_runs/zsxq_<ts>.log \
  | awk -F'wait_ms=' '{print $2}' | awk '{s+=$1} END {printf "total_wait=%.1fs across %d locks\n", s/1000, NR}'

# 检查 wrapper env 是否与代码 gate 一致
grep -rn "SF_CRAWLER_PREPROCESS_ENABLED" ~/.hermes/skills/SupremeFormless/data/crawlers/llm_preprocess.py
# 若只 grep 到 LOCK_PATH 的 env var，没出现 ENABLED → env 配置与代码不一致
```

**修复结果（2026-06-22 大象派青龙，已 commit）**：
- **commit `c59b6629`** — `fix(zsxq-cron): honor SF_CRAWLER_PREPROCESS_ENABLED gate in _preprocess_lock`，单文件 +11 -1
- **方案 A 已落地**：在 `_preprocess_lock()` 入口加 `if not ENABLED: yield; return` 兜底闸门（belt-and-suspenders，调用点本应在上游短路）
- **方案 B（per-batch 共享）未做**：留给后续，方案 A 已消除串行等锁
- **验证**：`SF_CRAWLER_PREPROCESS_ENABLED=0` 时 lockfile 不创建、no fcntl call、~0.06ms；默认行为不变（contention test 仍序列化）

**架构澄清（A 工单 ac2a25ee 自报）**：
- zsxq CLI 直写 PostgreSQL `news_data` 表（msg_id `zsxq:<group_id>:<topic_id>`），**不写 MacClaw raw markdown**
- MacClaw raw markdown 同步由独立 ingestion pipeline（玄武）处理，下个 cycle 自动吸收 news_data → raw
- 下次派工涉及"补抓"时，brief 验证命令应直接查 PostgreSQL `news_data`，不要假设 `MacClaw/finance/raw/jych/` 路径

**详细证据与 fix brief**：`references/preprocess-lock-deadlock-2026-06-22.md`

## 爬虫来源速查

### 金斧头 / 短评&信息

- **爬虫**：`skills/SupremeFormless/data/crawlers/zsxq_jinfutou_browser_crawler.py`
- **Group ID**：金斧头=28851184124151，短评&信息=48418411254128
- **当前调用**：`run_all.sh` → `run_one()` 直接 `python3 zsxq_jinfutou_browser_crawler.py`，**不传参数**
- **默认行为**：HTTP API 优先（`~/.config/zsxq_cookies.json` access_token），API 失败回退 Playwright browser
- **主公偏好**：强制 browser 模式（`--browser-only`），因 API 可能遗漏图文混合帖/附件帖
- **修改方式**：需改 `run_all.sh` 中 `jinfutou_zsxq` 调用路径传 `--browser-only`，但当前 `run_one()` 不传参
- **日志位置**：`~/.hermes/logs/supremeformless/crawler_runs/jinfutou_zsxq_{timestamp}.log`
- **日志关键词**：`browser_only=False` 表示当前走 API 模式

### 知识星球（基业长青等）

- **爬虫**：`zsxq_cli_crawler.py`（MCP API / HTTP API）
- **Group ID**：基业长青=15285211418852 等
- **方式**：httpx + MCP/HTTP，不走 browser
- **日志**：`[INFO] 知识星球 MCP 抓取开始 group=...`

### 韭研公社（短评 jiuyangongshe.com）
**⚠️ 注意：与知识星球"短评&信息"是不同来源！前者是独立网站，后者是知识星球群组。**

- **爬虫**：`jiuyan_crawler.py`
- **方式**：`curl_cffi`（模拟 Chrome TLS 指纹），Nuxt.js SSR 提取数据
- **不是 browser**，完整浏览器只用于登录
- **常见问题**：详情页抓取时等 27B preprocess_lock 排队，360s 超时（非网络问题）

### 发现报告（fxbaogao）

- **爬虫**：`data/crawlers/fxbaogao_crawler.py`（**已迁移至 CLI**，2026-06-22 commit `750cb9fc`）
- **CLI 工具**：`~/.local/bin/fxbaogao`（只需 `FXBAOGAO_API_KEY`，已配在 `.env`）
  - `fxbaogao search <kw> [--time last1day] [--json]` — 搜索研报，返回 `{reportId, title, orgName, pubTime, paragraphs[]}`
  - `fxbaogao paragraph <id> --keyword <kw> [--json]` — 获取段落 + summary（keyword 必填）
  - `fxbaogao pdf-url <id>` / `download <id>` — PDF（不稳定，按需使用）
  - paragraph 返回的 summary 是结构化 markdown（核心观点/行业背景/财务/风险）
- **实现方式**：subprocess 调用 CLI（同步，单次 30s timeout），不再需要 asyncio/CloakBrowser/Playwright/login
- **热门覆盖策略**：10 关键词组合（AI/半导体/新能源/消费/医药/金融/周期/军工/机器人/每日精选），search 去重 + paragraph 补全，`<em>` 标签 strip
- **入库目标**：`news_data` 表（PostgreSQL），msg_id ON CONFLICT DO NOTHING 去重
- **参考**：`references/fxbaogao-cli-migration.md`

### 雪球情绪

- **爬虫**：`sentiment/xueqiu_sentiment.py`
- **方式**：CloakBrowser（C++ 源码级指纹修改）
- **调度**：`run_all.sh` 后置 CDP/browser 阶段

## 采集量参考（2026-06-16）

| 来源 | 总量 |
|------|------|
| 综合爬虫（午夜+早间+午间+盘后） | 1,115条 |
| 短评&信息星球 | 131条（HTTP API 模式） |
| 散户情绪-午间 | 112条（小红18+雪球热帖10+热股20+个股64） |
| 散户情绪-晚间 | 72条（小红18+雪球热帖10+热股20+个股8） |

## DB 连接设计反模式与硬要求

### 反模式：长连接 + 长循环 commit

`forward_zsjx_to_huben.py`（huben-forward 类任务）历史上用一次性长连接跨整个 30+ 条 commit 循环，24+ 分钟跨度。Supabase / PgBouncer 端 idle timeout 断连后第 N 次 commit 抛 `psycopg.OperationalError`，整进程崩溃。教训见 2026-06-17 huben-forward-final 故障：`references/huben-disconnect-recovery-2026-06-17.md`（在 `hermes-cron-ops` skill 下）。

### 硬要求（任何 SF 爬虫脚本只要用 DB 连接都要满足）

1. **mark 写入操作必须包断连重连** — 用 `_with_reconnect` helper：捕获 `psycopg.OperationalError / psycopg.InterfaceError`，断连时新建短连接重试 mark + commit。**不要**替换调用方持有的原 conn（避免外部状态污染）。
2. **main() / 顶层调度函数必须 try/except OperationalError** — 标记 `partial_failure`，让 cron rc=0（partial_failure 已在 exit code 判断中映射为 0）。不能因为 DB 断连让整 cron 死掉。
3. **多步副作用流程**（外部 POST + DB mark）— mark 失败时**先**排查"已发未 mark 孤儿"再派青龙修，否则下次 regular 会重复发。诊断 + SQL 模板见 `hermes-cron-ops/references/huben-disconnect-recovery-2026-06-17.md`。
4. **psycopg import 风格** — `forward_zsjx_to_huben.py` 等脚本里 `import psycopg` 是**各函数内部局部** import（1686/2017/2068/2186/2207 行），不是全局。新加函数如果用 psycopg 符号必须**先**局部 `import psycopg`，否则 NameError。改派 SF 脚本派工 brief 前必 `grep -nE "^import psycopg|^from psycopg" <target>.py` 确认。

### 未来重构方向（非本次范围，仅记录）

- 短连接 + 池化（每条 mark 用独立 `with psycopg.connect()`）
- 或 connection pool（`psycopg_pool.ConnectionPool`）配 keepalive + `options=-c statement_timeout=...`
- 或迁到 Supabase 直连 + `pgbouncer=disable`（绕开 PgBouncer idle timeout）

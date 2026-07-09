---
name: supremeformless-crawler-arch
description: SupremeFormless 爬虫架构速查——各数据源的爬取方式、预处理模型现状、browser vs API 模式偏好。与 supremeformless-data 互补。
---

# SupremeFormless 爬虫架构速查

本文档记录 crawler 实际实现状态，弥补 `supremeformless-data` skill 中过期/缺失的信息（该 skill 因目录嵌套无法通过 skill_manage 直接编辑）。

## 预处理模型现状（2026-06-25）

**当前有两个 backend 路径，使用中容易混淆：**

| 项目 | llama backend（默认） | xunfei backend（推荐/批量用） |
|------|----------------------|------------------------------|
| 环境变量 | `SF_CRAWLER_PREPROCESS_BACKEND=llama`（默认） | `SF_CRAWLER_PREPROCESS_BACKEND=xunfei` |
| API 端点 | Ollama `http://127.0.0.1:11434/v1` | Xunfei API（`.env` 中 `XUNFEI_API_KEY`） |
| 模型 | `qwen27b` | xunfei 云端模型 |
| 状态 | **🔴 返回空非 JSON 响应**（`reason=non_json output=''`，~45s/timeout） | ✅ 正常可用 |
| 锁文件 | `/tmp/hermes-crawler-8b-preprocess.lock`（历史命名遗留） | 无锁 |
| DB 字段名 | `llm_preprocess_8b`（同上，历史遗留不改 schema） | 同字段 |

**llama backend 故障特征（2026-06-25 确认）：**
- Ollama 服务运行中（port 11434），qwen27b 模型存在
- 但每次调用返回**空输出**：`[WARNING] crawler preprocess llama failed for 知识星球 reason=non_json elapsed=44.xxs output=''`
- 每次调用等到 ~45s timeout 才判定失败
- 脚本**仍然写库**（标记 item 已处理），但 `llm_preprocess` 字段为空

**`supremeformless-data` skill 中过期的描述（需修正）：**
- "入库前 8B 预处理" → 实际已切换为 27B/xunfei
- "默认 `loyu-qwen3-8b`" → 实为 `qwen27b`（llama backend）或 xunfei（推荐）
- "默认后端为 `mlx`" → 实为 `llama`
- "内容入库前统一走 8B 轻量预处理" → 实为 27B/xunfei，不再锁竞争

**常见故障排查（更新）：**
- `[WARNING] crawler preprocess llama failed for 知识星球 reason=non_json` → **llama backend 不可用**，应切 `SF_CRAWLER_PREPROCESS_BACKEND=xunfei`
- `Connection refused (Errno 61)` → 旧 18085 llama-server 已退役，当前仅用 Ollama 11434
- 锁等待 10-42s → 仅历史问题（2026-06-22 已修复，ENABLED gate 兜底）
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
2. **wrapper 升级不到位**：`scripts/cron/no_agent/crawl-XX.sh` 已设 `SF_CRAWLER_PREPROCESS_ENABLED=0`，但 `_preprocess_lock()` 内部**未读这个 env**（只读 `SF_CRAWLER_PREPROCESS_LOCK_PATH`），导致 env 配置与代码行为不一致——降级开关形同虚设。 <!-- REPLACED by ~/.hermes/scripts/review_gate.sh -->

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
- zsxq CLI 直写 PostgreSQL `news_data` 表（msg_id `zsxq:<group_id>:<topic_id>`），**不写 macwiki raw markdown**
- macwiki raw markdown 同步由独立 ingestion pipeline（玄武）处理，下个 cycle 自动吸收 news_data → raw
- 下次派工涉及"补抓"时，brief 验证命令应直接查 PostgreSQL `news_data`，不要假设 `macraw/finance/jych/` 路径

**详细证据与 fix brief**：`references/preprocess-lock-deadlock-2026-06-22.md`

### Huben Forward 日期窗口：created_at vs pub_date 陷阱（2026-07-07）

虎贲发帖 cron 设计"只发当天入库"，但用户看到帖子内容日期是前一天。根因：过滤用 `created_at`（入库时间），展示用 `pub_date`（发布时间），跨天边界不同步。修复用复合窗口 SQL（两个条件都要满足）。通用教训：**任何按"当天"过滤的爬虫/转发管道，必须区分入库时间 vs 发布时间**。详见 `references/huben-forward-date-window-2026-07-07.md`。

### 2026-06-25 新发现：backfill 与 batch 两条预处理管线的 env var 不统一

**预处理器 (llm_preprocess.py) 有两个调用入口，环境变量名不同，是常见陷阱：**

| 调用方式 | 脚本路径 | 读取的 env var | 默认值 | 当前状态 |
|----------|---------|---------------|--------|---------|
| **batch preprocess 兜底** | `cron/no_agent/983573625640.sh` → `run_preprocess_batch.sh` → `preprocess_batch.py` | `SF_CRAWLER_PREPROCESS_BATCH_BACKEND`（`preprocess_batch.py:253` 读取，映射到 `SF_CRAWLER_PREPROCESS_BACKEND`） | `xunfei` | ✅ 正确 |
| **金斧头离峰补预处理** | `cron/no_agent/aa0a51e3-*.sh` → `zsxq_jinfutou_browser_crawler.py --backfill-preprocess` | **`SF_CRAWLER_PREPROCESS_BACKEND`**（`llm_preprocess.py:122` 全局读取） | `llama`（**但 llama 不可用**） | 🔴 每次调用等待 ~45s timeout，返回空输出 |

**根因分析：**
- `preprocess_batch.py` 在 `run()` 函数入口将 `SF_CRAWLER_PREPROCESS_BATCH_BACKEND` → `SF_CRAWLER_PREPROCESS_BACKEND`（L258），所以正确使用 xunfei
- 但 `zsxq_jinfutou_browser_crawler.py` 的 `_backfill_preprocess()` 直接调用 `preprocess_news_item(item)`，后者读取**全局** `SF_CRAWLER_PREPROCESS_BACKEND`，默认 `llama`
- `run_preprocess_batch.sh` 默认设了 `SF_CRAWLER_PREPROCESS_BATCH_BACKEND=xunfei`，但 **未设 `SF_CRAWLER_PREPROCESS_BACKEND`**——好在 `preprocess_batch.py` 做了映射
- **金斧头离峰补预处理 wrapper 没设任何 backend env var**，走默认 llama → 每次 ~45s 等 timeout

**解决方案（已验证）：**
在 `aa0a51e3-*.sh` 的命令行前添加 `SF_CRAWLER_PREPROCESS_BACKEND=xunfei`：
```bash
JINFUTOU_AUTO_BACKFILL_PREPROCESS=1 JINFUTOU_AUTO_BACKFILL_LIMIT=500 \
  SF_CRAWLER_PREPROCESS_ENABLED=1 \
  SF_CRAWLER_PREPROCESS_BACKEND=xunfei \
  /path/to/python ... --backfill-preprocess --limit 500
```

**副作用：已写入的 330 条空预处理记录需要重置才能被重新处理：**
```sql
-- 查询已标记但预处理为空的值
SELECT COUNT(*) FROM news_data
WHERE source='知识星球' AND group_name = '金斧头'
  AND extended_fields ? 'llm_preprocess'
  AND (extended_fields->>'llm_preprocess' IS NULL OR extended_fields->>'llm_preprocess' = '{}' OR extended_fields->>'llm_preprocess' = '');

-- 重置（需主公确认后执行）
UPDATE news_data SET extended_fields = extended_fields - 'llm_preprocess'
WHERE source='知识星球' AND group_name = '金斧头'
  AND extended_fields ? 'llm_preprocess'
  AND (extended_fields->>'llm_preprocess' IS NULL OR extended_fields->>'llm_preprocess' = '{}' OR extended_fields->>'llm_preprocess' = '');
```

**相关 cron job：**
- `aa0a51e3-39e9-4772-9cdc-a6d77441a163` — 爬虫-金斧头离峰补预处理，调度 `30 3 * * *`
- `983573625640` — 爬虫-preprocess-batch-兜底，调度 `30 3 * * *`（同时间，用 xunfei 正常）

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

`forward_zsjx_to_huben.py`（huben-forward 类任务）历史上用一次性长连接跨整个 30+ 条 commit 循环，24+ 分钟跨度。Supabase / PgBouncer 端 idle timeout 断连后第 N 次 commit 抛 `psycopg.OperationalError`，整进程崩溃。教训见 2026-06-17 huben-forward-final 故障：`hermes-cron-ops` skill 下的 `references/huben-disconnect-recovery-2026-06-17.md`。

### 硬要求（任何 SF 爬虫脚本只要用 DB 连接都要满足）

1. **mark 写入操作必须包断连重连** — 用 `_with_reconnect` helper：捕获 `psycopg.OperationalError / psycopg.InterfaceError`，断连时新建短连接重试 mark + commit。**不要**替换调用方持有的原 conn（避免外部状态污染）。
2. **main() / 顶层调度函数必须 try/except OperationalError** — 标记 `partial_failure`，让 cron rc=0（partial_failure 已在 exit code 判断中映射为 0）。不能因为 DB 断连让整 cron 死掉。
3. **多步副作用流程**（外部 POST + DB mark）— mark 失败时**先**排查"已发未 mark 孤儿"再派青龙修，否则下次 regular 会重复发。诊断 + SQL 模板见 `hermes-cron-ops/references/huben-disconnect-recovery-2026-06-17.md`。
4. **psycopg import 风格** — `forward_zsjx_to_huben.py` 等脚本里 `import psycopg` 是**各函数内部局部** import（1686/2017/2068/2186/2207 行），不是全局。新加函数如果用 psycopg 符号必须**先**局部 `import psycopg`，否则 NameError。改派 SF 脚本派工 brief 前必 `grep -nE "^import psycopg|^from psycopg" <target>.py` 确认。

## 爬虫→Wiki 自动提炼管道（2026-06-26 已落地）

> 本次会话核心产出。从"数据不会自动流入 Wiki"升级为"每次 crawl 后自动提炼到 macraw + 触发 Wiki 编译"。

### 架构总览

```
crawl-XX 完成
    │
    ▼
postcrawl_refine.py (独立 cron，每个 crawl 轮 +5~20m)
    │
    ├─ 1. 读 marker → 查 news_data 增量 (id > last_processed_id)
    │
    ├─ 2. 按 source + category 路由到 macraw 对应子目录
    │
    ├─ 3. 调用 SupremeFormless call_llm() 做摘要
    │   └─ fallback: deepseek/deepseek-v4-flash 直接调用
    │
    ├─ 4. 写 frontmatter+body raw markdown（原子写入 .tmp→rename）
    │
    ├─ 5. 更新 marker 文件（state/refine/marker.json）
    │
    └─ 6. 触发 wiki_compile_router.py 增量编译
```

### 核心脚本

**`skills/rainevo/scripts/postcrawl_refine.py`**（574 行，2026-06-26 新建）：
- 增量读取：marker 文件记录 `last_processed_id`，POLL 模式
- LLM 提炼：调用 `skills.SupremeFormless.core.llm.caller.call_llm()` 做单条摘要
- Fallback：LLM 不可用时调用 deepseek-v4-flash（OpenAI 兼容 API，key 在 `.env`）
- 路由：按 source + category 映射 macraw 子目录（见路由矩阵）
- 写入：标准 frontmatter + body markdown，原子写入
- 编译触发：subprocess 调用 `wiki_compile_router.py --domain finance --tiers parallel --max-jobs 20`
- 锁保护：`/tmp/hermes-postcrawl-refine.lock` 防重入
- CLI：`--window <crawl-XX>` / `--dry-run` / `--limit N` / `--since <datetime>`

### 路由矩阵

> **2026-07-06 v1.11.0 路径规范化**：所有 refine 输出统一写入 `macraw/finance/daily-info/`，不再写入旧分类子目录。旧目录已 Frozen，仅编译存量。

| source | category | macraw 子目录 |
|---|---|---|
| `zsxq` | 宏观经济/市场热点/行业资讯 | `finance/daily-info/` |
| `zsxq` | 个股分析 | `finance/daily-info/` |
| `zsxq` | 其他/空 | `finance/daily-info/` |
| `jiuyan` | 匹配已有目录名 | `finance/daily-info/` |
| `jiuyan` | 不匹配/无 | `finance/daily-info/` |
| `eastmoney_news` | 任何 | `finance/daily-info/` |
| `jinfutou_zsxq` | 任何 | `finance/daily-info/` |
| `xueqiu` | 任何 | `finance/daily-info/` |
| 情绪/retail | — | `finance/daily-info/` |
| 其他/未知 | — | `finance/daily-info/` |

**⚠️ 路由硬约束（v1.11.0 更新）：所有 refine 输出**只允许**写入 `macraw/finance/daily-info/`（信息流类）和 `macraw/finance/concept-stock/`（概念/个股类）。禁止写入任何旧目录（`宏观分析/`、`个股分析/`、`知识星球/` 等），这些目录已 Frozen。`subdir_path.mkdir(parents=True, exist_ok=True)` 仍会自动创建子目录，但 refine 脚本路由逻辑应确保只输出到 Active 目录。**

### Cron 调度（5 个 refine job）

| job_id | 名称 | 调度 | 对应的 crawl |
|---|---|---|---|
| `refine-crawl-01-midnight` | 提炼-午夜-03:35 | `35 3 * * *` | crawl-01 (等 preprocess-batch 03:30 完成) |
| `refine-crawl-02-morning` | 提炼-早晨-08:20 | `20 8 * * *` | crawl-02 (08:00) |
| `refine-crawl-03-noon` | 提炼-中午-12:00 | `0 12 * * *` | crawl-03 (11:40) |
| `refine-crawl-04-post-market` | 提炼-收盘-16:20 | `20 16 * * *` | crawl-04 (16:00) |
| `refine-crawl-05-evening` | 提炼-晚间-20:25 | `25 20 * * *` | crawl-05 (20:04) |

所有 refine job 均为 `no_agent=true`，脚本在 `scripts/cron/no_agent/postcrawl-refine-crawl-0X.sh`。 <!-- REPLACED by ~/.hermes/scripts/review_gate.sh -->

### Wiki 编译窗口时间调整

因 refine 触发编译后立即调用 wiki_compile_router.py，原 01:20 和 05:20 改为兜底窗口：

| 原时间 | 新时间 | 原因 |
|---|---|---|
| 01:20 | **02:00** | 午夜轮 refine 03:35 前仍有兜底 |
| 05:20 | **06:00** | 午夜轮 refine 触发编译后留验证窗口 |
| 09:20/13:20/17:20/21:20/22:20 | 不变 | 作为 refine 触发编译的兜底 |

### 延迟对比

| 爬虫轮 | 改造前→Wiki | 改造后→Wiki | 改善 |
|---|---|---|---|
| 午夜 00:00 | 09:20（**9h20m**，等桥接） | **05:20**（5h20m，等 preprocess） | -4h |
| 早晨 08:00 | 09:20（1h20m） | **09:20**（稳定 1h） | — |
| 中午 11:40 | 13:20（1h40m） | **13:20**（~1h） | 稳定 |
| 收盘 16:00 | 17:20（1h20m） | **17:20**（~1h） | 稳定 |
| 晚间 20:04 | 21:20（1h16m） | **21:20**（~1h） | 稳定 |

### LLM 调用优先级

1. **首选**：`skills.SupremeFormless.core.llm.caller.call_llm()`（SupremeFormless 自有模型链）
2. **Fallback**：`deepseek/deepseek-v4-flash`（OpenAI 兼容 API，key 在 `.env` `DEEPSEEK_API_KEY`）

### 多模型路由（2026-06-26 新增）

主公提出并落地：积压/批量处理时，按困难度分包用不同模型，减少耗时和成本。

**困难度判断（纯规则，不调 LLM）**：
- 已有预摘要 `summary` → `skip_llm`（不调 API，直接取预摘要）
- 内容 <200 chars → `easy`（讯飞 astron-code-latest）
- 内容 200-1000 chars → `medium`（glm-5-turbo，从 auth.json zai credential 取 token）
- 内容 >1000 chars → `hard`（deepseek-v4-flash，始终可用）

**Fallback 链**：`讯飞 → glm-5-turbo → deepseek-v4-flash → None`（每级失败自动向下）。模型 key 不存在时直接跳过，不会硬抛异常。

**⚠️ API Key 真相源（2026-06-26 踩坑）**：
- 讯飞 `XUNFEI_API_KEY` 在 **`~/.hermes/.env`**（workspace 根 .env），不在 SupremeFormless/.env 中
- glm-5-turbo 不从 env var 取 key，而是从 **`auth.json` → `credential_pool.zai`** 取 `zcode-coding-plan` 的 `access_token`，配合 `open.bigmodel.cn` base_url
- `_load_env_var()` 函数按顺序查：`os.environ` → `skills/SupremeFormless/.env` → `WORKSPACE_ROOT/.env`（2026-06-26 修复新增第三级）
- 详见 `references/postcrawl-refine-backlog-2026-06-26.md`

**详见 `references/postcrawl-refine-backlog-2026-06-26.md`** — 积压恢复操作、API key 真相源、性能预期。

### 降级策略（四级）

| 级别 | 条件 | 行为 |
|---|---|---|
| **GREEN** | LLM 可用，preprocess 字段齐全 | 全量提炼 + 分类路由 + 写入 + 触发编译 |
| **YELLOW** | LLM 暂不可用 | 跳过 LLM，用已有 `llm_preprocess` 字段写 raw，标记 `llm_skip: true` |
| **ORANGE** | `llm_preprocess` 字段全空 | 按 source 路由写入（无 category 细分），不触发编译 |
| **RED** | DB 连接失败/磁盘写满 | 记录错误到 `state/refine/errors/`，跳过本轮（下次自动重补） |

### 首次部署

- Marker 不存在时默认 24h 窗口
- 状态目录 `state/refine/` 已排除 `.gitignore`
- 5 个 cron job 已 enabled，等待下次调度窗口触发

### 验收方式

```bash
# dry-run
cd /Users/loyuruan/.hermes
python skills/rainevo/scripts/postcrawl_refine.py --window crawl-03-noon --dry-run

# 实际跑
python skills/rainevo/scripts/postcrawl_refine.py --window crawl-02-morning --limit 100

# 验证
ls -la skills/rainevo/memory/macraw/finance/*/
cat state/refine/marker.json

# 去重验证（连续两次，第二次 fetched=0）
python skills/rainevo/scripts/postcrawl_refine.py --window crawl-03-noon
```

**详见 `references/postcrawl-refine-pipeline-2026-06-26.md`** — 实现细节、会话 trace、路由映射表。
**详见 `references/postcrawl-refine-backlog-2026-06-26.md`** — 积压处理方案、多模型路由、API key 真相源。

### 手动入库：zsxq 历史搜索 → macraw → macwiki

当某只个股不在爬虫覆盖范围（持仓/备选池外）但知识星球有历史帖子时，增量爬虫不会回溯抓取。需手动走本流程：
1. `zsxq-cli topic +search` 搜索目标个股
2. 筛选核心帖子，获取 `+detail` 完整内容
3. 写入 macraw（按 stock 格式 `{代码}.{交易所}-{名称}.md`）
4. `wiki_compile_router --since` 增量编译

**详见 `references/zsxq-manual-import-to-wiki.md`** — 完整工作流、陷阱、验证步骤。

### DB 连接设计反模式与硬要求

（与数据流无关的 DB 连接要求保持不变，详见下方独立章节。）

---

### 未来重构方向

- 短连接 + 池化（每条 mark 用独立 `with psycopg.connect()`）
- 或 connection pool（`psycopg_pool.ConnectionPool`）配 keepalive + `options=-c statement_timeout=...`
- 或迁到 Supabase 直连 + `pgbouncer=disable`（绕开 PgBouncer idle timeout）

### 优化路线图（2026-06-29）

朱雀全局分析发现了 8 个待修复问题（P0-P2 三级），排好执行顺序。详见 `references/optimization-plan-2026-06-29.md`。
Hermes 内置工具结论：web_extract 不替代活跃爬虫，只作按需补充。

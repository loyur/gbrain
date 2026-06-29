# 爬虫体系优化路线图（2026-06-29 朱雀分析）

> 来源：朱雀研究 `2026-06-29-crawler-optimization-evaluation.md`（完整报告在 Rainevo 朱雀研究目录）
> 本文件压缩了 8 个优化点 + 推荐执行顺序，供派工时直接取用。

## 全景一览

8 个已确认问题，分 P0/P1/P2 三级：

| 编号 | 问题 | 严重度 | 修复类型 | 预计时间 |
|------|------|--------|---------|---------|
| **P0-1** | `SF_CRAWLER_PREPROCESS_BACKEND` 默认 `llama` 不可用 → 每条等 45s timeout | 🔴 | 改默认值 1 行 | ~10min |
| **P0-2** | 两个预处理入口 env var 不统一（`_BACKEND` vs `_BATCH_BACKEND`） | 🔴 | 统一变量名 | ~20min |
| **P0-3** | 金斧头 backfill wrapper 未设 backend env → 每次 45s | 🔴 | 加 1 行 env | ~10min |
| **P1-1** | 3 个废弃/冗余脚本残留 | 🟡 | 归档/删除 | ~15min |
| **P1-2** | `data/SKILL.md` 5 处描述过期 | 🟡 | 文档同步 | ~15min |
| **P1-3** | `run_preprocess_batch.sh` 首行注释过期 | 🟡 | 1 行注释 | ~5min |
| **P2-1** | preprocess 锁仍是 per-topic 非 per-batch | 🟢 | 重构 | 按需 |
| **P2-2** | DB 长连接偶发 OperationalError | 🟢 | 短连接化 | 按需 |

## 推荐执行顺序（集中一波修复共 ~1-1.5h）

### Step 1: P0-1 — 改预处理器默认 backend（青龙 ~10min）

**文件**：`skills/SupremeFormless/data/crawlers/llm_preprocess.py`
**改动**：L122 附近 `_BACKEND_DEFAULT = "llama"` → `"remote"`
**注意**：`remote` 后端实际走 GLM (coding/paas/v4)，需确保 `GLM_API_KEY` 在 `~/.hermes/.env` 中
**验证**：确认 preprocess 不再 ~45s timeout 写空字段

### Step 2: P0-2 — 统一预处理环境变量（青龙 ~20min）

**目标**：只保留 `SF_CRAWLER_PREPROCESS_BACKEND`，废弃 `SF_CRAWLER_PREPROCESS_BATCH_BACKEND`
**改动**：
1. `preprocess_batch.py:L253` 映射逻辑改为读 `_BACKEND`，fallback 读 `_BATCH_BACKEND`
2. `run_preprocess_batch.sh` 中 `_BATCH_BACKEND=remote` → `_BACKEND=remote`
3. 所有 wrapper 脚本加 `SF_CRAWLER_PREPROCESS_BACKEND` 显式导出
**验证**：确认 batch 和 backfill 两条路径都正常

### Step 3: P0-3 — 金斧头 backfill wrapper 补 env（青龙 ~10min）

**文件**：`scripts/cron/no_agent/aa0a51e3-39e9-4772-9cdc-a6d77441a163.sh`
**改动**：命令前加 `SF_CRAWLER_PREPROCESS_BACKEND=remote`
**后续清理**（可选）：SQL 重置已写空的 330 条记录
```sql
UPDATE news_data SET extended_fields = extended_fields - 'llm_preprocess'
WHERE source='知识星球' AND group_name = '金斧头'
  AND extended_fields ? 'llm_preprocess'
  AND (extended_fields->>'llm_preprocess' IS NULL
    OR extended_fields->>'llm_preprocess' = '{}'
    OR extended_fields->>'llm_preprocess' = '');
```

### Step 4: P1-1 废弃脚本 + P1-3 注释（青龙 ~15min）

**废弃脚本**（归档到 `archive/`）：
- (A) `chrome_cdp_proxy.py` — 历史雪球依赖，不再使用
- (B) `benchmark_browser_backends.py` — 废弃 benchmark
- (C) `fxbaogao_crawler.py` 文件内容已是 CLI 版，文件名不改，只更新文档

**注释更新**：`run_preprocess_batch.sh:L11` → "默认使用 remote (glm-4.7, coding/paas/v4) backend"

### Step 5: P1-2 — 同步 `data/SKILL.md`（青龙 ~15min）

5 处过期描述需修正（详情见完整报告），注意该 skill 路径嵌套可能需 terminal 直写。

### Step 6: 验收（大象/青龙 ~30min）

- 所有 crawl 轮正常
- postcrawl_refine 正常
- 无 45s 空等待日志
- 金斧头 backfill 不再 timeout

### Step 7（可选）: P2 后续关注

- P2-1: per-batch 锁重构（`ENABLED=0` gate 已兜底）
- P2-2: DB 短连接化（`_with_reconnect` 已兜底）

## Hermes 内置工具结论

**web_extract 不适合替代任何活跃爬虫。** 定位为按需补充/兜底。详细分析见完整报告。

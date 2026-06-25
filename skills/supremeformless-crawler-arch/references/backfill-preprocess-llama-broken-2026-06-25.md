# 金斧头离峰补预处理 llama backend 空响应事故 (2026-06-25)

## 事故概要

| 项目 | 内容 |
|------|------|
| **cron job** | `aa0a51e3-39e9-4772-9cdc-a6d77441a163` — 爬虫-金斧头离峰补预处理 |
| **调度时间** | 03:30 CST，实际运行 03:30~07:55（4h25min 后被截断） |
| **错误** | `provider timeout / Script timed out after 14400s` |
| **根因** | `SF_CRAWLER_PREPROCESS_BACKEND` 默认 `llama` → Ollama qwen27b 返回空输出 |

## 日志证据

**输出文件：** `cron/output/aa0a51e3-39e9-4772-9cdc-a6d77441a163/2026-06-25_07-30-17.md`

```
Script timed out after 14400s
```

**运行日志：** `logs/cron/no_agent/aa0a51e3-39e9-4772-9cdc-a6d77441a163_20260625_033017.log`

每条的典型模式（从 ~03:30 到 ~07:55 重复 330 次）：
```
[WARNING] 07:55:00 crawler preprocess llama failed for 知识星球 reason=non_json elapsed=44.24s output=''
[INFO] 07:55:00 backfill progress [330/340] success id=121716 msg_id=... preprocess_ms=44243.8 total_ms=44245.8
```

- 每次 preprocess 调用耗时 ~44-45s（timeout）
- 返回 `output=''`（空，non_json）
- 脚本捕获异常后仍标记为 `success`，更新 DB 的 `extended_fields`（含空 `llm_preprocess`）
- 最后 checkpoint：`backfill checkpoint [330/340] success=330 failed=0 elapsed_s=15882.0 eta_s=481.3`

## 根因链路

1. `_backfill_preprocess()` → `preprocess_news_item(item, source_name="zsxq")` (L465)
2. → `_preprocess_news_item()` (llm_preprocess.py L261)
3. → 读取 `BACKEND = os.environ.get("SF_CRAWLER_PREPROCESS_BACKEND", "llama")` (L122)
4. → 默认走 llama 路径 → POST `http://127.0.0.1:11434/v1/chat/completions` (Ollama)
5. → Ollama qwen27b 模型返回空响应 → `reason=non_json`
6. → 但函数**不抛异常**，返回 item（含空 preprocess）
7. → backfill 循环 catch 到 item 回写成功（L477），标记 `success`

## 关键文件与行号

| 文件 | 行号 | 作用 |
|------|------|------|
| `scripts/cron/no_agent/aa0a51e3-*.sh` | L27 | 执行命令，设定 `SF_CRAWLER_PREPROCESS_ENABLED=1` 但**未设 BACKEND** |
| `data/crawlers/zsxq_jinfutou_browser_crawler.py` | L383-519 | `_backfill_preprocess()` 查询待处理记录，逐个调用 preprocess |
| `data/crawlers/zsxq_jinfutou_browser_crawler.py` | L465 | `preprocess_news_item(item, source_name="zsxq")` — 调用预处理的入口 |
| `data/crawlers/llm_preprocess.py` | L122 | `BACKEND = os.environ.get("SF_CRAWLER_PREPROCESS_BACKEND", "llama")` — 默认 llama |
| `data/crawlers/llm_preprocess.py` | L155-157 | Ollama 端点配置：`LLAMA_BASE_URL=http://127.0.0.1:11434/v1`, `LLAMA_MODEL=qwen27b` |

## 修复方案

**最小改动（带 env var 切换 backend）：**
在 `aa0a51e3-*.sh` 的命令中添加 `SF_CRAWLER_PREPROCESS_BACKEND=xunfei`：
```bash
JINFUTOU_AUTO_BACKFILL_PREPROCESS=1 JINFUTOU_AUTO_BACKFILL_LIMIT=500 \
  SF_CRAWLER_PREPROCESS_ENABLED=1 \
  SF_CRAWLER_PREPROCESS_BACKEND=xunfei \
  /path/python ... --backfill-preprocess --limit 500
```

**重置已污染记录：**
```sql
UPDATE news_data SET extended_fields = extended_fields - 'llm_preprocess'
WHERE source='知识星球' AND group_name = '金斧头'
  AND extended_fields ? 'llm_preprocess'
  AND (extended_fields->>'llm_preprocess' IS NULL OR extended_fields->>'llm_preprocess' = '{}' OR extended_fields->>'llm_preprocess' = '');
```

## 对比：batch preprocess 兜底（工作正常）

| 对比项 | 金斧头离峰补预处理 (aa0a51e3) | 爬虫-preprocess-batch-兜底 (983573625640) |
|--------|------------------------------|----------------------------------------|
| 调用脚本 | `zsxq_jinfutou_browser_crawler.py --backfill-preprocess` | `preprocess_batch.py` |
| env 映射 | 直接读 `SF_CRAWLER_PREPROCESS_BACKEND` | `preprocess_batch.py` 将 `_BATCH_BACKEND` → `_BACKEND` |
| 默认 backend | llama（不可用） | xunfei ✅ |
| 单条耗时 | ~44-45s（空响应 timeout） | ~几秒（xunfei API） |
| 状态 | 🔴 330 条写了空预处理后超时 | ✅ 正常 |

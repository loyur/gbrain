---
name: news-data-ingest
description: 当需要把外部抓取到的少量/单条 A 股财经/股票相关内容（雪球、微信公众号、研报、调研纪要、新闻稿等）手工入库到 SupremeFormless `news_data` 表时使用。覆盖单条 INSERT/UPSERT、27B 预处理（llm_preprocess）、股票代码归一、sentiment/score 落库、与已有记录的合并。**不是**批量爬虫调度（那个走 `crawlers/run_all.sh`），是手工 ad-hoc 写入场景。
---

# 手工入库单条新闻到 `news_data`

抓爬虫只覆盖主路径。少量 ad-hoc 内容（用户发一个雪球 URL / 微信链接 / 某条调研纪要）走手工入库脚本，直接 INSERT `news_data`，必须配套 27B 预处理否则下游无法消费。

## 关键 Pitfall（2026-06-16 主公纠正后沉淀）

1. **`preprocess_news_item(item, source_name=...)` 是原地修改 `item.extra`**，不是返回新值。INSERT 时必须用 `item.extra`，**不能**用调用前自己构造的 extra 字典——这是最常见的"我跑了预处理但库里没字段"bug。代码模板如下：

   ```python
   item = NewsItem(..., extra={"author": "...", ...})
   preprocess_news_item(item, source_name="xueqiu_post")
   # ↓ 必须用 item.extra，不能用上面构造的那个 dict
   cur.execute(..., psycopg.types.json.Jsonb(item.extra), ...)
   ```

2. **默认后端 = `llama` + `qwen27b`**（不是 8B）。`llm_preprocess.py` 模块名沿用旧 8B 命名，但实际跑的是 qwen27b（`SF_CRAWLER_PREPROCESS_LLAMA_MODEL=qwen27b`，server `http://127.0.0.1:18085/v1`）。`llm_preprocess_8b` 字段名保留仅作**向后兼容别名**，新代码用 `llm_preprocess`。

3. **stock_codes 格式归一**：`parse_stock_codes` 返回 `002600` 形式，`build_stock_json_from_codes` 内部加 `.SZ` 后缀。手动 dedup 必须先 `normalize_ts_code()`，否则 `002600` 和 `002600.SZ` 会被视为不同 key，导致 `stock_names` 出现重复。

4. **失败不阻断入库**：27B 服务挂/超时/解析失败只 log warning，不抛异常。INSERT 照常，但 `llm_preprocess` 字段为 NULL。下游消费前应查 `extended_fields->>'llm_preprocess' IS NULL` 决定补跑策略。

5. **msg_id 生成**：必须是稳定可复算的哈希（建议 `prefix + sha256(source|url|title[:120])[:32]`），保证 ON CONFLICT upsert 幂等。雪球/微信等不同来源用不同前缀（如 `xq:` / `ps:`）方便溯源。

## 最小可工作模板

```python
import hashlib, json, os
from datetime import datetime
from pathlib import Path
import psycopg
from psycopg.types.json import Jsonb

WORKSPACE = Path.home() / ".hermes"
os.environ.setdefault("SF_CRAWLER_PREPROCESS_BACKEND", "llama")
os.environ.setdefault("SF_CRAWLER_PREPROCESS_LLAMA_MODEL", "qwen27b")
import sys; sys.path.insert(0, str(WORKSPACE))

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.core.framework.models import NewsItem
from skills.SupremeFormless.core.stock_identity import (
    build_stock_json_from_codes, normalize_ts_code,
)
from skills.SupremeFormless.core.stock_matcher import parse_stock_codes
from skills.SupremeFormless.data.crawlers.llm_preprocess import preprocess_news_item
from skills.SupremeFormless.data.crawlers.postgres_text import (
    remove_nul_bytes, sanitize_postgres_text,
)


def build_msg_id(source_prefix: str, url: str, title: str) -> str:
    raw = f"{source_prefix}|{url}|{title[:120]}"
    return f"{source_prefix}:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def ingest_one(*, url, title, content, pub_date, author, source_label, category, source_prefix="ps"):
    msg_id = build_msg_id(source_prefix, url, title)
    pub_date_dt = pub_date if isinstance(pub_date, datetime) else datetime.fromisoformat(pub_date)

    # 1) 解析股票代码
    stock_codes_initial = parse_stock_codes(title + " " + content[:500])

    # 2) 构造 NewsItem
    item = NewsItem(
        msg_id=msg_id, title=title, content=content, pub_date=pub_date_dt,
        source=source_label, category=category, url=url,
        stock_codes=list(stock_codes_initial),
        extra={"author": author},
    )

    # 3) 27B 预处理（原地修改 item.extra）
    preprocess_news_item(item, source_name=category)

    # 4) 合并股票代码（27B 输出 + 初始解析，归一去重）
    llm_codes = (item.extra.get("llm_preprocess", {}) or {}).get("stock_codes", []) or []
    merged = []
    seen = set()
    for c in (stock_codes_initial + llm_codes):
        n = normalize_ts_code(c)
        if n and n not in seen:
            seen.add(n); merged.append(n)
    stocks = build_stock_json_from_codes(merged)
    stock_names = [s["name"] for s in stocks]
    item.stock_codes = sanitize_postgres_text(merged)
    item.extra["stocks"] = stocks
    item.extra["stock_names"] = stock_names
    item.extra["stock_codes"] = merged
    item.extra = sanitize_postgres_text(item.extra)

    # 5) sentiment / score（优先取 27B 输出）
    llm_pp = item.extra.get("llm_preprocess", {}) or {}
    sentiment = llm_pp.get("sentiment", "neutral")
    score = float(llm_pp["relevance"]) * 20 if llm_pp.get("relevance") else None

    # 6) upsert
    with psycopg.connect(get_db_url(), autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO news_data
                (msg_id, source, title, content, url, pub_date, stocks, stock_codes, stock_names,
                 sentiment, score, created_at, extended_fields, author)
                VALUES (%s,%s,%s::text,%s::text,%s,%s,%s::jsonb,%s::text[],%s::text[],%s,%s,%s,%s,%s)
                ON CONFLICT (msg_id) DO UPDATE SET
                    content = CASE
                        WHEN news_data.content IS NULL OR TRIM(news_data.content)='' THEN EXCLUDED.content
                        WHEN LENGTH(COALESCE(news_data.content,'')) < LENGTH(EXCLUDED.content) THEN EXCLUDED.content
                        ELSE news_data.content END,
                    extended_fields = CASE
                        WHEN news_data.content IS NULL OR TRIM(news_data.content)='' THEN EXCLUDED.extended_fields
                        WHEN LENGTH(COALESCE(news_data.content,'')) < LENGTH(EXCLUDED.content) THEN EXCLUDED.extended_fields
                        ELSE news_data.extended_fields END,
                    stock_codes = CASE
                        WHEN news_data.content IS NULL OR TRIM(news_data.content)='' THEN EXCLUDED.stock_codes
                        WHEN LENGTH(COALESCE(news_data.content,'')) < LENGTH(EXCLUDED.content) THEN EXCLUDED.stock_codes
                        ELSE news_data.stock_codes END,
                    sentiment = COALESCE(EXCLUDED.sentiment, news_data.sentiment),
                    score = COALESCE(EXCLUDED.score, news_data.score),
                    updated_at = CASE
                        WHEN news_data.content IS NULL OR TRIM(news_data.content)='' THEN NOW()
                        WHEN LENGTH(COALESCE(news_data.content,'')) < LENGTH(EXCLUDED.content) THEN NOW()
                        ELSE news_data.updated_at END
                RETURNING (xmax=0)::int AS is_insert""",
                (msg_id, source_label, remove_nul_bytes(title), remove_nul_bytes(content),
                 url, pub_date_dt, json.dumps(stocks, ensure_ascii=False), item.stock_codes,
                 sanitize_postgres_text(stock_names), sentiment, score, datetime.now(),
                 Jsonb(item.extra), remove_nul_bytes(author)),
            )
            is_insert = bool(cur.fetchone()[0])
    return {"msg_id": msg_id, "is_insert": is_insert, "stocks": stock_names,
            "sentiment": sentiment, "score": score,
            "summary": (llm_pp.get("summary") or "")[:80]}
```

## 触发场景

- 用户直接发一个雪球 / 微信公众号 / 调研纪要 URL 并说"爬取并入库"
- cron 漏抓但用户手动补一条
- 测试环境灌 demo 数据

## 不适用

- 批量 / 定时抓取 → 走 `crawlers/run_all.sh` + 各爬虫模块
- 修改已有记录的 sentiment / score → 走 SQL UPDATE，不重跑入库
- 写持仓账务 / 评分 / 股票池 → 走对应模块（portfolio / scoring / stock-pool），不要绕道 `news_data`

## 验证

```sql
-- 看 27B 预处理是否落库
SELECT msg_id, title, sentiment, score,
       extended_fields->'llm_preprocess'->>'summary' AS summary,
       stock_names
FROM news_data
WHERE msg_id = 'YOUR_MSG_ID';
```

如果 `summary` 为 NULL 而入库没报错 → 八成是踩了 Pitfall #1（用了错误的 extra 字典）。

## 何时跳过 27B 预处理

- 测试 / 调试不想等 → `SF_CRAWLER_PREPROCESS_ENABLED=0`
- 一次性 demo 数据手动塞 `extended_fields` 也行，但**禁止**在生产链路这么干
